"""Common CMake packaging must resolve target outputs and recover deleted images."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


SDK = Path(__file__).resolve().parents[2]
TOOLS = {tool: shutil.which("arm-none-eabi-" + tool)
         for tool in ("gcc", "objcopy", "objdump", "size")}


@unittest.skipUnless(shutil.which("cmake") and all(TOOLS.values()), "CMake and ARM GNU tools required")
class FirmwareBuildOutputsTests(unittest.TestCase):
    def run_cmake(self, *args):
        result = subprocess.run(
            ["cmake", *map(str, args)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_deleted_binary_is_rebuilt_without_relinking(self):
        for generator, tool in (("Ninja", "ninja"), ("Unix Makefiles", "make")):
            with self.subTest(generator=generator), TemporaryDirectory(prefix="fly firmware outputs ") as directory:
                if not shutil.which(tool):
                    self.skipTest(f"{tool} is unavailable")
                project = Path(directory)
                build = project / "build"
                build.mkdir()
                packs = build / "fly-packs.cmake"
                packs.write_text("set(FLY_PACK_SYMBOL_FINGERPRINT first)\n")
                (project / "main.c").write_text("int main(void) { return 7; }\n", encoding="utf-8")
                external_binary = b"external boot firmware"
                (project / "external boot.bin").write_bytes(external_binary)
                (project / "link.ld").write_text(
                    "ENTRY(main)\nSECTIONS { .text 0x1000 : { *(.text*) *(.rodata*) } }\n",
                    encoding="utf-8",
                )
                packaging = project / "packaging"
                packaging.mkdir()
                (packaging / "CMakeLists.txt").write_text("""
add_fixture_firmware(nested)
set_target_properties(nested PROPERTIES OUTPUT_NAME nested-firmware SUFFIX .elf)
fly_add_target_bin(nested)
fly_add_firmware_image(raw IMAGE_NAME fixture CHIP chip
    FIRMWARE_LIST "APP:1.0.0:0x1000:0x1000:../firmware.bin")
""", encoding="utf-8")
                (project / "CMakeLists.txt").write_text(f"""
cmake_minimum_required(VERSION 3.21)
project(firmware_outputs C)
include("{SDK.as_posix()}/cmake/tool-chain-general.cmake")
include("{SDK.as_posix()}/cmake/firmware-image.cmake")
function(add_fixture_firmware target)
    add_executable("${{target}}" ${{ARGN}} "${{CMAKE_SOURCE_DIR}}/main.c")
    target_compile_options("${{target}}" PRIVATE -mcpu=cortex-m4 -mthumb -g)
    target_link_options("${{target}}" PRIVATE -mcpu=cortex-m4 -mthumb -nostdlib
        "-T${{CMAKE_SOURCE_DIR}}/link.ld")
endfunction()
add_fixture_firmware(firmware)
add_fixture_firmware(optional EXCLUDE_FROM_ALL)
add_fixture_firmware(late)
fly_add_firmware_image(default IMAGE_NAME fixture CHIP chip
    FIRMWARE_LIST "APP:1.0.0:0x1000:0x1000:firmware.bin"
    SYMBOLS APP firmware)
fly_add_firmware_image(mixed IMAGE_NAME fixture CHIP chip
    FIRMWARE_TARGETS "APP:1.0.0:0x1000:0x1000:nested"
    FIRMWARE_LIST "BOOT:2.0.0:0x2000:0x1000:${{CMAKE_SOURCE_DIR}}/external boot.bin")
add_subdirectory(packaging EXCLUDE_FROM_ALL)
set(FLY_PACK_TARGET firmware)
include("${{CMAKE_BINARY_DIR}}/fly-packs.cmake")
fly_add_target_bin(firmware)
if(CMAKE_GENERATOR MATCHES "Makefiles")
    # Simulate old images whose timestamps are not older than the relinked ELF.
    add_custom_command(TARGET firmware POST_BUILD
        COMMAND "${{CMAKE_COMMAND}}" -E touch_nocreate firmware.bin firmware.hex)
