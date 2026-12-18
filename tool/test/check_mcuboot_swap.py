"""Exercise the generated MCXN947 update flow with simulated K4 Flash in Renode."""

import argparse
import base64
import hashlib
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory

from check_mcuboot_project import SDK, TEMPLATES, build, current, generate, require, run
from firmware_elf import ElfImage
from mcuboot_layouts import layout_profile


# A test-only mapping outside the board's SRAM. The first page holds commands,
# status and fault injection controls. The remaining pages hold a candidate.
TEST_BASE = 0x21000000


def install_driver(project, source):
    shutil.copyfile(Path(__file__).with_name(source), project / "app/biz/boot_confirm.c")
    with (project / "defconfig").open("a", encoding="utf-8") as config:
        config.write("\nCONFIG_BOARD_UPDATE=y\n")
    with (project / "CMakeLists.txt").open("a", encoding="utf-8") as cmake:
        cmake.write(f"\ntarget_compile_definitions(fly_boot_engine PUBLIC TEST_BASE={TEST_BASE:#x}u)\n")
    model = SDK / "templates/tools/renode/models/frdm-mcxn947-core0.repl"
    (project / "board.repl").write_text(
        model.read_text(encoding="utf-8") +
        f"\ntest_ram: Memory.MappedMemory @ sysbus {TEST_BASE:#x}\n    size: 0x101000\n", encoding="utf-8")


def prepare(project, env, *, custom_layout):
    if custom_layout:
        script = project / "mcuboot/project.cmake"
        script.write_text("set(APP_MCUBOOT_SLOT_KIB 512)\nset(APP_MCUBOOT_BOOT_KIB 80)\n"
                          + script.read_text(encoding="utf-8"), encoding="utf-8")
    originals = {path: path.read_bytes() for path in (project / "defconfig", project / "app/biz/boot_confirm.c")}
    install_driver(project, "mcuboot_swap.c")
    shutil.copyfile(Path(__file__).with_name("mcuboot_k4_sim.c"), project / "k4_sim.c")
    with (project / "CMakeLists.txt").open("a", encoding="utf-8") as cmake:
        cmake.write("""
if(TARGET freertos-config)
    target_compile_definitions(freertos-config INTERFACE INCLUDE_uxTaskGetStackHighWaterMark=1)
endif()
target_sources(fly_boot_engine PRIVATE k4_sim.c)
foreach(target fly_boot fly_app)
    target_link_options(${target} PRIVATE "-Wl,--wrap=FLASH_CMD_EraseSector,--wrap=FLASH_CMD_ProgramPhrase")
endforeach()
""")
    images = {}
    for version in (1, 2, 3):
        build(project, dict(env, FLY_MCUBOOT_VERSION=f"{version}.0.0+0"), "--no-export")
        manifest, release, _ = current(project, "default")
        images[version] = (manifest.parent / "APP.signed.bin").read_bytes()
        if version == 1:
            parts = {part["name"]: part for part in release["partitions"]}
            app = parts["APP"]
            meta = app["mcuboot"]
            primary = int(app["address"], 16)
            boot_kib, slot_kib = (80, 512) if custom_layout else (64, 704)
            require(primary == parts["BOOT"]["capacity"] == boot_kib * 1024
                    and app["capacity"] == meta["slot_size"] == slot_kib * 1024,
                    f"Expected {boot_kib} KiB BOOT and {slot_kib} KiB slot, got {primary} and {app['capacity']} bytes")
            shutil.copyfile(manifest.parent / "BOOT.bin", project / "boot.bin")
            (project / "initial.bin").write_bytes(images[1])

    # Keep the key and layout ID valid, changing only the signed trailer geometry.
    header, slot, align = meta["header_size"], meta["slot_size"], meta["align"]
    wrong_tlv = f"v1|{meta['layout']}|{header}|{slot}|{align}|{meta['trailer_size'] + align}"
    imgtool = env["FLY_MCUBOOT_IMGTOOL"]
    run([imgtool, "sign", "-k", ".fly-dev-keys/private.pem", "--version", "5.0.0+0",
         "--header-size", str(header), "--pad-header", "--slot-size", str(slot), "--align", str(align),
         "--custom-tlv", "0xA0", wrong_tlv,
         "build/cmake/fly_app.bin", "incompatible.bin"], cwd=project, env=env)
    run([imgtool, "verify", "-k", "mcuboot/public.pem", "incompatible.bin"], cwd=project, env=env)

    # V4 runs the generated module and normal event loop. Keep only the K4
    # simulation so MCUboot can actually persist the confirmation in Renode.
    for path, content in originals.items():
        path.write_bytes(content)
    run(["./build.sh", "loadconfig", "defconfig"], cwd=project, env=env)
    build(project, dict(env, FLY_MCUBOOT_VERSION="4.0.0+0"), "--no-export")
    config = (project / "build/config/.config").read_text(encoding="utf-8")
    for name in ("BOARD_UPDATE", "PACKAGE_MCUBOOT_SHELL", "PACKAGE_NSSHELL"):
        require(f"CONFIG_{name}=y" not in config, f"Unexpected {name} in stock candidate")
    manifest, _, _ = current(project, "default")
    images[4] = (manifest.parent / "APP.signed.bin").read_bytes()
    return images, primary, meta


