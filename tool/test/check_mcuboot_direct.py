"""Exercise the MCXN947 update API without the demo mailbox transport in Renode."""

import argparse
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory

from check_mcuboot_project import SDK, TEMPLATES, build, generate, require, run


def verify(project, env, renode):
    shutil.copyfile(Path(__file__).with_name("mcuboot_direct.c"), project / "app/biz/update.c")
    with (project / "CMakeLists.txt").open("a", encoding="utf-8") as cmake:
        cmake.write('\ntarget_link_options(fly_app PRIVATE "-Wl,--wrap=flash_area_erase,--wrap=flash_area_write")\n')
    build(project, env, "--no-export")
    shutil.copyfile(SDK / "templates/tools/renode/models/frdm-mcxn947-core0.repl", project / "board.repl")
    (project / "blank.bin").write_bytes(b"\xff" * 0x200000)
    (project / "direct.resc").write_text("""
mach create "direct"
machine LoadPlatformDescription @board.repl
sysbus LoadBinary @blank.bin 0
sysbus LoadBinary @build/cmake/fly_boot.bin 0
sysbus LoadBinary @build/cmake/app.signed.bin 0x10000
cpu VectorTableOffset 0
emulation RunFor "1"
sysbus ReadDoubleWord 0x20055000
sysbus ReadDoubleWord 0x20055004
sysbus ReadDoubleWord 0x20055008
sysbus ReadDoubleWord 0x2005500c
quit
""", encoding="ascii")
    log = run([renode, "--console", "--disable-gui", "--plain", "--config", "renode.config",
               "-e", "include @direct.resc"], cwd=project, env=env)
    words = [int(x, 16) for x in re.findall(r"^0x([0-9A-Fa-f]+)$", log.replace("\r", ""), re.MULTILINE)]
    require(words == [1, 32, 5, 0x31594C46], f"Expected downloading before erase, 32 received, error. Got {words}\n{log[-800:]}")
    print("Direct MCUboot API status before erase, after write and after failure PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--renode", default="renode")
    args = parser.parse_args()
    env = dict(os.environ, FLY_GUIDANCE="0")
    env.pop("FLY_MCUBOOT_SIGNING_KEY", None)
    with TemporaryDirectory(prefix="fly-direct-") as folder:
        verify(generate(Path(folder).resolve(), env, TEMPLATES[0], enabled=True), env, args.renode)
