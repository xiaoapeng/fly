"""Cold-boot FLY signed images on Renode, then read both RTT rings without a probe."""

import argparse
import base64
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory, mkdtemp
from zipfile import ZipFile

SDK = Path(__file__).resolve().parents[2]
MODEL = SDK / "templates/tools/renode/models/frdm-mcxn947-core0.repl"
BUILDER = SDK / "templates/boards/frdm-mcxn947-core0/mcuboot/renode/build.py"
RAM = 0x20000000
REASONS = {
    "bad-header": "invalid image header",
    "bad-payload": "SHA-256 digest mismatch",
    "bad-signature": "ECDSA-P256 signature verification failed",
    "wrong-key": "untrusted signing key",
    "bad-vectors": "invalid APP vectors",
    "no-signature": "missing ECDSA-P256 signature",
    "malformed-tlv": "image TLV scan failed",
}
PACKAGE = """
    fly_add_mcuboot_image(signed_app TARGET fly_app VERSION 1.2.3+4
        HEADER_SIZE 0x400 SLOT_SIZE 0x30000 ALIGN 8)
    fly_add_firmware_image(default IMAGE_NAME "${FLY_FIRMWARE_NAME}" CHIP "${FLY_BOARD_CHIP}"
        FIRMWARE_LIST "BOOT:2.5.0:0x0:0x10000:${CMAKE_SOURCE_DIR}/../boot/boot.bin"
        EXTERNAL_SYMBOLS BOOT "${CMAKE_SOURCE_DIR}/../boot/boot.elf" "${CMAKE_SOURCE_DIR}/../boot/boot.debug"
        FIRMWARE_TARGETS "APP:0x10000:signed_app")
"""
# The target runs uninterrupted. Only after it pauses do we copy memory to disk.
SNAPSHOT = """from System.IO import File
def mc_snapshot(start, length, filename):
    File.WriteAllBytes(filename, monitor.Machine.SystemBus.ReadBytes(start, length))
"""


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def run(directory, log_name, command, *, env=None, timeout=600):
    log = directory / log_name
    with log.open("wb") as output:
        result = subprocess.run(command, cwd=directory, env=env, stdin=subprocess.DEVNULL,
                                stdout=output, stderr=subprocess.STDOUT, timeout=timeout)
    require(result.returncode == 0, f"{command[0]} failed, see {log}")


def prepare_app(root):
    app = root / "app"
    run(root, "new.log", [SDK / "fly.sh", "new", "app", "--board", "frdm-mcxn947-core0",
                          "--template", "baremetal-nanosig", "--pack", "tool/renode", "--output", app])
    linker = app / "board/MCXN947_cm33_core0_flash.ld"
    text = linker.read_text()
    for old, new in (("0x80001000 : 0x00000000;", "0x80001000 : 0x00010400;"),
                     ("0x0FFFF000 : 0x00200000;", "0x0FFFF000 : 0x0002FC00;")):
        require(text.count(old) == 1, "MCX linker layout changed")
        text = text.replace(old, new)
    linker.write_text(text)
    run(app, "build.log", ["./build.sh", "build", "Release"])
    # Use exactly the patched SEGGER snapshot compiled into this application.
    commands = json.loads((app / "build/cmake/compile_commands.json").read_text())
    rtt, = {Path(c["file"]).parent for c in commands if Path(c["file"]).name == "SEGGER_RTT.c"}
    cmake = app / "CMakeLists.txt"
    text = cmake.read_text()
    finalize = "fly_finalize_application()"
    require(text.count(finalize) == 1, "missing application finalization")
    cmake.write_text(text.replace(finalize, f"function(app_configure_firmware)\n{PACKAGE}endfunction()\n\n{finalize}"))
    return app, rtt


