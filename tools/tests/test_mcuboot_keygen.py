"""Acceptance tests for FLY key generation in disposable directories."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import os
from pathlib import Path
import shutil
import shlex
from stat import S_IMODE
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

SDK = Path(__file__).resolve().parents[2]
IMGTOOL = os.environ.get("FLY_MCUBOOT_IMGTOOL") or shutil.which("imgtool")
LAUNCH = ([os.environ["COMSPEC"], "/d", "/c", "call", SDK / "fly.bat"]
          if os.name == "nt" else [SDK / "fly.sh"])


class KeygenLauncher(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="fly keygen ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.output = self.root / "开发 密钥"
        self.env = dict(os.environ, FLY_PYTHON=sys.executable, FLY_AUTO_SETUP_PY="0",
                        FLY_MCUBOOT_IMGTOOL=IMGTOOL or str(self.root / "missing"))
        self.env.pop("FLY_MCUBOOT_SIGNING_KEY", None)

    def launch(self, *arguments, launcher=LAUNCH):
        result = subprocess.run([*launcher, *arguments], cwd=self.root, env=self.env,
                                capture_output=True, stdin=subprocess.DEVNULL, timeout=30)
        text = (result.stdout + result.stderr).decode("utf-8", errors="replace")
        self.assertFalse("-----BEGIN" in text or "TEST_SECRET" in text, "key material in CLI output")
        self.assertNotIn("Traceback", text)
        return result.returncode, text

    def generate(self, output):
        return self.launch("keygen", "--output", output)


class KeygenWithoutToolsTests(KeygenLauncher):
    def test_help_and_existing_commands_need_no_imgtool(self):
        self.env["FLY_MCUBOOT_IMGTOOL"] = str(self.root / "missing")
        for command in ((), ("new",), ("packs",), ("keygen",)):
            with self.subTest(command=command):
                code, text = self.launch(*command, "--help")
                self.assertEqual(code, 0, text)
                if not command or command == ("keygen",):
                    self.assertIn("keygen", text)
        code, text = self.launch("keygen")
        self.assertNotEqual(code, 0)
        self.assertIn("--output", text)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_missing_tool_has_remedy_and_no_output(self):
        self.env["FLY_MCUBOOT_IMGTOOL"] = str(self.root / "missing")
        code, text = self.generate(self.output)
        self.assertNotEqual(code, 0)
        self.assertIn("imgtool", text)
        self.assertIn("2.5.0", text)
        self.assertEqual(list(self.root.iterdir()), [])

    @unittest.skipUnless(os.name == "posix", "POSIX stand-in")
    def test_wrong_tool_version_does_not_generate_anything(self):
        tool = self.root / "wrong version"
        tool.write_text('#!/bin/sh\n[ "$1" = version ] || touch was-called\necho 2.4.0\n')
        tool.chmod(0o700)
        self.env["FLY_MCUBOOT_IMGTOOL"] = str(tool)
        code, text = self.generate(self.output)
        self.assertNotEqual(code, 0)
        self.assertIn("2.5.0", text)
        self.assertEqual(list(self.root.iterdir()), [tool])


@unittest.skipUnless(IMGTOOL, "requires official imgtool 2.5.0")
class KeygenTests(KeygenLauncher):
    def check_pair(self, folder):
        self.assertEqual({f.name for f in folder.iterdir()}, {"private.pem", "public.pem"})
        key, public = folder / "private.pem", folder / "public.pem"
        result = subprocess.run([IMGTOOL, "getpub", "-e", "pem", "-k", key],
                                check=True, capture_output=True, timeout=15)
        self.assertTrue(result.stdout.splitlines() == public.read_bytes().splitlines(), "public key mismatch")
        self.assertIn(b"MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE", result.stdout)
        if os.name == "posix":
            self.assertEqual(S_IMODE(folder.stat().st_mode), 0o700)
            for f in (key, public):
                self.assertEqual(S_IMODE(f.stat().st_mode), 0o600)
        else:
            self.check_windows_acl(folder)
        return sha256(public.read_bytes()).hexdigest()

    def check_windows_acl(self, folder):
        script = """
