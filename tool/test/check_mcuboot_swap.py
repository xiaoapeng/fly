"""Exercise the generated MCXN947 update flow with simulated K4 Flash in Renode."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory

from check_mcuboot_project import SDK, TEMPLATES, build, current, generate, require, run


def prepare(project, env):
    shutil.copyfile(Path(__file__).with_name("mcuboot_k4_sim.c"), project / "k4_sim.c")
    with (project / "CMakeLists.txt").open("a", encoding="utf-8") as cmake:
        cmake.write("""
target_sources(fly_boot_engine PRIVATE k4_sim.c)
foreach(target fly_boot fly_app)
    target_link_options(${target} PRIVATE "-Wl,--wrap=FLASH_CMD_EraseSector,--wrap=FLASH_CMD_ProgramPhrase")
endforeach()
""")
    images = {}
    for version in (1, 2, 3):
        build(project, dict(env, FLY_MCUBOOT_VERSION=f"{version}.0.0+0"), "--no-export")
        manifest, _, _ = current(project, "default")
        images[version] = (manifest.parent / "APP.signed.bin").read_bytes()
        if version == 1:
            shutil.copyfile(manifest.parent / "BOOT.bin", project / "boot.bin")
            (project / "initial.bin").write_bytes(images[1])

    imgtool = env["FLY_MCUBOOT_IMGTOOL"]
    run([imgtool, "sign", "-k", ".fly-dev-keys/private.pem", "--version", "4.0.0+0",
         "--header-size", "1024", "--pad-header", "--slot-size", "196608", "--align", "16",
         "--custom-tlv", "0xA0", "fly:frdm-mcxn947-core0:offset-v2",
         "build/cmake/fly_app.bin", "incompatible.bin"], cwd=project, env=env)
    run([imgtool, "verify", "-k", "mcuboot/public.pem", "incompatible.bin"], cwd=project, env=env)
    return images


def exercise(project, env, renode, images):
    model = SDK / "templates/tools/renode"
    shutil.copyfile(model / "models/frdm-mcxn947-core0.repl", project / "board.repl")
    shutil.copyfile(model / "rtt_monitor.py", project / "monitor.py")
    flash = bytearray(b"\xff" * 0x200000)
    regions = [(0x40000, 0xc0000), (0xc0000, 0x100000), (0x132000, 0x200000)]
    for start, end in regions:
        flash[start:end] = hashlib.shake_256(str(start).encode()).digest(end - start)
    (project / "seed.bin").write_bytes(flash)
    script = ['mach create "swap"', "machine LoadPlatformDescription @board.repl",
              "include @monitor.py", "sysbus LoadBinary @seed.bin 0", "sysbus LoadBinary @boot.bin 0",
              "sysbus LoadBinary @initial.bin 0x10000", "cpu VectorTableOffset 0", 'emulation RunFor "0.8"']
    checks = []
    stages = []
    sequence = 0

    def verify(address, data):
        digest = hashlib.sha256(data).hexdigest()
        checks.append((address, digest))
        script.append(f'fly_verify_binary {address} {len(data)} "{digest}"')

    def status(label, version, state, result=0, *, interrupted=False, preserve=False):
        verify(0x10000, images[version])
        if preserve:
            for start, end in regions:
                verify(start, flash[start:end])
        # BOOT handoff, APP magic, running major, state, command result and injected reset.
        for address in (0x2005fff0, 0x20054000, 0x20054028, 0x20054020, 0x2005401c, 0x20054f04):
            script.append(f"sysbus ReadDoubleWord {address:#x}")
        stages.append((label, [3, 0x31594c46, version, state, result], interrupted))

    def command(op, payload=b"", offset=0, total=0, seconds=0.016, interrupt=0):
        nonlocal sequence
        sequence += 1
        for index, value in enumerate((op, offset, len(payload), total)):
            script.append(f"sysbus WriteDoubleWord {0x2005400c + index * 4:#x} {value}")
        if payload:
            name = f"packet-{sequence}.bin"
            (project / name).write_bytes(payload)
            script.append(f"sysbus LoadBinary @{name} 0x20054040")
        # The mapped SYSCON has no clock/reset model. Require both APP and
        # BOOT to enable the FMU clock independently of previous commands.
        if op in (begin, reset):
            script.append("sysbus WriteDoubleWord 0x40000a18 0")
        if interrupt:
            script.extend(["sysbus WriteDoubleWord 0x20054f04 0", f"sysbus WriteDoubleWord 0x20054f00 {interrupt}"])
        script.extend([f"sysbus WriteDoubleWord 0x20054004 {sequence}", f'emulation RunFor "{seconds:.3f}"'])

    begin, write, finish, request, confirm, reset = range(2, 8)
    idle, downloading, ready, pending, trial, error = range(6)

    def upload(data, running, *, cut=False, reject=0):
        command(begin, hashlib.sha256(data).digest(), total=len(data), seconds=0.12)
        status("begin", running, downloading)
        for offset in range(0, len(data), 1024):
            if cut and offset == 1024:
                command(write, data[offset:offset + 1024], offset, seconds=0.9, interrupt=8)
                status("download interrupted", running, idle, interrupted=True, preserve=True)
                return
            command(write, data[offset:offset + 1024], offset)
        command(finish, seconds=0.65)
        status("verify", running, error if reject else ready, reject)
        command(request, seconds=0.05)
        status("request trial", running, error if reject else pending, 6 if reject else 0)
        if reject:
            command(reset, seconds=0.9)
            status("rejected candidate", running, idle, preserve=True)

    status("factory", 1, idle, preserve=True)
    upload((project / "incompatible.bin").read_bytes(), 1, reject=8)
    invalid = bytearray(images[2])
    invalid[-1] ^= 1
    upload(invalid, 1, reject=5)
    upload(images[2], 1, cut=True)
    upload(images[2], 1)
    command(reset, seconds=1.5, interrupt=900)
    status("install interrupted", 2, trial, interrupted=True, preserve=True)
    command(confirm, seconds=0.1)
    status("confirmed", 2, idle)
    command(reset, seconds=0.9)
    status("confirmation persisted", 2, idle)
    upload(images[3], 2)
    command(reset, seconds=1.4)
    status("unconfirmed trial", 3, trial)
    command(reset, seconds=1.5, interrupt=1500)
    status("rollback interrupted", 2, idle, interrupted=True, preserve=True)

    (project / "swap.resc").write_text("\n".join(script) + "\nquit\n", encoding="ascii")
    log = run([renode, "--console", "--disable-gui", "--plain", "--config", "renode.config",
               "-e", "include @swap.resc"], cwd=project, env=env).replace("\r", "")
    words = [int(x, 16) for x in re.findall(r"^0x([0-9A-Fa-f]+)$", log, re.MULTILINE)]
    require(len(words) == 6 * len(stages), f"Incomplete Renode output: {log[-1200:]}")
    for index, (label, expected, interrupted) in enumerate(stages):
        row = words[6 * index:6 * (index + 1)]
        require(row[:5] == expected, f"{label}: expected {expected}, got {row}")
        require(not interrupted or row[5] != 0, f"{label}: reset injection did not fire")
        detail = f", reset after write/erase at {row[5]:#x}" if interrupted else ""
        print(f"{label}: V{row[2]}, state={row[3]}, result={row[4]}{detail}")
    actual = [(int(a, 16), h) for a, h in re.findall(r"FLY_BIN_VERIFIED ([0-9a-f]+) ([0-9a-f]{64})", log)]
    require(actual == checks, f"Flash readback failed: {log[-1200:]}")
    print(f"PASS: {len(stages)} stages, {len(checks)} SHA-256 checks, simulated K4 Flash only")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--renode", default="renode")
    parser.add_argument("--imgtool", default=os.environ.get("FLY_MCUBOOT_IMGTOOL") or shutil.which("imgtool"))
    args = parser.parse_args()
    if not args.imgtool:
        parser.error("install imgtool==2.5.0 and pass --imgtool")
    os.environ["FLY_MCUBOOT_IMGTOOL"] = str(Path(args.imgtool).resolve())
    env = dict(os.environ, FLY_GUIDANCE="0")
    env.pop("FLY_MCUBOOT_SIGNING_KEY", None)
    with TemporaryDirectory(prefix="fly-swap-") as folder:
        project = generate(Path(folder).resolve(), env, TEMPLATES[0], enabled=True)
        exercise(project, env, args.renode, prepare(project, env))
