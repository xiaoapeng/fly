import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

from fetch_git_project import MirrorSourceManager
from git_source_cache import GitSourceCache


class GitSourceCacheTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix="fly shared git ")
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.remote = self.root / "vendor repo"
        self.git("init", "-q", "-b", "main", self.remote)
        self.git("-C", self.remote, "config", "uploadpack.allowFilter", "true")
        self.git("-C", self.remote, "config", "uploadpack.allowAnySHA1InWant", "true")
        self.vendor = self.remote / "chip"
        self.vendor.mkdir()
        other = self.remote / "other"
        other.mkdir()
        (other / "unused.c").write_text("unused\n", encoding="utf-8")
        self.first = self.commit("old\n")
        self.git("-C", self.remote, "-c", "user.name=FLY", "-c", "user.email=fly@example.invalid",
                 "-c", "tag.gpgSign=false", "tag", "-a", "v1", "-m", "Version 1")
        self.cache = GitSourceCache(self.root / "sdk cache")

    def git(self, *args):
        return subprocess.check_output(["git", *map(str, args)], text=True).strip()

    def commit(self, text):
        (self.vendor / "part.c").write_text(text, encoding="utf-8")
        self.git("-C", self.remote, "add", ".")
        self.git("-C", self.remote, "-c", "user.name=FLY", "-c", "user.email=fly@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-qm", text.strip())
        return self.git("-C", self.remote, "rev-parse", "HEAD")

    def fetch(self, app, ref=None, **options):
        return self.cache.fetch("vendor", self.remote.as_uri(), ref or self.first,
                                result_file=self.root / app / "source.json", **options)

    def patch(self, path, replacement, *, original="old"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("diff --git a/chip/part.c b/chip/part.c\n"
                        "--- a/chip/part.c\n+++ b/chip/part.c\n"
                        f"@@ -1 +1 @@\n-{original}\n+{replacement}\n", encoding="utf-8")

    def test_parallel_apps_share_clean_commit_and_keep_patch_variants_isolated(self):
        downloads = []

        def mirror(url):
            downloads.append(url)
            return url

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = list(pool.map(lambda app: self.fetch(app, mirror=mirror), ("app one", "app two")))
        self.assertEqual(first, second)
        self.assertEqual(len(downloads), 1)
        original = Path(first["source_dir"])
        self.assertEqual(original.name, f"vendor-{self.first}")

        patch_root = self.root / "patches"
        patch = patch_root / self.first / "01-platform.patch"
        self.patch(patch, "custom one")
        self.remote.rename(self.root / "disconnected")
        custom = self.fetch("app one", patch_dirs=[patch_root])
        other = Path(custom["source_dir"])
        self.assertEqual((other / "chip/part.c").read_text(), "custom one\n")
        self.assertEqual(self.git("-C", other, "rev-parse", "HEAD"), self.first)
        timestamp = (self.root / "app one/source.json").stat().st_mtime_ns
        self.assertEqual(self.fetch("app one", patch_dirs=[patch_root]), custom)
        self.assertEqual((self.root / "app one/source.json").stat().st_mtime_ns, timestamp)

        self.patch(patch, "custom two")
        latest = Path(self.fetch("app one", patch_dirs=[patch_root])["source_dir"])
        self.assertNotEqual(latest, other)
        self.assertEqual((latest / "chip/part.c").read_text(), "custom two\n")
        self.assertEqual((original / "chip/part.c").read_text(), "old\n")
        self.assertEqual((other / "chip/part.c").read_text(), "custom one\n")
        result_file = self.root / "app one/source.json"
        before = result_file.read_bytes()
        directories = sorted(self.cache.root.glob("vendor-*"))
        patch.write_text("invalid patch\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "does not apply to"):
            self.fetch("app one", patch_dirs=[patch_root])
        self.assertEqual(result_file.read_bytes(), before)
        self.assertEqual(sorted(self.cache.root.glob("vendor-*")), directories)

    def test_retry_after_a_later_patch_fails_keeps_the_previous_source(self):
        original = Path(self.fetch("app")["source_dir"])
        result_file = self.root / "app/source.json"
        before = result_file.read_bytes()
        patch_root = self.root / "board patches"
        first = patch_root / self.first / "10-platform.patch"
        second = patch_root / self.first / "20-platform.patch"
        self.patch(second, "complete", original="unexpected")
        self.patch(first, "intermediate")
        self.remote.rename(self.root / "disconnected")

        with self.assertRaisesRegex(ValueError, "20-platform.patch does not apply to"):
            self.fetch("app", patch_dirs=[patch_root])
        self.assertEqual(result_file.read_bytes(), before)
        self.assertEqual(list(self.cache.root.glob("vendor-*")), [original])
        self.assertEqual(list(self.cache.root.glob(".checkout-*")), [])

        self.patch(second, "complete", original="intermediate")
        result = self.fetch("app", patch_dirs=[patch_root])
        self.assertEqual((Path(result["source_dir"]) / "chip/part.c").read_text(), "complete\n")
        self.assertEqual((original / "chip/part.c").read_text(), "old\n")
        self.assertEqual(json.loads(result_file.read_text(encoding="utf-8")), result)

    @unittest.skipUnless(shutil.which("cmake") and shutil.which("ninja"), "CMake and Ninja are required")
    def test_cmake_reconfigures_when_sdk_and_application_patches_change(self):
        fly = Path(__file__).resolve().parents[2]
        sdk = self.root / "sdk fixture"
        app = self.root / "application"
        build = self.root / "build"
        app.mkdir()
        shutil.copytree(fly / "tools/python", sdk / "tools/python",
                        ignore=shutil.ignore_patterns("__pycache__"))
        sdk_patches = sdk / "board patches"
        (app / "CMakeLists.txt").write_text(f'''cmake_minimum_required(VERSION 3.21)
project(GitPatchProbe NONE)
set(FLY_TOP_DIR "{sdk.as_posix()}")
set(FLY_WORKSPACE_DIR "${{CMAKE_CURRENT_SOURCE_DIR}}")
set(FLY_MIRROR_SOURCE_JSON_FILE "${{FLY_TOP_DIR}}/mirrors.json")
set(Python3_EXECUTABLE "{Path(sys.executable).as_posix()}")
include("{(fly / "cmake/fetch_git_project.cmake").as_posix()}")
fly_fetch_git_project(vendor
    GIT_REPOSITORY "{self.remote.as_uri()}"
    GIT_TAG "{self.first}"
    PATCH_DIR "{sdk_patches.as_posix()}"
    SOURCE_DIR_VAR vendor_source)
add_custom_target(observe ALL
    COMMAND "${{CMAKE_COMMAND}}" -E copy_if_different
        "${{vendor_source}}/chip/part.c" "${{CMAKE_CURRENT_BINARY_DIR}}/observed.c"
    VERBATIM)
''', encoding="utf-8")

        def cmake(*args):
            result = subprocess.run(["cmake", *map(str, args)], text=True, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout)

        def observed(expected):
            cmake("--build", build)
            self.assertEqual((build / "observed.c").read_text(), expected + "\n")
            result_file = build / "package_build/vendor/git-source.json"
            return json.loads(result_file.read_text(encoding="utf-8"))

        cmake("-S", app, "-B", build, "-G", "Ninja")
        clean = observed("old")
        self.remote.rename(self.root / "disconnected")

        sdk_root_patch = sdk_patches / "20-base.patch"
        sdk_commit_patch = sdk_patches / self.first / "10-platform.patch"
        self.patch(sdk_commit_patch, "board", original="base")
        self.patch(sdk_root_patch, "base")
        board = observed("board")
        self.assertNotEqual(board["source_dir"], clean["source_dir"])

        app_patch = app / "patches/vendor" / self.first / "10-local.patch"
        self.patch(app_patch, "application", original="board")
        application = observed("application")
        self.patch(app_patch, "application revised", original="board")
        revised = observed("application revised")
        self.assertNotEqual(revised["source_dir"], application["source_dir"])
        self.assertEqual((Path(application["source_dir"]) / "chip/part.c").read_text(), "application\n")

        app_patch.unlink()
        self.assertEqual(observed("board"), board)
        sdk_commit_patch.unlink()
        sdk_root_patch.unlink()
        self.assertEqual(observed("old"), clean)

    def test_branch_refresh_is_application_local_and_annotated_tag_pins_commit(self):
        initial = self.fetch("app one", "main")
        self.assertEqual(self.fetch("app two", "main"), initial)
        second = self.commit("next\n")
        refreshed = self.fetch("app two", "main", refresh=True)
        self.assertEqual(refreshed["commit"], second)
        self.assertEqual(self.fetch("app one", "main"), initial)
        self.assertEqual(self.fetch("new app", "main"), refreshed)
        self.assertEqual(self.fetch("tagged app", "v1")["commit"], self.first)
        patch_root = self.root / "patches"
        self.patch(patch_root / self.first / "01-old.patch", "old patch")
        self.assertEqual(self.fetch("app two", second, patch_dirs=[patch_root])["patch_id"], None)

    def test_sparse_blobs_are_shared_with_a_new_patch_variant_offline(self):
        first = self.fetch("app one", sparse_paths=["chip"])
        source = Path(first["source_dir"])
        self.assertTrue((source / "chip/part.c").is_file())
        self.assertFalse((source / "other/unused.c").exists())
        later = self.commit("new\n")
        distinct = self.fetch("different version", later, sparse_paths=["chip"])
        self.assertEqual((Path(distinct["source_dir"]) / "chip/part.c").read_text(), "new\n")
        self.remote.rename(self.root / "disconnected")
        patch_root = self.root / "patches"
        self.patch(patch_root / self.first / "01-platform.patch", "offline custom")

        def reject_mirror(url):
            self.fail(f"A sparse checkout of cached blobs unexpectedly selected a mirror for {url}")

        second = self.fetch("app two", sparse_paths=["chip"], patch_dirs=[patch_root], mirror=reject_mirror)
        self.assertEqual((Path(second["source_dir"]) / "chip/part.c").read_text(), "offline custom\n")
        moved = self.root / "moved cache"
        self.cache.root.rename(moved)
        self.cache = GitSourceCache(moved)
        copied = Path(self.fetch("app two", sparse_paths=["chip"], patch_dirs=[patch_root])["source_dir"])
        self.assertEqual(self.git("-C", copied, "rev-parse", "HEAD^{commit}"), self.first)

    def test_sparse_checkout_fetches_blobs_through_the_mirror(self):
        absent = (self.root / "unreachable origin").as_uri()
        result = self.cache.fetch("vendor", absent, self.first, sparse_paths=["chip"],
                                  mirror=lambda _: self.remote.as_uri(), result_file=self.root / "mirror.json")
        source = Path(result["source_dir"])
        self.assertEqual((source / "chip/part.c").read_text(), "old\n")
        self.assertEqual(self.git("-C", source, "config", "--get", "remote.origin.url"), absent)

    def test_cold_fetch_selects_only_the_enabled_matching_mirror(self):
        repository = "https://vendor.example.invalid/source.git"
        selected = "https://fast.example.invalid/"
        test_url = "https://vendor.example.invalid/test"
        config = self.root / "mirrors.json"
        config.write_text(json.dumps([
            {"domain": "vendor.example.invalid", "enable": True, "test-url": test_url,
             "mirror-source-list": ["https://slow.example.invalid/", selected]},
            {"domain": "other.example.invalid", "enable": True, "test-url": "https://other.example.invalid/test",
             "mirror-source-list": ["https://unrelated.example.invalid/"]},
            {"domain": "disabled.example.invalid", "enable": False, "test-url": test_url,
             "mirror-source-list": [selected]},
        ]), encoding="utf-8")
        manager = MirrorSourceManager(config)
        waiting = MirrorSourceManager(config)
        git_config = {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": f"url.{self.remote.as_uri()}.insteadOf",
            "GIT_CONFIG_VALUE_0": f"{selected}{repository}",
            "GIT_ALLOW_PROTOCOL": "file",
        }

        def probe(url, target):
            self.assertEqual(target, test_url)
            return url, 0.01 if url == selected else 0.5

        with patch.dict(os.environ, git_config), patch.object(manager, "_test_mirror_source", side_effect=probe) as probe_mock:
            disabled = "https://disabled.example.invalid/source.git"
            self.assertEqual(manager.wrap_url_with_mirror(disabled), disabled)
            result = self.cache.fetch("vendor", repository, self.first, sparse_paths=["chip"],
                                      result_file=self.root / "app one/source.json", mirror=manager.wrap_url_with_mirror)
            self.assertEqual((Path(result["source_dir"]) / "chip/part.c").read_text(), "old\n")
            self.assertEqual(probe_mock.call_count, 2)
        saved, unrelated, disabled_data = json.loads(config.read_text(encoding="utf-8"))
        self.assertEqual(saved["mirror-best"], selected)
        self.assertNotIn("mirror-best", unrelated)
        self.assertNotIn("mirror-best", disabled_data)
        with patch.object(waiting, "_test_mirror_source") as probe_mock:
            self.assertEqual(waiting.wrap_url_with_mirror(repository), f"{selected}{repository}")
            probe_mock.assert_not_called()

        self.remote.rename(self.root / "disconnected")
        offline = MirrorSourceManager(config)
        with patch.object(offline, "wrap_url_with_mirror", side_effect=AssertionError("cached source selected a mirror")):
            self.assertEqual(self.cache.fetch("vendor", repository, self.first, sparse_paths=["chip"],
                                             result_file=self.root / "app two/source.json",
                                             mirror=offline.wrap_url_with_mirror), result)

    def test_cached_mirror_failure_falls_back_to_origin(self):
        repository = "https://vendor.example.invalid/source.git"
        config = self.root / "mirrors.json"
        config.write_text(json.dumps([{
            "domain": "vendor.example.invalid", "enable": True, "test-url": repository,
            "mirror-source-list": ["https://unreachable.example.invalid/"],
            "mirror-best": "https://unreachable.example.invalid/",
        }]), encoding="utf-8")
        manager = MirrorSourceManager(config)
        git_config = {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": f"url.{self.remote.as_uri()}.insteadOf",
            "GIT_CONFIG_VALUE_0": repository,
            "GIT_ALLOW_PROTOCOL": "file",
        }
        with patch.dict(os.environ, git_config), patch.object(manager, "_test_mirror_source") as probe:
            result = self.cache.fetch("vendor", repository, self.first, sparse_paths=["chip"],
                                      result_file=self.root / "app/source.json", mirror=manager.wrap_url_with_mirror)
            self.assertEqual((Path(result["source_dir"]) / "chip/part.c").read_text(), "old\n")
            probe.assert_not_called()

    def test_two_repository_urls_can_publish_the_same_snapshot(self):
        def fetch(repository):
            return self.cache.fetch("vendor", repository, self.first,
                                    result_file=self.root / f"{repository.startswith('file:')}.json")

        with ThreadPoolExecutor(max_workers=2) as pool:
            a, b = list(pool.map(fetch, (self.remote.as_uri(), str(self.remote))))
        self.assertEqual(a["source_dir"], b["source_dir"])

    def test_deep_request_upgrades_a_cached_shallow_repository(self):
        new = self.commit("following\n")
        shallow = Path(self.fetch("app one", new)["source_dir"])
        self.assertEqual(self.git("-C", shallow, "rev-list", "--count", "HEAD"), "1")
        full = Path(self.fetch("app two", new, deep=True)["source_dir"])
        self.assertNotEqual(full, shallow)
        self.assertEqual(self.git("-C", full, "rev-list", "--count", "HEAD"), "2")
        self.assertEqual(self.git("-C", full, "rev-parse", "v1^{commit}"), self.first)
        self.assertEqual(self.git("-C", shallow, "rev-list", "--count", "HEAD"), "1")


if __name__ == "__main__":
    unittest.main()