$ErrorActionPreference = 'Stop'
$me = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
foreach ($name in '', 'private.pem', 'public.pem') {
    if ($name -eq '') {
        $acl = [IO.Directory]::GetAccessControl($env:TEST_KEYS)
        if (!$acl.AreAccessRulesProtected) { throw 'Directory inherits access' }
    } else {
        $acl = [IO.File]::GetAccessControl([IO.Path]::Combine($env:TEST_KEYS, $name))
    }
    $ownerAllowed = $false
    $rules = $acl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier])
    foreach ($rule in $rules) {
        if ($rule.AccessControlType -ne 'Allow') { continue }
        $sid = $rule.IdentityReference.Value
        if ($sid -notin $me, 'S-1-5-18', 'S-1-5-32-544') { throw "Broad grant on $name" }
        if ($sid -eq $me) { $ownerAllowed = $true }
    }
    if (!$ownerAllowed) { throw "Owner cannot read $name" }
}
"""
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                       env=dict(self.env, TEST_KEYS=str(folder)), check=True, timeout=20)

    def test_unicode_output_guidance_fresh_pairs_and_no_overwrite(self):
        code, text = self.generate(self.output)
        self.assertEqual(code, 0, text)
        first = self.check_pair(self.output)
        key = self.output / "private.pem"
        for fragment in key.read_bytes().splitlines()[1:-1]:
            self.assertFalse(fragment in text.encode(), "private key in output")
        for expected in (str(key), str(self.output / "public.pem"), "FLY_MCUBOOT_SIGNING_KEY", "--public-key"):
            self.assertIn(expected, text)
        self.assertRegex(text.lower(), "back ?up")
        self.assertIn("commit", text.lower())
        self.assertIn("share", text.lower())
        self.assertRegex(text.lower(), "lost|lose")
        self.assertRegex(text.lower(), "leak|expos")
        self.assertIn("unencrypted", text.lower())
        self.assertIn("reuse", text.lower())
        env = dict(self.env, EXPECTED_KEY=str(key))
        if os.name == "posix":
            assignment, = [line for line in text.splitlines() if line.strip().startswith("export ")]
            self.assertEqual(shlex.split(assignment), ["export", f"FLY_MCUBOOT_SIGNING_KEY={key}"])
            subprocess.run(["sh", "-c", assignment + '\ntest "$FLY_MCUBOOT_SIGNING_KEY" = "$EXPECTED_KEY"'],
                           env=env, check=True)
        else:
            cmd, = [line.strip() for line in text.splitlines() if line.strip().startswith("set ")]
            self.assertEqual(cmd, f'set "FLY_MCUBOOT_SIGNING_KEY={key}"')
            result = subprocess.run(f'cmd.exe /d /u /c {cmd} & set FLY_MCUBOOT_SIGNING_KEY',
                                    env=env, capture_output=True, check=True)
            self.assertEqual(result.stdout.decode("utf-16-le").strip(), f"FLY_MCUBOOT_SIGNING_KEY={key}")
            ps, = [line.strip() for line in text.splitlines() if line.strip().startswith("$env:")]
            quoted_key = str(key).replace("'", "''")
            self.assertEqual(ps, f"$env:FLY_MCUBOOT_SIGNING_KEY = '{quoted_key}'")
            subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                            ps + "; if ($env:FLY_MCUBOOT_SIGNING_KEY -cne $env:EXPECTED_KEY) { exit 1 }"],
                           env=env, check=True)
        original = sha256(key.read_bytes()).digest()
        self.env["FLY_MCUBOOT_SIGNING_KEY"] = str(key)
        code, text = self.generate(self.output)
        self.assertNotEqual(code, 0)
        self.assertIn("exist", text.lower())
        other = self.root / "second"
        self.assertEqual(self.generate(other)[0], 0)
        self.assertNotEqual(self.check_pair(other), first)
        self.assertEqual(sha256(key.read_bytes()).digest(), original)
        self.assertEqual(self.check_pair(self.output), first)

    @unittest.skipUnless(os.name == "posix", "POSIX permissions and interruption")
    def test_partial_generation_is_private_and_cleaned_up(self):
        tool = self.root / "imgtool wrapper"
        tool.write_text("""#!/bin/sh
set -eu
if [ "$1" = getpub ] || { [ "$1" = keyinfo ] && [ "$FAILURE" = keyinfo ]; }; then
    if [ "$FAILURE" = foreign ]; then echo keep > "$OUTPUT/keep"; fi
    echo TEST_SECRET >&2
    if [ "$FAILURE" = interrupt ]; then kill -INT "$PPID"; fi
    exit 23
fi
if [ "$1" = keygen ]; then
    "$TEST_PYTHON" -c 'import os, pathlib, stat
