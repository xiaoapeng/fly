"""Exercise section placement in ARM board linker scripts."""

import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest


SDK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SDK / "tools/python"))

from firmware_elf import ElfImage


BOARDS = SDK / "templates/boards"
LINKER_SCRIPTS = {
    "arduino-uno-r4-minima": "arduino-uno-r4-minima/flash.ld",
    "frdm-mcxn947-core0": "frdm-mcxn947-core0/MCXN947_cm33_core0_flash.ld",
    "gd32e230c8": "gd32e230c8/flash.ld",
    "gd32e535vet6": "gd32e535vet6/flash.ld",
    "gd32f103rc": "gd32f103rc/flash.ld",
    "hc32f460petb": "hc32f460petb/flash.ld",
    "max32652-evkit": "max32652-evkit/flash.ld",
    "npcx9m6fb-evb": "npcx9m6fb-evb/sram.ld",
    "quickfeather": "shared/eos-s3/sram.ld",
    "renesas-ek-ra2e1": "renesas-ek-ra2e1/flash.ld",
    "silabs-brd4118a": "shared/silabs-mg26/flash.ld.in",
    "stm32h750vb": "shared/stm32/flash.ld.in",
    "zolertia-firefly": "zolertia-firefly/flash.ld",
}

# The dummy vectors also satisfy the GD32E535 and HC32F460 linker assertions.
STARTUP = """
    .syntax unified
    .thumb
    .section .isr_vector,"a",%progbits
    .space 64
    .section .vectors,"a",%progbits
    .space 640
    .section .icg_sec,"a",%progbits
    .space 32

    .section .text.Reset_Handler,"ax",%progbits
    .global Reset_Handler
    .thumb_func
Reset_Handler:
    ldr r0, =__start_ns_init_fini_array
    ldr r1, =__end_ns_init_fini_array
    ldr r2, =odd_sized_constant
    b .
    .ltorg

    .section .rodata.odd_sized_constant,"a",%progbits
odd_sized_constant:
    .byte 0x11

    .section .rodata.discarded,"a",%progbits
    .global discarded
discarded:
    .byte 0x22
"""

# Two 32-bit slots per record. Emit the higher priority number first so the
# test distinguishes linker sorting from simply retaining the input order.
RECORDS = """
    .section .ns_init_fini_array.020,"a",%progbits
    .balign 4
    .word 0x20202020, 0x21212121

    .section .ns_init_fini_array.010,"a",%progbits
    .balign 4
    .word 0x10101010, 0x11111111
"""
SORTED_RECORDS = struct.pack("<4I", 0x10101010, 0x11111111, 0x20202020, 0x21212121)


@unittest.skipUnless(all(shutil.which(tool) for tool in ("arm-none-eabi-gcc", "arm-none-eabi-nm")),
                     "ARM GNU toolchain unavailable")
class BoardLinkerLayoutTests(unittest.TestCase):
    def run_tool(self, *command):
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def check_registries(self, with_records):
        with tempfile.TemporaryDirectory(prefix="fly linker ") as tmp:
            workspace = Path(tmp)
            source = workspace / "registry.s"
            source.write_text(STARTUP + (RECORDS if with_records else ""), encoding="utf-8")
            obj = workspace / "registry.o"
            self.run_tool("arm-none-eabi-gcc", "-mcpu=cortex-m0", "-mthumb", "-c", source, "-o", obj)

            for board, script_name in LINKER_SCRIPTS.items():
                with self.subTest(board=board):
                    manifest = json.loads((BOARDS / board / "pack.json").read_text(encoding="utf-8"))
                    memory = {region["id"]: region for region in manifest["board"]["memories"]}
                    code = memory.get("app-flash") or memory["app-code"]
                    linker_script = BOARDS / script_name
                    link_options = ["-Wl,--gc-sections"]
                    if board == "hc32f460petb":
                        # This script normally gets these symbols from chip startup code.
                        fixture_ram = memory["app-ram"]["address"]
                        link_options += [
                            f"-Wl,--defsym=__HeapLimit={fixture_ram:#x}",
                            f"-Wl,--defsym=__StackLimit={fixture_ram:#x}",
                            f"-Wl,--defsym=__StackTop={fixture_ram:#x}",
                        ]
                    if linker_script.suffix == ".in":
                        data = memory["app-ram"]
                        settings = {
                            "FLY_FLASH_ADDRESS": code["address"],
                            "FLY_FLASH_SIZE": code["size"],
                            "FLY_STM32_FLASH_SIZE": code["size"],
                            "FLY_STM32_RAM_ADDRESS": data["address"],
                            "FLY_STM32_RAM_SIZE": data["size"],
                        }
                        script = linker_script.read_text(encoding="utf-8")
                        for name, value in settings.items():
                            script = script.replace(f"@{name}@", hex(value))
                        linker_script = workspace / "board.ld"
                        linker_script.write_text(script, encoding="utf-8")

                    elf = workspace / "registry.elf"
                    self.run_tool("arm-none-eabi-gcc", "-mcpu=cortex-m0", "-mthumb", "-nostdlib",
                                  *link_options, "-T", linker_script, obj, "-o", elf)
                    symbols = {
                        name: int(address, 16)
                        for address, _, name in (
                            line.split() for line in
                            self.run_tool("arm-none-eabi-nm", "--defined-only", elf).splitlines()
                        )
                    }
                    start = symbols["__start_ns_init_fini_array"]
                    end = symbols["__end_ns_init_fini_array"]
                    expected = SORTED_RECORDS if with_records else b""
                    self.assertNotIn("discarded", symbols)
                    self.assertEqual(start % 4, 0)
                    self.assertEqual(end - start, len(expected))
                    self.assertGreaterEqual(start, code["address"])
                    self.assertLessEqual(end, code["address"] + code["size"])
                    if with_records:
                        image = ElfImage(elf.read_bytes())
                        records = [
                            section.data[start - section.address:end - section.address]
                            for section in image.loadable
                            if section.address <= start and end <= section.address + len(section.data)
                        ]
                        self.assertEqual(records, [expected])

    def test_registry_keeps_sorted_records_in_loadable_code(self):
        self.check_registries(with_records=True)

    def test_registry_without_records_has_aligned_empty_range(self):
        self.check_registries(with_records=False)

    @unittest.skipUnless(shutil.which("arm-none-eabi-readelf"), "ARM GNU readelf unavailable")
    def test_hc32_heap_and_stack_are_allocated_nobits(self):
        reservations = """
            .global __HeapLimit, __StackLimit, __StackTop
            .section .heap,"aw",%nobits
            .balign 8
            .space 8192
        __HeapLimit:
            .section .stack,"aw",%nobits
            .balign 8
        __StackLimit:
            .space 8192
        __StackTop:
        """
        with tempfile.TemporaryDirectory(prefix="fly hc32 linker ") as tmp:
            source = Path(tmp) / "startup.s"
            elf = Path(tmp) / "app.elf"
            source.write_text(STARTUP + reservations, encoding="utf-8")
            self.run_tool("arm-none-eabi-gcc", "-mcpu=cortex-m4", "-mthumb", "-nostdlib",
                          "-Wl,--gc-sections", "-T", BOARDS / LINKER_SCRIPTS["hc32f460petb"],
                          source, "-o", elf)
            sections = self.run_tool("arm-none-eabi-readelf", "-SW", elf)
            self.assertRegex(sections, r"\.heap_stack\s+NOBITS\s+\w+\s+\w+\s+0*4000\s+\w+\s+WA\b")


if __name__ == "__main__":
    unittest.main()
