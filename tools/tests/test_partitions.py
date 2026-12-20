"""Verify physical erase boundaries, placement and the public application format."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

SDK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SDK / "tools/python"))
from partitions import generate, read, resolve, unique


def storage(*items):
    return [{"name": name, "size": size} for name, size in items]


class PartitionTests(unittest.TestCase):
    def setUp(self):
        self.flash = read(SDK / "arch/mcxn947/flash.json")
        self.profile = read(SDK / "templates/boards/frdm-mcxn947-core0/mcuboot/layout.json")

    def test_tail_order_and_incremental_generation(self):
        config = {"storage": storage(("params", "64K"), ("reserved", 131072))}
        rows, boot, ranges = resolve(config, self.flash)
        self.assertEqual(ranges, [("APP", 0, 0x1d0000)])
        self.assertIsNone(boot)
        self.assertEqual([row["address"] for row in rows], [0x1f0000, 0x1d0000])
        with TemporaryDirectory() as temp:
            output = Path(temp)
            header = output / "board/flash_ids.h"
            generate(output, rows, boot, ranges[0][2])
            self.assertIn("BOARD_FLASH_RESERVED,", header.read_text())
            generate(output, [], None, 0x200000)
            self.assertNotIn("BOARD_FLASH_RESERVED,", header.read_text())
        signed, layout, _ = resolve(config, self.flash, self.profile)
        self.assertEqual(rows, signed)
        self.assertEqual(layout["slot_size"], 824 * 1024)

    def test_nonuniform_erase_alignment_in_both_directions(self):
        self.flash.update(address="0x08000000", banks=[{"regions": [
            {"count": 4, "erase_size": "16K"}, {"count": 1, "erase_size": "64K"},
            {"count": 7, "erase_size": "128K"}]}])
        rows, _, ranges = resolve({"storage": storage(("logs", "896K"), ("params", "64K"), ("extra", "16K"))}, self.flash)
        self.assertEqual(ranges, [("APP", 0x08000000, 0x0800c000)])
        self.assertEqual(rows[1]["address"], 0x08010000)
        with self.assertRaisesRegex(ValueError, "131072"):
            resolve({"storage": storage(("params", "32K"))}, self.flash)
        with self.assertRaisesRegex(ValueError, "offset swap"):
            resolve({}, self.flash, self.profile)

    def test_only_array_order_matters(self):
        config = {"storage": storage(("params", "64K"), ("logs", "128K")), "slot": "auto", "boot": "64K"}
        original = resolve(config, self.flash, self.profile)
        self.assertEqual(original, resolve(json.loads(json.dumps(config, sort_keys=True)), self.flash, self.profile))
        config["storage"].append({"name": "factory", "size": "32K"})
        rows, _, _ = resolve(config, self.flash, self.profile)
        self.assertEqual(rows[:2], original[0])
        self.assertEqual(rows[2]["address"], 0x1c8000)
        config["storage"].reverse()
        self.assertNotEqual(rows[-1]["address"], resolve(config, self.flash, self.profile)[0][0]["address"])

    def test_fail_closed(self):
        for config in ({"reserved": {}}, {"storage": {}}, {"storage": [None]},
                       {"storage": [{"name": 1, "size": 8}]}, {"boot": False}, {"slot": "8KB"},
                       {"storage": [{"name": "a"}]}, {"storage": [{"name": "a", "size": "8K", "offset": 0}]},
                       {"storage": storage(("A", "8K"), ("a", "8K"))}, {"storage": storage(("count", "8K"))},
                       {"storage": storage(("wrong-name", "8K"))}, {"storage": storage(("a", "2M"))},
                       {"storage": storage(("a", "3M"))}, {"storage": storage(("params", 0))}):
            with self.subTest(config=config), self.assertRaises(ValueError):
                resolve(config, self.flash)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            json.loads('{"storage":[{"name":"params","size":"8K","size":"16K"}]}', object_pairs_hook=unique)

    def test_auto_fits_both_banks_and_offset(self):
        for boot in (8, 64, 80, 512):
            for storage in (8, 56, 64, 512, 992):
                config = {"boot": f"{boot}K", "storage": [{"name": "params", "size": f"{storage}K"}]}
                _, layout, ranges = resolve(config, self.flash, self.profile)
                expected = min(1024 - boot, 1024 - 8 - storage)
                self.assertEqual(layout["slot_size"], expected * 1024)
                self.assertEqual(ranges[-1][-1], (2048 - storage) * 1024)
                with self.assertRaisesRegex(ValueError, "maximum"):
                    resolve(dict(config, slot=f"{expected+8}K"), self.flash, self.profile)
