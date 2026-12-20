"""Build two independent executables against registered CMake components."""

from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest


SDK = Path(__file__).resolve().parents[2]


@unittest.skipUnless(shutil.which("cmake") and shutil.which("cc"), "CMake and a host C compiler required")
class ComponentLinkTests(unittest.TestCase):
    def test_aggregate_and_selected_components_forward_objects_and_usage_requirements(self):
        with TemporaryDirectory(prefix="fly components ") as tmp:
            project = Path(tmp)
            (project / "CMakeLists.txt").write_text(f"""
cmake_minimum_required(VERSION 3.21)
project(components C)
include("{SDK.as_posix()}/cmake/package.cmake")
add_library(first OBJECT first.c)
add_library(second OBJECT second.c)
target_compile_definitions(first PUBLIC FIRST)
fly_register_package_library(pair first second)
add_library(extra OBJECT extra.c)
target_compile_definitions(extra PUBLIC EXTRA)
fly_register_package_library(extra)
add_executable(aggregate aggregate.c)
target_link_libraries(aggregate PRIVATE fly::packages)
add_executable(selected selected.c)
target_link_libraries(selected PRIVATE fly::pair)
""", encoding="utf-8")
            for name in ("first", "second", "extra"):
                (project / f"{name}.c").write_text(f"int {name}(void) {{ return 0; }}\n", encoding="utf-8")
            common = "int first(void), second(void), extra(void);\n"
            (project / "aggregate.c").write_text(common + """
#if !defined(FIRST) || !defined(EXTRA)
#error missing component definitions
#endif
int main(void) { return first() + second() + extra(); }
""", encoding="utf-8")
            (project / "selected.c").write_text(common + """
#if !defined(FIRST) || defined(EXTRA)
#error wrong component definitions
#endif
int extra(void) { return 0; }
int main(void) { return first() + second(); }
""", encoding="utf-8")
            for command in (["cmake", "-S", ".", "-B", "build"], ["cmake", "--build", "build"]):
                result = subprocess.run(command, cwd=project, text=True, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, timeout=60)
                self.assertEqual(result.returncode, 0, result.stdout)
