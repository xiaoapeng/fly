"""Exercise the MCXN947 update API with simulated write errors in Renode."""

import argparse
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from check_mcuboot_project import TEMPLATES, build, generate, require, run, write_layout
from check_mcuboot_swap import TEST_BASE, install_driver


def verify(project, env, renode):
    write_layout(project, storage=[dict(name="params", size="64K")])
    install_driver(project, "mcuboot_direct.c")
    with (project / "CMakeLists.txt").open("a", encoding="utf-8") as cmake:
        cmake.write('\ntarget_link_options(fly_app PRIVATE "-Wl,--wrap=FLASH_CMD_EraseSector,--wrap=FLASH_CMD_ProgramPhrase")\n')
    build(project, env, "--no-export")
    (project / "blank.bin").write_bytes(b"\xff" * 0x200000)
    reads = "\n".join(f"sysbus ReadDoubleWord {TEST_BASE + i * 4:#x}" for i in range(15))
    (project / "direct.resc").write_text(f"""
mach create "direct"
machine LoadPlatformDescription @board.repl
sysbus LoadBinary @blank.bin 0
sysbus LoadBinary @build/cmake/boot/fly_boot.bin 0
sysbus LoadBinary @build/cmake/app_signed.signed.bin 0x10000
cpu VectorTableOffset 0
emulation RunFor "1"
{reads}
quit
""", encoding="ascii")
    log = run([renode, "--console", "--disable-gui", "--plain", "--config", "renode.config",
               "-e", "include @direct.resc"], cwd=project, env=env)
    words = [int(x, 16) for x in re.findall(r"^0x([0-9A-Fa-f]+)$", log.replace("\r", ""), re.MULTILINE)]
    require(words == [1, 32, 2048, 5, 0, 0, 0, 1, 23, 0, 0, 31, 0, 0, 0], f"Expected isolated errors and clean retries. Got {words}\n{log[-800:]}")
    print("Direct MCUboot API progress, Flash error isolation, abort and confirmation retry PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--renode", default="renode")
    args = parser.parse_args()
    env = dict(os.environ, FLY_GUIDANCE="0")
    env.pop("FLY_MCUBOOT_SIGNING_KEY", None)
    with TemporaryDirectory(prefix="fly-direct-") as folder:
        verify(generate(Path(folder).resolve(), env, TEMPLATES[0], enabled=True), env, args.renode)