def build_images(root, mcuboot, imgtool):
    app, rtt = prepare_app(root)
    public = root / "test-public.pem"
    with TemporaryDirectory(prefix="fly-mcuboot-keys-", dir=app) as keys:
        trusted, untrusted = Path(keys) / "trusted keys", Path(keys) / "other keys"
        for folder in (trusted, untrusted):
            run(root, folder.name + "-keygen.log", [SDK / "fly.sh", "keygen", "--output", folder])
        key, other = trusted / "private.pem", untrusted / "private.pem"
        shutil.copyfile(trusted / "public.pem", public)
        run(root, "boot-build.log", [sys.executable, BUILDER, "--mcuboot", mcuboot, "--rtt", rtt,
                                    "--public-key", public, "--output", root / "boot"])
        releases = app / "image/Release"
        packages = {}
        # Both archives are valid. Only the second signing key is trusted by BOOT.
        for name, signer in (("wrong-key", other), ("valid", key)):
            run(app, name + "-package.log", ["./build.sh", "make-img", "--no-export"],
                env=dict(os.environ, FLY_MCUBOOT_IMGTOOL=str(imgtool), FLY_MCUBOOT_SIGNING_KEY=str(signer)))
            identity = json.loads((releases / "manifest.json").read_text())["artifact_id"]
            packages[name] = root / identity
            archive, = releases.glob(f"*_{identity[:8]}_firmware.zip")
            with ZipFile(archive) as zipped:
                zipped.extractall(packages[name])
        secrets = [file.read_bytes().splitlines()[1] for file in (key, other)]
        for log in root.rglob("*.log"):
            data = log.read_bytes()
            require(b"PRIVATE KEY-----" not in data and all(secret not in data for secret in secrets),
                    f"private signing material in {log}")
        for release in packages.values():
            archive, = releases.glob(f"*_{release.name[:8]}_firmware.zip")
            with ZipFile(archive) as zipped:
                for member in zipped.namelist():
                    data = zipped.read(member)
                    require(b"PRIVATE KEY" not in data and all(secret not in data for secret in secrets),
                            f"private signing material in {member}")
        package = packages["valid"]
        wrong = packages["wrong-key"]
        require(package != wrong and (wrong / "BOOT.bin").read_bytes() == (package / "BOOT.bin").read_bytes(),
                "key rotation must change the APP but preserve the trusted BOOT")
        signed = (package / "APP.signed.bin").read_bytes()
        raw = (app / "build/cmake/fly_app.bin").read_bytes()
        require(signed[0x400:0x400 + len(raw)] == raw, "signed payload differs from built APP")
        run(root, "verify.log", [imgtool, "verify", "-k", public, package / "APP.signed.bin"])
        images = {"valid": signed}
        for name, offset in (("bad-header", 0), ("bad-payload", 0x408), ("bad-signature", -1)):
            changed = bytearray(signed)
            changed[offset] ^= 1
            images[name] = bytes(changed)
        tlv = 0x400 + len(raw)
        require(struct.unpack_from("<H", signed, tlv + 76)[0] == 0x22, "unexpected ECDSA TLV")
        malformed = bytearray(signed)
        struct.pack_into("<H", malformed, tlv + 78, len(signed) - (tlv + 80) + 1)
        images["malformed-tlv"] = bytes(malformed)
        missing = bytearray(signed[:tlv + 76])
        struct.pack_into("<H", missing, tlv + 2, 76)
        images["no-signature"] = bytes(missing)
        # A valid signature must not allow the APP stack to overwrite BOOT RTT.
        bad_sp = struct.pack("<I", 0x20050008) + raw[4:]
        source = root / "bad-vectors.raw"
        source.write_bytes(bad_sp)
        dest = root / "bad-vectors.bin"
        run(root, "bad-vectors-sign.log", [imgtool, "sign", "-k", key, "-v", "1.2.3+4", "--align", "8",
                                         "-H", "0x400", "--pad-header", "-S", "0x30000", source, dest])
        run(root, "bad-vectors-verify.log", [imgtool, "verify", "-k", public, dest])
        images["bad-vectors"] = dest.read_bytes()
        images["wrong-key"] = (wrong / "APP.signed.bin").read_bytes()
    return packages, images


