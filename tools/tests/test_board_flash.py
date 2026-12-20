"""用内存后端检查 FRDM 存储分区边界、短写和擦除行为。"""

from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest


BOARD = Path(__file__).resolve().parents[2] / "templates/boards/frdm-mcxn947-core0"
CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")


@unittest.skipUnless(CC, "C compiler required")
class BoardFlashTest(unittest.TestCase):
    def test_storage_access(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "board").mkdir()
            (root / "board/flash_ids.h").write_text("""
typedef enum { BOARD_FLASH_PARAMS, BOARD_FLASH_LOGS, BOARD_FLASH_COUNT } board_flash_id_t;
#define BOARD_FLASH_PARTITIONS {{16384, 8192}, {0, 16384}}
""", encoding="utf-8")
            (root / "mcx_flash.h").write_text("""
#include <stdint.h>
#define FSL_FEATURE_FLASH_PFLASH_PHRASE_SIZE 16
#define FSL_FEATURE_FLASH_PFLASH_SECTOR_SIZE 8192
void mcx_flash_read(uint32_t base, void *dest, uint32_t size);
uint32_t mcx_flash_write(uint32_t base, const void *src, uint32_t size);
int mcx_flash_erase(uint32_t base, uint32_t size);
""", encoding="utf-8")
            exe = root / "test.exe"
            subprocess.run([CC, "-std=c11", "-Wall", "-Wextra", "-Werror", "-DCONFIG_BOARD_FLASH=1",
                            "-I", root, "-I", BOARD / "include", BOARD / "flash.c",
                            Path(__file__).with_name("board_flash_test.c"), "-o", exe], check=True)
            subprocess.run([exe], check=True)