endif()
fly_add_target_bin(optional)
fly_add_target_bin(late)
set_property(TARGET late PROPERTY FIXTURE_EXCLUDED ON)
set_property(TARGET late PROPERTY EXCLUDE_FROM_ALL "$<BOOL:$<TARGET_PROPERTY:FIXTURE_EXCLUDED>>")
set(FLY_FIRMWARE_NAME fixture)
set(FLY_BOARD_CHIP chip)
set_target_properties(optional PROPERTIES
    FLY_FIRMWARE_PARTITION APP FLY_FIRMWARE_ADDRESS 0x1000
    FLY_FIRMWARE_VERSION 3.2.1 FLY_FIRMWARE_CAPACITY 0x1000)
fly_add_firmware_image(optional TARGETS optional)
""", encoding="utf-8")
                self.run_cmake(
                    "-S", project, "-B", build, "-G", generator, "-DCMAKE_BUILD_TYPE=Debug",
                    "-DCMAKE_SYSTEM_NAME=Generic",
                    "-DCMAKE_TRY_COMPILE_TARGET_TYPE=STATIC_LIBRARY", f"-DCMAKE_C_COMPILER={TOOLS['gcc']}",
                    f"-DCMAKE_OBJCOPY={TOOLS['objcopy']}", f"-DCMAKE_OBJDUMP={TOOLS['objdump']}",
                    f"-DCMAKE_SIZE={TOOLS['size']}", f"-DPython3_EXECUTABLE={sys.executable}",
                )
                self.run_cmake("--build", build, "-j", "2")
                for name in ("optional", "optional.debug", "optional.bin", "optional.hex",
                             "late", "late.bin", "packaging/nested-firmware.elf", "packaging/nested.bin"):
                    self.assertFalse((build / name).exists(), f"Default build generated {name}")
                self.run_cmake("--build", build, "--target", "mixed_make_img", "-j", "2")
                package = project / "image/Debug/mixed"
                partitions = json.loads((package / "manifest.json").read_text(encoding="utf-8"))["partitions"]
                app, boot = partitions
                self.assertEqual((app["name"], app["origin"]), ("APP", "built"))
                self.assertEqual((boot["name"], boot["origin"], boot["symbols"]), ("BOOT", "external", None))
                self.assertEqual((package / boot["bin"]["path"]).read_bytes(), external_binary)

                nested_elf = build / "packaging" / "nested-firmware.elf"
                nested_debug = build / "packaging" / "nested.debug"
                nested_bin = build / "packaging" / "nested.bin"
                self.assertEqual(app["symbols"]["elf"]["path"], "symbols/APP.elf")
                self.assertEqual(app["symbols"]["debug_file"]["path"], "symbols/APP.debug")
                self.assertEqual((package / "symbols/APP.debug").read_bytes(), nested_debug.read_bytes())
                self.assertIn(b"APP.debug\0", (package / "symbols/APP.elf").read_bytes())
                self.assertIn(b"nested.debug\0", nested_elf.read_bytes())
                nested_contents = nested_bin.read_bytes()
                self.assertEqual((package / app["bin"]["path"]).read_bytes(), nested_contents)
                nested_mtimes = {path: path.stat().st_mtime_ns for path in (nested_elf, nested_debug)}
                nested_bin.unlink()
                self.run_cmake("--build", build, "--target", "mixed_make_img", "-j", "2")
                self.assertEqual(nested_bin.read_bytes(), nested_contents)
                self.assertEqual({path: path.stat().st_mtime_ns for path in nested_mtimes}, nested_mtimes)

                self.run_cmake("--build", build, "--target", "optional_make_img", "-j", "2")
                manifest = json.loads((project / "image/Debug/optional/manifest.json").read_text(encoding="utf-8"))
                self.assertEqual((manifest["firmware_name"], manifest["chip"]), ("fixture", "chip"))
                part, = manifest["partitions"]
                self.assertEqual((part["name"], part["version"], part["address"], part["capacity"]),
                                 ("APP", "v3.2.1", "0x1000", 4096))
                self.assertEqual((project / "image/Debug/optional/symbols/APP.debug").read_bytes(),
                                 (build / "optional.debug").read_bytes())
                optional_elf = build / "optional"
                optional_bin = build / "optional.bin"
                optional_contents = optional_bin.read_bytes()
                optional_mtime = optional_elf.stat().st_mtime_ns
                optional_bin.unlink()
                self.run_cmake("--build", build, "--target", "optional_make_img", "-j", "2")
                self.assertEqual(optional_bin.read_bytes(), optional_contents)
                self.assertEqual(optional_elf.stat().st_mtime_ns, optional_mtime)

                artifacts = [build / name for name in ("firmware", "firmware.debug", "firmware.bin", "firmware.hex")]
                elf, debug, binary, hex_file = artifacts
                contents = {path: path.read_bytes() for path in artifacts}
                symbol_mtimes = {path: path.stat().st_mtime_ns for path in (elf, debug)}
                for target in ("default_make_img", "raw_make_img"):
                    binary.unlink()
                    self.run_cmake("--build", build, "--target", target, "-j", "2")
                    self.assertEqual(binary.read_bytes(), contents[binary])
                hex_file.unlink()
                self.run_cmake("--build", build, "-j", "2")
                self.assertEqual(hex_file.read_bytes(), contents[hex_file])

                for path in (elf, debug):
                    self.assertEqual(path.read_bytes(), contents[path])
                    self.assertEqual(path.stat().st_mtime_ns, symbol_mtimes[path], f"Rebuilt {path.name}")
                mtimes = {path: path.stat().st_mtime_ns for path in artifacts}
                self.run_cmake("--build", build, "-j", "2")
                self.assertEqual({path: path.stat().st_mtime_ns for path in artifacts}, mtimes)

                # A stripped ELF alone cannot recreate DWARF. Exercise both a
                # normal build and direct packaging of a renamed nested ELF.
                for target, symbols in (("all", debug), ("mixed_make_img", nested_debug)):
                    original = symbols.read_bytes()
                    symbols.unlink()
                    self.run_cmake("--build", build, "--target", target, "-j", "2")
                    self.assertEqual(symbols.read_bytes(), original)
                mtimes = {path: path.stat().st_mtime_ns for path in (*artifacts, nested_elf, nested_debug)}
                for target in ("default_make_img", "mixed_make_img"):
                    self.run_cmake("--build", build, "--target", target, "-j", "2")
                self.assertEqual({path: path.stat().st_mtime_ns for path in mtimes}, mtimes)

                # Change only the link result and the configuration fingerprint.
                # Pin the input mtime to the old ELF to exercise coarse clocks
                # deterministically, including on CI with a newer Make.
                script = project / "link.ld"
                script.write_text(script.read_text().replace("*(.rodata*)", "*(.rodata*) BYTE(42)"))
                packs.write_text("set(FLY_PACK_SYMBOL_FINGERPRINT second)\n")
                os.utime(packs, ns=(mtimes[elf], mtimes[elf]))
                self.run_cmake("-S", project, "-B", build)
                self.run_cmake("--build", build, "--target", "default_make_img", "-j", "2")
                self.assertNotEqual(binary.read_bytes(), contents[binary])
                self.assertNotEqual(hex_file.read_bytes(), contents[hex_file])
                mtimes = {path: path.stat().st_mtime_ns for path in artifacts}
                self.run_cmake("-S", project, "-B", build)
                self.run_cmake("--build", build, "--target", "default_make_img", "-j", "2")
                self.assertEqual({path: path.stat().st_mtime_ns for path in artifacts}, mtimes)


if __name__ == "__main__":
    unittest.main()