keys = list(pathlib.Path(os.environ["SCRATCH"]).rglob("private.pem"))
assert len(keys) == 1
assert stat.S_IMODE(keys[0].parent.stat().st_mode) == 0o700
assert stat.S_IMODE(keys[0].stat().st_mode) == 0o600
pathlib.Path(os.environ["STAMP"]).touch()'
fi
exec "$REAL_TOOL" "$@"
""")
        tool.chmod(0o700)
        stamp = self.root / "protected"
        self.env.update(REAL_TOOL=IMGTOOL, FLY_MCUBOOT_IMGTOOL=str(tool), SCRATCH=str(self.root),
                        STAMP=str(stamp), OUTPUT=str(self.output), TEST_PYTHON=sys.executable)
        self.env["FLY_MCUBOOT_SIGNING_KEY"] = str(self.root / "unrelated.pem")
        for failure in ("keyinfo", "getpub", "interrupt", "foreign"):
            with self.subTest(failure=failure):
                self.env["FAILURE"] = failure
                code, text = self.generate(self.output)
                self.assertNotEqual(code, 0)
                self.assertNotIn("FLY_MCUBOOT_SIGNING_KEY", text)
                self.assertIn("cancel" if failure == "interrupt" else "imgtool", text.lower())
                self.assertTrue(stamp.exists(), "permissions not established before key generation")
                if failure == "foreign":
                    self.assertEqual(list(self.output.iterdir()), [self.output / "keep"])
                    self.assertEqual((self.output / "keep").read_text().strip(), "keep")
                else:
                    self.assertEqual(set(self.root.iterdir()), {tool, stamp})
                stamp.unlink()

    def check_new_location(self, output, launcher=LAUNCH):
        code, text = self.launch("keygen", "--output", output, launcher=launcher)
        self.assertEqual(code, 0, text)
        self.assertRegex(text.lower(), "back ?up")
        self.assertIn("commit", text.lower())
        self.check_pair(output)

    def test_unversioned_sdk_accepts_new_output_inside_itself(self):
        sdk = self.root / "standalone"
        for folder in ("tools/python", "packages/mcuboot"):
            shutil.copytree(SDK / folder, sdk / folder, ignore=shutil.ignore_patterns("__pycache__"))
        launcher = shutil.copy2(LAUNCH[-1], sdk)
        self.check_new_location(sdk / "keys", [*LAUNCH[:-1], launcher])

    @unittest.skipUnless(os.name == "posix" and os.geteuid() != 0, "requires an unprivileged POSIX user")
    def test_unwritable_parent_is_unchanged(self):
        locked = self.root / "locked"
        locked.mkdir()
        locked.chmod(0o500)
        self.addCleanup(locked.chmod, 0o700)
        self.assertNotEqual(self.generate(locked / "keys")[0], 0)
        self.assertEqual(list(locked.iterdir()), [])

    def test_simultaneous_requests_have_one_owner(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.generate, [self.output, self.output]))
        self.assertEqual(sum(code == 0 for code, _ in results), 1)
        self.check_pair(self.output)

    def test_existing_empty_directory_file_and_missing_parent(self):
        empty, file = self.root / "empty", self.root / "file"
        empty.mkdir()
        file.write_bytes(b"preserve")
        for path in (empty, file, self.root / "missing" / "child"):
            with self.subTest(path=path):
                self.assertNotEqual(self.generate(path)[0], 0)
        self.assertEqual(list(empty.iterdir()), [])
        self.assertEqual(file.read_bytes(), b"preserve")
        self.assertEqual(set(self.root.iterdir()), {empty, file})

    def test_nested_output_under_git_and_app_is_allowed(self):
        for name, marker in (("git", ".git"), ("worktree", ".git"), ("app", "fly.project.json")):
            with self.subTest(name=name):
                base = self.root / name
                nested = base / "nested"
                nested.mkdir(parents=True)
                if name == "git":
                    (base / marker).mkdir()
                else:
                    (base / marker).write_text("{}")
                self.check_new_location(nested / "keys")
                self.assertEqual(list(nested.iterdir()), [nested / "keys"])

    @unittest.skipUnless(os.name == "posix", "symlinks require privileges on Windows")
    def test_symlink_parent_is_allowed_but_symlink_destination_is_not(self):
        repo = self.root / "work"
        (repo / ".git").mkdir(parents=True)
        link = self.root / "linked"
        link.symlink_to(repo, target_is_directory=True)
        dangling = self.root / "dangling"
        dangling.symlink_to(self.root / "absent")
        for target in (link, dangling):
            self.assertNotEqual(self.generate(target)[0], 0)
        self.assertTrue(link.is_symlink() and dangling.is_symlink())
        self.assertEqual(list(repo.iterdir()), [repo / ".git"])
        self.assertFalse((self.root / "absent").exists())
        self.check_new_location(link / "child")
        self.assertTrue((repo / "child" / "private.pem").is_file())
        self.assertNotEqual(self.generate(repo / "child")[0], 0)


if __name__ == "__main__":
    unittest.main()
