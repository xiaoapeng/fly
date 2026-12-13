from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from email.message import Message
from hashlib import sha256
from io import BytesIO, StringIO
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier, Event
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

from fetch_source_archive import _HTTPSRedirects, _cmake_tar, prefetch_licensed_archive, resolve_source


class SourceArchiveTests(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory(prefix="fly source archive ")
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve()
        self.cache = self.root / "source cache"
        self.zip_path = self.root / "vendor ZIP.zip"

    def write_zip(self, *entries):
        with ZipFile(self.zip_path, "w") as archive:
            for name, content in entries:
                archive.writestr(name, content)
        return sha256(self.zip_path.read_bytes()).hexdigest()

    def write_7z(self, cwd, entry):
        cmake = shutil.which("cmake")
        if cmake is None:
            self.skipTest("CMake is required to create a 7z fixture")
        # Exercise magic detection with neither a matching suffix nor a content type.
        archive = self.root / "vendor package"
        subprocess.run(
            [cmake, "-E", "tar", "cf", str(archive), "--format=7zip", "--", entry],
            cwd=cwd, check=True, capture_output=True,
        )
        return archive, sha256(archive.read_bytes()).hexdigest()

    def test_local_directory_and_relative_path_print_only_the_directory(self):
        vendor = self.root / "厂商源 码"
        vendor.mkdir()
        script = Path(__file__).resolve().parents[1] / "python/fetch_source_archive.py"
        result = subprocess.run(
            [sys.executable, str(script), "--source", vendor.name, "--cache-dir", str(self.cache)],
            cwd=self.root, check=True, capture_output=True, encoding="utf-8",
        )
        self.assertEqual(result.stdout, vendor.as_posix() + "\n")
        self.assertEqual(result.stderr, "")
        self.assertFalse(self.cache.exists())
        with self.assertRaisesRegex(ValueError, "Clear the checksum"):
            resolve_source(str(vendor), "a" * 64, self.cache)

    def test_local_zip_publishes_nested_files_and_reuses_exact_bytes(self):
        source_name = "sdk-v1/Firmware/driver.c"
        first = self.write_zip((source_name, "first"))
        directory = resolve_source(str(self.zip_path), first.upper(), self.cache)
        self.assertEqual(directory, self.cache / first)
        self.assertEqual((directory / source_name).read_text(), "first")
        self.assertEqual(resolve_source(str(self.zip_path), "", self.cache), directory)

        second = self.write_zip((source_name, "second"))
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            resolve_source(str(self.zip_path), first, self.cache)
        self.assertFalse((self.cache / second).exists())
        updated = resolve_source(str(self.zip_path), "", self.cache)
        self.assertEqual(updated, self.cache / second)
        self.assertEqual((updated / source_name).read_text(), "second")
        self.assertEqual((directory / source_name).read_text(), "first")

    def test_pinned_https_download_is_shared_and_reused_offline(self):
        digest = self.write_zip(("vendor/driver.c", "driver"))
        url = "https://example.test/a%20firmware.zip"

        confirm = Barrier(2, timeout=10)
        with patch("fetch_source_archive._download", side_effect=lambda _, dest: dest.write_bytes(
                self.zip_path.read_bytes())) as download:
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(
                    lambda _: resolve_source(url, digest, self.cache, before_download=confirm.wait), range(2)
                ))
            self.assertEqual(results, [self.cache / digest] * 2)
            self.assertEqual((results[0] / "vendor/driver.c").read_text(), "driver")
            download.assert_called_once()

        with patch("fetch_source_archive._download", side_effect=AssertionError("no download expected")):
            self.assertEqual(resolve_source(url, digest, self.cache), results[0])
            with self.assertRaisesRegex(ValueError, "requires a SHA-256"):
                resolve_source(url, "", self.cache)
            with self.assertRaisesRegex(ValueError, "64 hexadecimal"):
                resolve_source(url, "short", self.cache)
            with self.assertRaisesRegex(ValueError, "must use HTTPS"):
                resolve_source(url.replace("https://", "http://"), digest, self.cache)

    def test_7z_magic_detected_and_cache_reused_across_local_and_https(self):
        vendor = self.root / "vendor source"
        vendor.mkdir()
        (vendor / "driver.c").write_text("driver")
        archive, digest = self.write_7z(self.root, vendor.name)
        with patch("fetch_source_archive._download", side_effect=lambda _, dest: dest.write_bytes(
                archive.read_bytes())) as download:
            directory = resolve_source("https://example.test/download", digest, self.cache)
            self.assertEqual(directory, self.cache / digest)
            self.assertEqual((directory / vendor.name / "driver.c").read_text(), "driver")
            self.assertEqual(resolve_source(str(archive), digest, self.cache), directory)
            self.assertEqual(resolve_source("https://example.test/download", digest, self.cache, cached_only=True),
                             directory)
            download.assert_called_once()

    def test_7z_rejects_traversal_before_extracting(self):
        (self.root / "sample.c").write_text("driver")
        stage = self.root / "fixture"
        stage.mkdir()
        archive, digest = self.write_7z(stage, "../sample.c")
        with patch("fetch_source_archive._cmake_tar", wraps=_cmake_tar) as cmake_tar:
            with self.assertRaisesRegex(ValueError, "Unsafe path in 7z"):
                resolve_source(str(archive), digest, self.cache)
            self.assertNotIn("xf", [call.args[1] for call in cmake_tar.call_args_list])
        self.assertFalse((self.cache / digest).exists())

    def test_7z_rejects_symbolic_links_before_extracting(self):
        (self.root / "sample.c").write_text("driver")
        link = self.root / "link.c"
        try:
            link.symlink_to("sample.c")
        except OSError as error:
            self.skipTest(f"Could not create a symbolic link: {error}")
        archive, digest = self.write_7z(self.root, link.name)
        with patch("fetch_source_archive._cmake_tar", wraps=_cmake_tar) as cmake_tar:
            with self.assertRaisesRegex(ValueError, "Only regular files and directories"):
                resolve_source(str(archive), digest, self.cache)
            self.assertNotIn("xf", [call.args[1] for call in cmake_tar.call_args_list])
        self.assertFalse((self.cache / digest).exists())

    def test_licensed_download_prompts_only_after_validating_metadata_and_only_on_a_cache_miss(self):
        digest = self.write_zip(("drivers/example.c", "driver"))
        url = "https://vendor.example/firmware.zip"
        terms = "https://vendor.example/license"
        label = "Vendor firmware 1.0.0"
        stderr = StringIO()
        with patch.dict(os.environ, CI=""), redirect_stderr(stderr), patch("fetch_source_archive.sys.stdin") as tty, \
                patch("fetch_source_archive._download") as download:
            tty.isatty.return_value = True
            with self.assertRaisesRegex(ValueError, "64 hexadecimal"):
                prefetch_licensed_archive(label, url, "short", terms, cache_dir=self.cache)
            with self.assertRaisesRegex(ValueError, "must use HTTPS"):
                prefetch_licensed_archive(label, url, digest, "http://vendor.example/license", cache_dir=self.cache)
            tty.readline.assert_not_called()
            self.assertEqual(stderr.getvalue(), "")
            tty.readline.return_value = "decline\n"
            with self.assertRaisesRegex(ValueError, "was not accepted"):
                prefetch_licensed_archive(label, url, digest, terms, cache_dir=self.cache)
            download.assert_not_called()
            self.assertIn(terms, stderr.getvalue())
            self.assertIn(label, stderr.getvalue())
            self.assertFalse((self.cache / digest).exists())

            tty.readline.return_value = "accept\n"
            download.side_effect = lambda _, dest: dest.write_bytes(self.zip_path.read_bytes())
            self.assertEqual(prefetch_licensed_archive(label, url, digest, terms, cache_dir=self.cache),
                             self.cache / digest)
            download.assert_called_once()
            tty.readline.reset_mock()
            tty.isatty.return_value = False
            self.assertEqual(prefetch_licensed_archive(label, url, digest, terms, cache_dir=self.cache),
                             self.cache / digest)
            tty.readline.assert_not_called()
            download.assert_called_once()

    def test_cached_only_and_ci_reuse_a_locally_seeded_archive_without_downloading(self):
        digest = self.write_zip(("drivers/example.c", "driver"))
        url = "https://vendor.example/firmware.zip"
        with patch.dict(os.environ, CI="true"), patch("fetch_source_archive.sys.stdin") as tty, \
                patch("fetch_source_archive._download") as download:
            tty.isatty.return_value = True
            with self.assertRaisesRegex(ValueError, "not cached"):
                resolve_source(url, digest, self.cache, cached_only=True)
            with self.assertRaisesRegex(ValueError, "matching local archive"):
                prefetch_licensed_archive("Vendor firmware", url, digest, "https://vendor.example/license",
                                         cache_dir=self.cache)
            local = resolve_source(str(self.zip_path), digest, self.cache)
            self.assertEqual(resolve_source(url, digest, self.cache, cached_only=True), local)
            self.assertEqual(prefetch_licensed_archive("Vendor firmware", url, digest, "https://vendor.example/license",
                                                       cache_dir=self.cache), local)
            tty.readline.assert_not_called()
            download.assert_not_called()

    def test_guidance_announces_current_download_then_ready_or_cached(self):
        digest = self.write_zip(("drivers/example.c", "driver"))
        url = "https://vendor.example/firmware.zip"
        terms = "https://vendor.example/license"
        label = "Vendor firmware"

        with patch.dict(os.environ, CI=""), patch("fetch_source_archive.sys.stdin") as tty, \
                redirect_stderr(StringIO()) as stderr, patch("fetch_source_archive._download") as download:
            tty.isatty.return_value = True
            tty.readline.return_value = "accept\n"

            def download_zip(_, destination):
                self.assertIn(f"Dependency · {label} · downloading\n", stderr.getvalue())
                self.assertNotIn(" · ready", stderr.getvalue())
                destination.write_bytes(self.zip_path.read_bytes())

            download.side_effect = download_zip
            self.assertEqual(prefetch_licensed_archive(label, url, digest, terms, cache_dir=self.cache, guided=True),
                             self.cache / digest)
            self.assertTrue(stderr.getvalue().endswith(f"Dependency · {label} · ready\n"))
            download.assert_called_once()
        with patch("fetch_source_archive._download") as download, redirect_stderr(StringIO()) as stderr:
            self.assertEqual(prefetch_licensed_archive(label, url, digest, terms, cache_dir=self.cache, guided=True),
                             self.cache / digest)
            self.assertEqual(stderr.getvalue(), f"Dependency · {label} · cached\n")
            prefetch_licensed_archive(label, url, digest, terms, cache_dir=self.cache)
            self.assertEqual(stderr.getvalue(), f"Dependency · {label} · cached\n")
            download.assert_not_called()

    def test_guidance_does_not_report_success_for_failed_or_declined_archive(self):
        url = "https://vendor.example/firmware.zip"
        terms = "https://vendor.example/license"
        with patch.dict(os.environ, CI=""), patch("fetch_source_archive.sys.stdin") as tty, \
                redirect_stderr(StringIO()) as stderr, patch("fetch_source_archive._download") as download:
            tty.isatty.return_value = True
            tty.readline.return_value = "decline\n"
            with self.assertRaisesRegex(ValueError, "was not accepted"):
                prefetch_licensed_archive("Vendor firmware", url, "1" * 64, terms, cache_dir=self.cache, guided=True)
            self.assertNotIn("Dependency · ", stderr.getvalue())
            download.assert_not_called()

            tty.readline.return_value = "accept\n"
            download.side_effect = lambda _, destination: destination.write_bytes(b"invalid download")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                prefetch_licensed_archive("Vendor firmware", url, "1" * 64, terms, cache_dir=self.cache, guided=True)
            self.assertIn(" · downloading", stderr.getvalue())
            self.assertNotIn(" · ready", stderr.getvalue())
            self.assertNotIn(" · cached", stderr.getvalue())

    def test_pending_confirmation_does_not_block_cache_probe_or_zip_import(self):
        digest = self.write_zip(("drivers/example.c", "driver"))
        url = "https://vendor.example/firmware.zip"
        confirming, confirmed = Event(), Event()

        def confirm():
            confirming.set()
            if not confirmed.wait(timeout=20):
                raise AssertionError("Timed out waiting to complete the confirmation")

        with patch("fetch_source_archive._download") as download, ThreadPoolExecutor(max_workers=2) as pool:
            def unexpected_download():
                self.fail("Downloading must not be announced when another process fills the cache")

            licensed = pool.submit(resolve_source, url, digest, self.cache, before_download=confirm,
                                   on_download=unexpected_download)
            try:
                self.assertTrue(confirming.wait(timeout=5), "Confirmation did not start")
                probe = pool.submit(resolve_source, url, digest, self.cache, cached_only=True)
                with self.assertRaisesRegex(ValueError, "not cached"):
                    probe.result(timeout=5)
                imported = pool.submit(resolve_source, str(self.zip_path), digest, self.cache)
                self.assertEqual(imported.result(timeout=5), self.cache / digest)
                self.assertEqual(resolve_source(url, digest, self.cache, cached_only=True), self.cache / digest)
            finally:
                confirmed.set()
            self.assertEqual(licensed.result(timeout=5), self.cache / digest)
            download.assert_not_called()

    def test_https_error_keeps_failed_downloads_out_of_cache(self):
        digest = "a" * 64
        headers = Message()
        headers["Content-Type"] = "text/html; charset=utf-8"
        response = BytesIO(b"<html>Confirm the license</html>")
        response.headers = headers
        with patch("fetch_source_archive.build_opener") as opener:
            opener.return_value.open.return_value = response
            with self.assertRaisesRegex(ValueError, "Download the archive in a browser"):
                resolve_source("https://example.test/download", digest, self.cache)
        self.assertFalse((self.cache / digest).exists())

        with patch("fetch_source_archive._download", side_effect=lambda _, dest: dest.write_bytes(b"bad archive")):
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                resolve_source("https://example.test/download", digest, self.cache)
        self.assertFalse((self.cache / digest).exists())

    def test_redirect_cannot_downgrade_to_http(self):
        redirects = _HTTPSRedirects()
        with self.assertRaisesRegex(ValueError, "must use HTTPS"):
            redirects.redirect_request(None, None, 302, "", {}, "http://example.test/download.zip")

    def test_failed_extraction_leaves_no_published_files(self):
        link = ZipInfo("bad-link")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        invalid_entries = ("../escaped", "vendor/../../escaped", "/absolute", "C:/absolute",
                           "vendor\\..\\escaped", "vendor/CON.txt", "vendor/.. /escaped", link)
        for entry in invalid_entries:
            with self.subTest(entry=entry):
                digest = self.write_zip(("valid/file", "valid"), (entry, "unsafe"))
                with self.assertRaisesRegex(ValueError, "Unsafe path|Unsupported file type"):
                    resolve_source(str(self.zip_path), "", self.cache)
                self.assertFalse((self.cache / digest).exists())
                self.assertFalse(any(self.cache.glob(".source-*")))


if __name__ == "__main__":
    unittest.main()