def exercise(project, env, renode, images, primary, meta, *, freertos):
    model = SDK / "templates/tools/renode"
    shutil.copyfile(model / "rtt_monitor.py", project / "monitor.py")
    flash = bytearray(b"\xff" * 0x200000)
    sector, slot = meta["trailer_size"], meta["slot_size"]
    secondary = layout_profile(meta["layout"], slot)["secondary_address"]
    candidate = secondary + sector
    require(secondary == 0x100000 and sector == 8192, "Unexpected Core 1 boundary or offset sector")
    print(f"APP at {primary:#x}, candidate at {candidate:#x}, {slot // 1024} KiB slots")
    regions = [(0xc0000, secondary), (candidate + slot, len(flash))]
    if primary + slot < 0xc0000:
        regions.append((primary + slot, 0xc0000))
    for start, end in regions:
        flash[start:end] = hashlib.shake_256(str(start).encode()).digest(end - start)
    (project / "seed.bin").write_bytes(flash)
    script = ['mach create "swap"', "machine LoadPlatformDescription @board.repl",
              "include @monitor.py", "sysbus LoadBinary @seed.bin 0", "sysbus LoadBinary @boot.bin 0",
              f"sysbus LoadBinary @initial.bin {primary:#x}", "cpu VectorTableOffset 0", 'emulation RunFor "0.8"']
    checks = []
    stages = []
    sequence = 0

    def verify(address, data):
        digest = hashlib.sha256(data).hexdigest()
        checks.append((address, digest))
        script.append(f'fly_verify_binary {address} {len(data)} "{digest}"')

    def status(label, version, state, result=0, *, boot_state=0, interrupted=None, preserve=False):
        verify(primary, images[version])
        if preserve:
            for start, end in regions:
                verify(start, flash[start:end])
        for address in (0x2005fff0, TEST_BASE, TEST_BASE + 8, TEST_BASE + 12, TEST_BASE + 16,
                        TEST_BASE + 20, TEST_BASE + 36, TEST_BASE + 24, TEST_BASE + 28):
            script.append(f"sysbus ReadDoubleWord {address:#x}")
        stages.append((label, [3, 0, version, state, result, boot_state], interrupted))

    def command(op, seconds, interrupt=0):
        # The mapped SYSCON has no clock/reset model. Require both APP and
        # BOOT to enable the FMU clock independently of previous commands.
        if op in (transfer, reset):
            script.append("sysbus WriteDoubleWord 0x40000a18 0")
        if interrupt:
            script.extend([f"sysbus WriteDoubleWord {TEST_BASE + 36:#x} 0",
                           f"sysbus WriteDoubleWord {TEST_BASE + 32:#x} {interrupt}"])
        script.extend([f"sysbus WriteDoubleWord {TEST_BASE:#x} {op}", f'emulation RunFor "{seconds:.3f}"'])

    transfer, finish, request, confirm, reset, abort = range(1, 7)
    idle, downloading, ready, error = 0, 1, 2, 5
    pending, trial = 3, 4

    def upload(data, running, *, cut=False, reject=0):
        nonlocal sequence
        sequence += 1
        image = f"candidate-{sequence}.bin"
        (project / image).write_bytes(data)
        (project / (image + ".sha")).write_bytes(hashlib.sha256(data).digest())
        script.extend([f"sysbus LoadBinary @{image} {TEST_BASE + 0x1000:#x}",
                       f"sysbus LoadBinary @{image}.sha {TEST_BASE + 0x100:#x}",
                       f"sysbus WriteDoubleWord {TEST_BASE + 4:#x} {len(data)}"])
        if cut:
            # The offset swap erases one extra sector before programming.
            command(transfer, seconds=1.0, interrupt=slot // sector + 1 + 72)
            status("download interrupted", running, idle, interrupted=transfer, preserve=True)
            return
        command(transfer, seconds=0.4)
        status("download", running, downloading)
        verify(candidate, data)
        command(finish, seconds=0.65)
        status("verify", running, error if reject else ready, reject)
        command(request, seconds=0.05)
        status("request trial", running, error if reject else idle, 6 if reject else 0,
               boot_state=0 if reject else pending)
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
    command(abort, seconds=0.05)
    status("pending protected", 1, idle, 2, boot_state=pending)
    command(reset, seconds=1.5, interrupt=900)
    status("install interrupted", 2, idle, boot_state=trial, interrupted=reset, preserve=True)
    command(abort, seconds=0.05)
    status("trial protected", 2, idle, 2, boot_state=trial)
    command(confirm, seconds=0.1)
    status("self-test deferred", 2, idle, 7, boot_state=trial)
    command(confirm, seconds=0.1)
    status("confirmed", 2, idle)
    command(reset, seconds=0.9)
    status("confirmation persisted", 2, idle)
    upload(images[3], 2)
    command(reset, seconds=1.4)
    status("unconfirmed trial", 3, idle, boot_state=trial)
    command(reset, seconds=1.5, interrupt=1500)
    status("rollback interrupted", 2, idle, interrupted=reset, preserve=True)

    upload(images[4], 2)
    rtt, = ElfImage((project / "build/cmake/fly_app").read_bytes()).writable_symbol_addresses("_SEGGER_RTT")
    script.append(f"fly_register_rtt {rtt:#x}")
    command(reset, seconds=1.8)
    script.append("fly_drain_rtt")
    verify(primary, images[4])
    script.extend(["machine Reset", 'emulation RunFor "1.0"', "fly_drain_rtt"])
    verify(primary, images[4])

    for start, end in regions:
        verify(start, flash[start:end])

    (project / "swap.resc").write_text("\n".join(script) + "\nquit\n", encoding="ascii")
    log = run([renode, "--console", "--disable-gui", "--plain", "--config", "renode.config",
               "-e", "include @swap.resc"], cwd=project, env=env).replace("\r", "")
    words = [int(x, 16) for x in re.findall(r"^0x([0-9A-Fa-f]+)$", log, re.MULTILINE)]
    width = len(stages[0][1]) + 3  # interrupted address, free stack words and heap bytes
    require(len(words) == width * len(stages), f"Incomplete Renode output: {log[-1200:]}")
    for index, (label, expected, interrupted) in enumerate(stages):
        row = words[width * index:width * (index + 1)]
        row, stack, heap = row[:-2], row[-2], row[-1]
        require(row[:-1] == expected, f"{label}: expected {expected}, got {row}")
        if interrupted:
            address = row[-1]
            if interrupted == transfer:
                require(candidate <= address < candidate + slot, f"Expected interrupted download, got {address:#x}")
            else:
                require(primary <= address < primary + slot or secondary <= address < candidate + slot,
                        f"{label}: expected reset inside a slot, got {address:#x}")
        detail = f", reset after write/erase at {row[-1]:#x}" if interrupted else ""
        if freertos:
            require(stack and heap, f"{label}: no FreeRTOS margin (stack={stack} words, heap={heap} bytes)")
            detail += f", minimum free stack={stack} words, heap={heap} bytes"
        print(f"{label}: V{row[2]}, state={row[3]}, boot={row[5]}, result={row[4]}{detail}")
    actual = [(int(a, 16), h) for a, h in re.findall(r"FLY_BIN_VERIFIED ([0-9a-f]+) ([0-9a-f]{64})", log)]
    require(actual == checks, f"Flash readback failed: {log[-1200:]}")
    output = b"".join(base64.b64decode(line) for line in re.findall(r"^FLY_RTT64 (\S+)$", log, re.MULTILINE))
    states = re.findall(rb"\[APP\] MCUboot version 4\.0\.0\+0 state=(\w+)", output)
    require(states == [b"trial", b"confirmed", b"confirmed"], f"Unexpected stock candidate RTT: {output!r}")
    for line in output.decode("utf-8", errors="replace").splitlines():
        if "[APP] MCUboot version 4.0.0+0" in line:
            print(line)
    print(f"PASS: {len(stages)} driver stages, stock V4 auto-confirmation and restart, {len(checks)} SHA-256 checks, simulated K4 Flash only")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", choices=TEMPLATES, default=TEMPLATES[0],
                        help="Use freertos-nanosig to report task stack and heap low-water marks")
    parser.add_argument("--custom-layout", action="store_true",
                        help="Exercise an 80 KiB BOOT and 512 KiB slots, including the gap before Core 1")
    parser.add_argument("--renode", default="renode")
    parser.add_argument("--imgtool", default=os.environ.get("FLY_MCUBOOT_IMGTOOL") or shutil.which("imgtool"))
    args = parser.parse_args()
    if not args.imgtool:
        parser.error("install imgtool==2.5.0 and pass --imgtool")
    os.environ["FLY_MCUBOOT_IMGTOOL"] = str(Path(args.imgtool).resolve())
    env = dict(os.environ, FLY_GUIDANCE="0")
    env.pop("FLY_MCUBOOT_SIGNING_KEY", None)
    with TemporaryDirectory(prefix="fly-swap-") as folder:
        project = generate(Path(folder).resolve(), env, args.template, enabled=True)
        images, primary, meta = prepare(project, env, custom_layout=args.custom_layout)
        exercise(project, env, args.renode, images, primary, meta, freertos=args.template == "freertos-nanosig")
