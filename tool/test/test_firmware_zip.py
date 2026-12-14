import errno
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

from firmware_zip import ZIP_NAME_LIMIT, publish_new_zip, select_zip_path, zip_name_candidates


class FirmwareZipNames(unittest.TestCase):
    def setUp(self):
        self.manifest = {
            "firmware_name": "quick-demo",
            "target": "default",
            "build_type": "Release",
            "artifact_id": "499fe71408e1" + "a" * 52,
            "partitions": [{"name": "APP", "version": "v1.2.3"}],
        }

    def test_default_and_export_names_follow_selected_manifest(self):
        names = zip_name_candidates(self.manifest, "firmware")
        self.assertEqual(next(names), "quick-demo_firmware_Release_default_APP-v1.2.3_499fe71408e1.zip")
        names = zip_name_candidates(self.manifest, "jlink-offline", export_id="b" * 64)
        self.assertEqual(next(names), "quick-demo_jlink-offline_Release_default_APP-v1.2.3_499fe71408e1_bbbbbbbbbbbb.zip")

    def test_partitions_sort_by_name(self):
        self.manifest["partitions"].insert(0, {"name": "BOOT", "version": "v1.0.0"})
        name = next(zip_name_candidates(self.manifest, "firmware"))
        self.assertIn("_APP-v1.2.3_BOOT-v1.0.0_", name)

    def test_unsafe_and_long_fields_keep_safe_distinct_names_at_all_id_lengths(self):
        self.manifest.update(firmware_name="CON.report 支持", build_type="Release" * 90, target="target" * 90)
        self.manifest["partitions"] *= 40
        other = dict(self.manifest, target=self.manifest["target"] + "suffix")
        options = {"export_id": "c" * 64}
        names = list(zip_name_candidates(self.manifest, "jlink-offline", **options))
        self.assertEqual(names, list(zip_name_candidates(self.manifest, "jlink-offline", **options)))
        self.assertEqual(len(names), len(set(names)))
        self.assertNotEqual(names[0], next(zip_name_candidates(other, "jlink-offline", **options)))
        for name in names:
            self.assertLessEqual(len(name), ZIP_NAME_LIMIT)
            self.assertRegex(name, re.compile(r"^[A-Za-z0-9._-]+\.zip$"))
            self.assertFalse(name.upper().startswith("CON."))
            self.assertIn("_jlink-offline_", name)
        self.assertIn("_" + self.manifest["artifact_id"] + "_" + "c" * 64 + ".zip", names[-1])

    def test_case_insensitive_collision_and_reuse_after_collision_is_removed(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            standard = select_zip_path(directory, self.manifest, "firmware")
            blocker = standard.with_name(standard.name.upper())
            blocker.write_bytes(b"another ZIP")
            selected = select_zip_path(directory, self.manifest, "firmware")
            self.assertNotEqual(selected.name.casefold(), blocker.name.casefold())
            self.assertTrue(selected.name.endswith("_499fe71408e1aaaa.zip"))
            selected.write_bytes(b"complete ZIP")
            self.assertEqual(blocker.read_bytes(), b"another ZIP")
            blocker.unlink()
            self.assertEqual(select_zip_path(directory, self.manifest, "firmware",
                                             matches=lambda path: path.read_bytes() == b"complete ZIP"), selected)


    def test_publication_on_a_filesystem_without_hard_links(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            staged = directory / "staged.zip"
            staged.write_bytes(b"new")
            target = directory / "target.zip"
            target.write_bytes(b"old")
            with patch("firmware_zip.os.link", side_effect=OSError(errno.ENOTSUP, "no hard links")):
                with self.assertRaises(FileExistsError):
                    publish_new_zip(staged, target)
                self.assertEqual(target.read_bytes(), b"old")
                fresh = directory / "fresh.zip"
                publish_new_zip(staged, fresh)
            self.assertEqual(fresh.read_bytes(), b"new")
