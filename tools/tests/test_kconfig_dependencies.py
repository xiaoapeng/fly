"""Regression coverage for direct CMake builds after indirect Kconfig edits."""

import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import sleep
import unittest


SDK = Path(__file__).resolve().parents[2]
NATIVE_BOARDS = {"Darwin": "host-macos-arm64", "Linux": "host-linux-x64", "Windows": "host-windows-x64"}


class KconfigDependencyTests(unittest.TestCase):
    def run_command(self, *command):
        result = subprocess.run(command, env=self.environment, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stdout)
        return result.stdout

    def test_direct_build_reconfigures_when_an_indirect_input_changes(self):
        board = NATIVE_BOARDS.get(platform.system())
        if board is None or shutil.which("cmake") is None:
            self.skipTest("CMake and a native FLY board are required")
        generators = [name for name, tool in (("Ninja", "ninja"), ("Unix Makefiles", "make"))
                      if shutil.which(tool) is not None and (name == "Ninja" or os.name != "nt")]
        if not generators:
            self.skipTest("Ninja or Unix Makefiles is required")
        self.environment = dict(os.environ, FLY_ROOT=str(SDK), FLY_AUTO_SETUP_PY="0")
        self.environment.pop("FLY_APP_SDK_DIR", None)

        for generator in generators:
            with self.subTest(generator=generator), TemporaryDirectory(prefix="fly kconfig deps ") as directory:
                app = Path(directory) / "test app"
                self.run_command(sys.executable, "-B", str(SDK / "tools/python/project_new.py"),
                                 "new", "kconfig-deps", "--board", board, "--template",
                                 "baremetal", "--no-tools", "--output", str(app))
                with (app / "Kconfig").open("a", encoding="utf-8") as config:
                    config.write('\nrsource "indirect config/parent"\n')
                indirect = app / "indirect config"
                indirect.mkdir()
                hidden = indirect / "child"
                hidden.write_text("config FLY_TEST_NUMBER\n    int\n    default 42\n", encoding="utf-8")
                older = indirect / "older"
                older.write_text("config FLY_TEST_NUMBER\n    int\n    default 17\n", encoding="utf-8")
                os.utime(older, (1, 1))
                selected = indirect / "selected"
                try:
                    selected.symlink_to(hidden.name)
                except OSError:
                    # Windows often requires an explicit privilege for this case.
                    if os.name != "nt":
                        raise
                    selected = hidden
                (indirect / "parent").write_text(f'rsource "{selected.name}"\n', encoding="utf-8")
                (app / "CMakeLists.txt").write_text("""cmake_minimum_required(VERSION 3.21)
include("${CMAKE_CURRENT_LIST_DIR}/tools/cmake/app-sdk.cmake")
include("${FLY_SDK_DIR}/cmake/fly-configure.cmake")
project(kconfig_dependencies LANGUAGES C)
file(APPEND "${CMAKE_CURRENT_BINARY_DIR}/configures.txt" "configured\n")
add_executable(probe main.c)
target_include_directories(probe PRIVATE "${FLY_CONFIG_DIR}")
""", encoding="utf-8")
                (app / "main.c").write_text(
                    '#include <stdio.h>\n#include "autoconf.h"\n'
                    'int main(void) { printf("%d\\n", CONFIG_FLY_TEST_NUMBER); return 0; }\n',
                    encoding="utf-8",
                )
                build = app / "build/cmake"
                probe = build / ("probe.exe" if os.name == "nt" else "probe")
                self.run_command("cmake", "-S", str(app), "-B", str(build), "-G", generator,
                                 f"-DPython3_EXECUTABLE:FILEPATH={sys.executable}")
                self.run_command("cmake", "--build", str(build))
                self.assertEqual(self.run_command(str(probe)).strip(), "42")

                # Some Make builds compare object and header timestamps in whole seconds.
                if generator == "Unix Makefiles":
                    sleep(1)
                hidden.write_text("config FLY_TEST_NUMBER\n    int\n    default 73\n", encoding="utf-8")
                self.run_command("cmake", "--build", str(build))
                self.assertEqual(self.run_command(str(probe)).strip(), "73")
                self.run_command("cmake", "--build", str(build))
                self.assertEqual((build / "configures.txt").read_text().splitlines(),
                                 ["configured", "configured"])

                if selected != hidden:
                    if generator == "Unix Makefiles":
                        sleep(1)
                    replacement = indirect / "replacement"
                    replacement.symlink_to(older.name)
                    replacement.replace(selected)
                    self.run_command("cmake", "--build", str(build))
                    self.assertEqual(self.run_command(str(probe)).strip(), "17")
                    self.run_command("cmake", "--build", str(build))
                    self.assertEqual((build / "configures.txt").read_text().splitlines(),
                                     ["configured", "configured", "configured"])


if __name__ == "__main__":
    unittest.main()