def check_layout(package, part):
    elf = package / part["symbols"]["elf"]["path"]
    symbols = subprocess.check_output(["arm-none-eabi-nm", elf], text=True)
    values = {name: int(address, 16) for address, name in re.findall(r"^([a-fA-F0-9]+) \w (\S+)$", symbols, re.M)}
    boot = part["name"] == "BOOT"
    binary = (package / part["bin"]["path"]).read_bytes()
    sp, = struct.unpack_from("<I", binary, 0 if boot else 0x400)
    low, high = (0x20050000, 0x20060000) if boot else (RAM, 0x20050000)
    require(low < sp <= high and sp % 8 == 0, "invalid initial stack")
    if boot:
        require(values["_diag"] == high - 16 and values["_stack_top"] == sp == high - 32,
                "BOOT stack or diagnostic boundary changed")
        require(values["_ebss"] + 16384 <= sp, "BOOT data encroaches on the stack")
    for name in ("_SEGGER_RTT", "_acUpBuffer", "_acDownBuffer"):
        require(low <= values[name] < sp, f"{name} outside expected RAM bank")
    headers = subprocess.check_output(["arm-none-eabi-readelf", "-lW", elf], text=True)
    for line in headers.splitlines():
        fields = line.split()
        if fields and fields[0] == "LOAD":
            start, size = int(fields[2], 16), int(fields[5], 16)
            if start < 0x20060000 and start + size > RAM:
                require(low <= start and start + size <= high, f"overlapping RAM segment: {line}")
    return values["_SEGGER_RTT"]


def read_rtt(ram, address):
    """Read channel 0 from a 32-bit SEGGER RTT block, without advancing RdOff."""
    start = address - RAM
    require(0 <= start <= len(ram) - 48, "RTT descriptor outside SRAM")
    if ram[start:start + 11] != b"SEGGER RTT\0":
        return None
    up, _, _, ptr, size, wr, rd, flags = struct.unpack_from("<8I", ram, start + 16)
    require(up and RAM <= ptr and ptr + size <= RAM + len(ram), "invalid RTT buffer")
    require(rd == 0 and wr < size and flags in (0, 1), "unexpected RTT read or blocking mode")
    return ram[ptr - RAM:ptr - RAM + wr]


def simulate(root, renode, boot, addresses, name, image):
    directory = root / name
    directory.mkdir()
    (directory / "app.bin").write_bytes(image)
    (directory / "boot.bin").write_bytes(boot)
    shutil.copyfile(MODEL, directory / "board.repl")
    (directory / "snapshot.py").write_text(SNAPSHOT)
    script = f"""mach create "fly"
machine LoadPlatformDescription @board.repl
include @snapshot.py
sysbus LoadBinary @boot.bin 0x0
sysbus LoadBinary @app.bin 0x10000
cpu VectorTableOffset 0x0
emulation RunFor "6.000"
cpu PC
cpu VectorTableOffset
snapshot 0x20000000 0x60000 "{directory.as_posix()}/sram.bin"
snapshot 0x0 {len(boot)} "{directory.as_posix()}/boot-read.bin"
snapshot 0x10000 {len(image)} "{directory.as_posix()}/app-read.bin"
quit
"""
    (directory / "run.resc").write_text(script)
    run(directory, "renode.log", [renode, "--console", "--disable-gui", "--plain", "--config",
                                 directory / "renode.config", "-e", "include @run.resc"], timeout=90)
    log = (directory / "renode.log").read_text(errors="replace")
    starts = re.findall(r"Setting initial values: PC = 0x([0-9A-Fa-f]+), SP = 0x([0-9A-Fa-f]+)", log)
    sp, pc = struct.unpack_from("<II", boot)
    require([(int(p, 16), int(s, 16)) for p, s in starts] == [(pc, sp)] and pc < len(boot), "wrong reset")
    require((directory / "boot-read.bin").read_bytes() == boot and
            (directory / "app-read.bin").read_bytes() == image, "flash readback mismatch")
    ram = (directory / "sram.bin").read_bytes()
    reads, writes, erases = struct.unpack_from("<III", ram, 0x5fff4)
    boot_log = read_rtt(ram, addresses["BOOT"])
    app_log = read_rtt(ram, addresses["APP"])
    (directory / "boot-rtt.log").write_bytes(boot_log or b"")
    (directory / "app-rtt.log").write_bytes(app_log or b"")
    report = dict(scenario=name, boot_sha256=sha256(boot).hexdigest(), app_sha256=sha256(image).hexdigest(),
                  rtt_addresses={k: hex(v) for k, v in addresses.items()}, reads=reads, writes=writes, erases=erases)
    (directory / "observed.json").write_text(json.dumps(report, indent=2))
    require(not writes and not erases, "flash modification attempted")
    require(boot_log, "missing BOOT RTT after six seconds without a reader")
    lines = ["[BOOT] MCUboot 2.5.0 starting", "[BOOT] Checking primary slot 0x00010000"]
    if name in ("valid", "bad-vectors"):
        lines += ["[BOOT] SHA-256 and ECDSA-P256 verified", "[BOOT] APP version 1.2.3+4"]
    if name == "valid":
        lines.append("[BOOT] Jumping to APP at 0x00010400")
        times = [float(t) for t in re.findall(rb"\[\s*([\d.]+)\].*?heartbeat", app_log or b"")]
        require(len(times) >= 3 and all(abs(b - a - 1) <= 0.02 for a, b in zip(times, times[1:])),
                "missing consecutive APP heartbeats")
    else:
        lines += ["[BOOT] Rejected: " + REASONS[name], "[BOOT] Halted"]
        require(app_log is None, "rejected image initialized APP RTT")
    require(boot_log.decode().splitlines() == lines, f"unexpected BOOT output in {directory}")
    public = (root / "test-public.pem").read_bytes().splitlines()[1:-1]
    encoded = base64.b64decode(b"".join(public))
    for marker in [*public, encoded, encoded.hex().encode(), b"PRIVATE KEY", b"PUBLIC KEY"]:
        require(marker not in boot_log + (app_log or b""), "key material in RTT output")
    print(f"PASS {name}: {reads} reads, no writes or erases", flush=True)


