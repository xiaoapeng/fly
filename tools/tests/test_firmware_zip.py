from datetime import datetime, timezone
import errno
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

import firmware_zip
from firmware_zip import ZIP_NAME_LIMIT, publish_new_zip, select_zip_path, zip_name_candidates


class FirmwareZipNames(unittest.TestCase):
    def setUp(self):
        self.manifest = {
            "firmware_name": "quick-demo",
            "target": "default",
            "build_type": "Release",
            "created_at": "2026-01-01T23:59:59.999999Z",
            "artifact_id": "499fe71408e1" + "a" * 52,
            "partitions": [{"name": "APP", "version": "v1.2.3"}],
        }

    def test_default_and_export_names_follow_selected_manifest(self):
        stamp = datetime(2026, 1, 1, 23, 59, 59, tzinfo=timezone.utc).astimezone().strftime("%Y%m%d-%H%M%S")
        names = zip_name_candidates(self.manifest, "firmware")
        self.assertEqual(next(names), f"quick-demo_Release_APP-v1.2.3_{stamp}_499fe714_firmware.zip")
        names = zip_name_candidates(self.manifest, "jlink", export_id="b" * 64)
        self.assertEqual(next(names), f"quick-demo_Release_APP-v1.2.3_{stamp}_499fe714_jlink.zip")

    def test_partitions_sort_by_name(self):
        self.manifest["partitions"].insert(0, {"name": "BOOT", "version": "v1.0.0"})
        name = next(zip_name_candidates(self.manifest, "firmware"))
        self.assertIn("_APP-v1.2.3_BOOT-v1.0.0_", name)

    def test_unsafe_and_long_fields_keep_safe_distinct_names_at_all_id_lengths(self):
        self.manifest.update(firmware_name="CON.report 支持", build_type="Release" * 90, target="target" * 90)
        self.manifest["partitions"] *= 40
        other = dict(self.manifest, target=self.manifest["target"] + "suffix")
        options = {"export_id": "c" * 64}
        names = list(zip_name_candidates(self.manifest, "jlink", **options))
        self.assertEqual(names, list(zip_name_candidates(self.manifest, "jlink", **options)))
        self.assertEqual(len(names), len(set(names)))
        self.assertNotEqual(names[0], next(zip_name_candidates(other, "jlink", **options)))
        for name in names:
            self.assertLessEqual(len(name), ZIP_NAME_LIMIT)
            self.assertRegex(name, re.compile(r"^[A-Za-z0-9._-]+\.zip$"))
            self.assertFalse(name.upper().startswith("CON."))
            self.assertTrue(name.endswith("_jlink.zip"))
        self.assertIn("_" + self.manifest["artifact_id"] + "_" + "c" * 64 + "_jlink.zip", names[-1])

    def test_longest_provider_and_full_ids_fit_with_timestamp(self):
        self.manifest.update(firmware_name="x" * 80, target="custom-" * 25, build_type="type" * 30)
        name = list(zip_name_candidates(self.manifest, "x" * 16, export_id="e" * 64))[-1]
        self.assertLessEqual(len(name), ZIP_NAME_LIMIT)
        self.assertRegex(name, r"_\d{8}-\d{6}_[0-9a-f]{64}_e{64}_x{16}\.zip$")

    def test_case_insensitive_collision_and_reuse_after_collision_is_removed(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            standard = select_zip_path(directory, self.manifest, "firmware")
            blocker = standard.with_name(standard.name.upper())
            blocker.write_bytes(b"another ZIP")
            selected = select_zip_path(directory, self.manifest, "firmware")
            self.assertNotEqual(selected.name.casefold(), blocker.name.casefold())
            self.assertTrue(selected.name.endswith("_499fe71408e1_firmware.zip"))
            selected.write_bytes(b"complete ZIP")
            self.assertEqual(blocker.read_bytes(), b"another ZIP")
            blocker.unlink()
            self.assertEqual(select_zip_path(directory, self.manifest, "firmware",
                                             matches=lambda path: path.read_bytes() == b"complete ZIP"), selected)


class FirmwareZipPublication(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        directory = Path(temporary.name)
        self.staged = directory / "staged.zip"
        self.staged.write_bytes(b"complete new ZIP")
        self.target = directory / "target.zip"

    def test_publication_never_replaces_an_existing_target(self):
        self.target.write_bytes(b"old ZIP")
        with self.assertRaises(FileExistsError):
            publish_new_zip(self.staged, self.target)
        self.assertEqual(self.target.read_bytes(), b"old ZIP")
        self.assertEqual(self.staged.read_bytes(), b"complete new ZIP")

    @unittest.skipUnless(sys.platform in ("darwin", "linux"), "requires a native POSIX fallback")
    def test_publication_without_hard_links(self):
        with patch("firmware_zip.os.link", side_effect=OSError(errno.ENOTSUP, "no hard links")):
            try:
                publish_new_zip(self.staged, self.target)
            except OSError as error:
                if error.errno != errno.ENOTSUP:
                    raise
                self.assertFalse(self.target.exists())
                self.assertEqual(self.staged.read_bytes(), b"complete new ZIP")
                self.skipTest(str(error))
        self.assertEqual(self.target.read_bytes(), b"complete new ZIP")

    @unittest.skipUnless(sys.platform in ("darwin", "linux"), "requires a native POSIX fallback")
    def test_publication_without_hard_links_preserves_late_collision(self):
        rename_exclusive = firmware_zip._rename_zip_exclusive
        rename = os.rename

        def publish_with_late_collision(operation, source, destination):
            self.target.write_bytes(b"ZIP published by another writer")
            return operation(source, destination)

        with patch("firmware_zip.os.link", side_effect=OSError(errno.ENOTSUP, "no hard links")), \
                patch("firmware_zip._rename_zip_exclusive",
                      side_effect=lambda source, destination:
                      publish_with_late_collision(rename_exclusive, source, destination)), \
                patch("firmware_zip.os.rename",
                      side_effect=lambda source, destination:
                      publish_with_late_collision(rename, source, destination)):
            with self.assertRaises(OSError) as caught:
                publish_new_zip(self.staged, self.target)
        self.assertEqual(self.target.read_bytes(), b"ZIP published by another writer")
        self.assertEqual(self.staged.read_bytes(), b"complete new ZIP")
        if caught.exception.errno == errno.ENOTSUP:
            self.skipTest(str(caught.exception))
        self.assertIsInstance(caught.exception, FileExistsError)

    @unittest.skipUnless(sys.platform in ("darwin", "linux"), "requires a native POSIX fallback")
    def test_publication_fails_clearly_when_exclusive_rename_is_unavailable(self):
        with patch("firmware_zip.os.link", side_effect=OSError(errno.ENOTSUP, "no hard links")), \
                patch("ctypes.CDLL", return_value=object()):
            with self.assertRaisesRegex(OSError, "Atomic ZIP publication is unsupported") as caught:
                publish_new_zip(self.staged, self.target)
        self.assertEqual(caught.exception.errno, errno.ENOTSUP)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.staged.read_bytes(), b"complete new ZIP")