def check_cli(root, name, package, renode):
    app = root / "app"
    options = ["--via", "renode", "--artifact", package / "manifest.json"]
    run(app, name + "-terminal.log", ["./build.sh", "flash-run", "--duration-ms", "6000",
                                      "--tool", f"renode={renode}", *options], timeout=120)
    run(app, name + "-replay.log", ["./build.sh", "log", *options], timeout=30)
    record, = (app / "image/logs/renode/default/Release" / package.name).glob("*/record.json")
    info = json.loads(record.read_text())
    require(info["status"] == "ok" and info["artifact_id"] == package.name, "wrong Renode record")
    expected = (root / name / "boot-rtt.log").read_text().splitlines()
    beats = re.findall(r"\[\s*[\d.]+\].*?heartbeat", (root / name / "app-rtt.log").read_text())
    for path in [app / (name + "-terminal.log"), record.with_name(info["rtt_log"]), app / (name + "-replay.log")]:
        text = path.read_text()
        require(re.findall(r"\[BOOT\][^\n]*", text) == expected, f"missing or duplicate BOOT output: {path}")
        require(re.findall(r"\[\s*[\d.]+\].*?heartbeat", text) == beats, f"unexpected APP heartbeat count: {path}")
        if beats:
            require(text.index(expected[-1]) < text.index("heartbeat"), f"APP before BOOT: {path}")
    print(f"PASS {name}: terminal, saved RTT and replay", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mcuboot", type=Path, required=True)
    parser.add_argument("--renode", default="renode")
    parser.add_argument("--imgtool", default="imgtool")
    args = parser.parse_args()
    os.environ.pop("FLY_MCUBOOT_SIGNING_KEY", None)
    root = Path(mkdtemp(prefix="fly-mcuboot-rtt-")).resolve()
    print(f"Evidence: {root}", flush=True)
    renode = shutil.which(args.renode)
    imgtool = shutil.which(args.imgtool)
    require(renode and imgtool, "Set --renode and --imgtool to executable paths")
    os.environ["FLY_MCUBOOT_IMGTOOL"] = str(Path(imgtool).absolute())
    renode = str(Path(renode).absolute())
    packages, images = build_images(root, args.mcuboot.resolve(), os.environ["FLY_MCUBOOT_IMGTOOL"])
    package = packages["valid"]
    parts = json.loads((package / "manifest.json").read_text())["partitions"]
    addresses = {p["name"]: check_layout(package, p) for p in parts}
    require(addresses["BOOT"] == 0x20050000 and addresses["APP"] != addresses["BOOT"], "unexpected RTT layout")
    boot = (package / "BOOT.bin").read_bytes()
    for name, image in images.items():
        simulate(root, renode, boot, addresses, name, image)
    for name, archive in packages.items():
        check_cli(root, name, archive, renode)


if __name__ == "__main__":
    main()
