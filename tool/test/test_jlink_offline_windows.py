"""Exercise the unpacked Windows launchers against local native stand-ins."""

import hashlib
import os
from pathlib import Path
import queue
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import unittest


if __package__:
    from .test_jlink_export import provider
else:
    from test_jlink_export import provider


OFFLINE = Path(__file__).resolve().parents[2] / "templates/tools/jlink/offline"
POWERSHELL = os.environ.get("FLY_TEST_POWERSHELL")
GCC = shutil.which("gcc")
FIXTURE = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <windows.h>
static void wait_for_test(void) { Sleep(1800); }
#else
#include <unistd.h>
static void wait_for_test(void) { sleep(2); }
#endif

int main(int argc, char **argv)
{
    const char *last = strrchr(argv[0], '/');
    const char *win_last = strrchr(argv[0], '\\');
    const char *name = argv[0];
    if (last != NULL) {
        name = last + 1;
    }
    if (win_last != NULL) {
        name = win_last + 1;
    }

    FILE *args = fopen("fixture-args.txt", "w");
    if (args == NULL) {
        return 91;
    }
    for (int i = 1; i < argc; ++i) {
        fprintf(args, "%s\n", argv[i]);
    }
    fclose(args);

    if (strstr(name, "rtt-shell.exe") != NULL) {
        FILE *log = fopen("log.txt", "a");
        if (log == NULL) {
            return 92;
        }
        fputs("RTT first fragment", stdout);
        fputs("RTT first fragment", log);
        fflush(stdout);
        fflush(log);
        if (getenv("FLY_TEST_SLOW_RTT") != NULL) {
            wait_for_test();
        }
        fputs(" and end\n", stdout);
        fputs(" and end\n", log);
        fclose(log);
    } else {
        puts("Commander fixture output");
        puts("S/N: 1234");
        const char *mode = getenv("FLY_TEST_STOP");
        FILE *script = fopen(argv[argc - 1], "r");
        if (!script) return 93;
        char line[4096];
        while (fgets(line, sizeof line, script)) {
            printf("J-Link>%s", line);
            if (mode && strcmp(mode, "early") == 0) break;
            if (mode && strcmp(mode, "partial") == 0 && !strncmp(line, "loadfile ", 9)) break;
            if (!strncmp(line, "VerifyBin ", 10) || !strncmp(line, "erase", 5)) return 99;
            if (mode && !strcmp(mode, "replace") && !strncmp(line, "loadfile ", 9)) {
                char *first = strchr(line, '"'), *last = strrchr(line, '"');
                if (!first || first == last) return 91;
                *last = '\0';
                FILE *image = fopen(first + 1, "rb");
                char bytes[4];
                if (!image || fread(bytes, 1, 4, image) != 4 || memcmp(bytes, "test", 4)) return 92;
                fclose(image);
            }
            if (!strncmp(line, "SaveBin ", 8)) {
                if (mode && !strcmp(mode, "replace")) {
                    FILE *changed = fopen("APP.signed.bin", "wb");
                    if (!changed) return 93;
                    fputs("swap", changed);
                    fclose(changed);
                }
                char *first = strchr(line, '"'), *last = strrchr(line, '"');
                if (!first || first == last) return 96;
                unsigned int addr, length;
                if (sscanf(last + 1, ", %x, %x", &addr, &length) != 2 || length > 8192) return 97;
                *last = '\0';
                unsigned char data[8192];
                memset(data, 0xff, sizeof data);
                if (addr != 0x8000 || length != 4) return 89;
                if (mode && !strcmp(mode, "short")) length--;
                if (mode && !strcmp(mode, "dual")) puts("S/N: 4321");
                FILE *state = fopen(first + 1, "wb");
                if (!state) return 98;
                fwrite(data, 1, length, state);
                fclose(state);
            }
            if (!strncmp(line, "Log ", 4) || !strncmp(line, "log ", 4)) {
                char *first = strchr(line, '"'), *last = strrchr(line, '"');
                if (!first || first == last) return 94;
                *last = '\0';
                FILE *receipt = fopen(first + 1, "w");
                if (!receipt) return 95;
                if (!mode || strcmp(mode, "empty") != 0) fputs("opened\n", receipt);
                fclose(receipt);
            }
        }
        fclose(script);
        puts("Script processing completed.");
    }

    const char *status = getenv("FLY_TEST_TOOL_STATUS");
    if (status != NULL) {
        fputs("original native error\n", stderr);
        return atoi(status);
    }
    return 0;
}
"""


def write_package(root, images, requirement=None):
    parts = []
    for name, address, data in images:
        (root / name).write_bytes(data)
        parts.append(dict(address=address, bin=dict(path=name, size=len(data), sha256=hashlib.sha256(data).hexdigest())))
    commands = provider._offline_commands(parts, requirement)
    settings = ("MCXN947_M33_0", "SWD", "5000", "-1,-1")
    (root / "download.jlink").write_bytes(commands.encode("ascii"))
    (root / "jlink-settings.tsv").write_bytes(provider._settings_table(settings, commands).encode("ascii"))


def check_offline_burn(test, root, burn):
    write_package(root, [("APP.bin", "0x0", b"test"), ("DATA.bin", "0x130000", b"Z" * 0x2000)])
    for _ in range(2):
        result = burn("ok")
        test.assertEqual(result.returncode, 0, result.stderr)
        test.assertNotRegex(result.stdout, r"J-Link>(SaveBin|VerifyBin|erase)")
        loads = [line.split('"')[-2:] for line in result.stdout.splitlines() if line.startswith("J-Link>loadfile ")]
        test.assertEqual([(Path(path).name, address.strip()) for path, address in loads],
                         [("APP.bin", "0x0"), ("DATA.bin", "0x130000")])

    images = [("APP.signed.bin", "0x10000", b"test")]
    write_package(root, images, provider.BOOT_UNAVAILABLE)
    result = burn("ok")
    test.assertNotEqual(result.returncode, 0)
    test.assertIn("Cannot verify APP-only BOOT binding", result.stderr)
    test.assertNotIn("Commander fixture output", result.stdout)
    for mode in ("wrong", "short", "dual", "replace"):
        with test.subTest(mode=mode):
            expected = bytes(4) if mode == "wrong" else b"\xff" * 4
            write_package(root, images, (0x8000, 4, hashlib.sha256(expected).hexdigest()))
            result = burn(mode)
            test.assertEqual(result.stdout.count("J-Link>SaveBin"), 1, result.stderr)
            test.assertNotIn("VerifyBin", result.stdout)
            if mode == "replace":
                test.assertEqual(result.returncode, 0, result.stderr)
                test.assertEqual((root / "APP.signed.bin").read_bytes(), b"swap")
                copy = Path(result.stdout.split('J-Link>loadfile "')[1].split('"')[0])
                test.assertFalse(copy.exists())
                args = (root / "fixture-args.txt").read_text().splitlines()
                test.assertEqual(args[args.index("-SelectEmuBySN") + 1], "1234")
            else:
                test.assertNotEqual(result.returncode, 0)
                test.assertIn("one J-Link probe" if mode == "dual" else "matching BOOT", result.stderr)
                test.assertNotRegex(result.stdout, r"J-Link>(r\s|h\s|erase|loadfile)")
    for data in (b"swap", b"short"):
        (root / "APP.signed.bin").write_bytes(data)
        result = burn("ok")
        test.assertNotEqual(result.returncode, 0)
        test.assertIn("APP.signed.bin", result.stderr)
        test.assertNotIn("J-Link>", result.stdout)


@unittest.skipUnless(os.name == "nt" or POWERSHELL, "Windows PowerShell or optional local PowerShell is required")
@unittest.skipUnless(GCC, "gcc is required for the native stand-in")
class OfflineWindowsLauncherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture_dir = tempfile.TemporaryDirectory(prefix="fly J-Link mock tool ")
        cls.addClassCleanup(fixture_dir.cleanup)
        source = Path(fixture_dir.name) / "fixture.c"
        source.write_text(FIXTURE, encoding="ascii")
        cls.fixture = source.with_suffix(".exe")
        subprocess.run([GCC, "-std=c11", "-Wall", "-Wextra", str(source), "-o", str(cls.fixture)], check=True)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="fly J-Link launcher ")
        self.addCleanup(temporary.cleanup)
        self.outside = Path(temporary.name).resolve()
        self.root = self.outside / "固件 with spaces"
        self.root.mkdir()
        for name in ("burn.bat", "log.bat"):
            launcher = (OFFLINE / name).read_text(encoding="ascii").replace("\n", "\r\n")
            (self.root / name).write_bytes(launcher.encode("ascii"))
        shutil.copyfile(OFFLINE / "jlink-offline.ps1", self.root / "jlink-offline.ps1")
        for platform, library in (("win-x64", "JLink_x64.dll"), ("win-x86", "JLinkARM.dll")):
            tools = self.root / "tool" / "jlink" / platform
            tools.mkdir(parents=True)
            for name in ("JLink.exe", "rtt-shell.exe"):
                shutil.copy2(self.fixture, tools / name)
            (tools / library).touch()
        write_package(self.root, [("BOOT.bin", "0x0", b"boot"), ("APP.bin", "0x4000", b"test")])
        self.addresses = self.root / "rtt-addresses.tsv"
        self.addresses.write_text("APP\tv1.2.3\t0x20001000\n", encoding="ascii")
        self.log = self.root / "log.txt"
        self.argv = self.root / "fixture-args.txt"

    def command(self, mode, *options):
        if os.name == "nt":
            return [os.environ["COMSPEC"], "/d", "/c", "call", str(self.root / (mode + ".bat")), *options]
        return [POWERSHELL, "-NoLogo", "-NoProfile", "-File", str(self.root / "jlink-offline.ps1"), mode, *options]

    def invoke(self, mode, *options, exit_code=None, stop=None):
        env = dict(os.environ)
        if stop:
            env["FLY_TEST_STOP"] = stop
        if exit_code is not None:
            env["FLY_TEST_TOOL_STATUS"] = str(exit_code)
        return subprocess.run(self.command(mode, *options), cwd=self.outside, env=env,
                              text=True, errors="replace", capture_output=True, timeout=30)

    def arguments(self):
        return self.argv.read_text(encoding="ascii").splitlines()

    def test_burning_package_with_relative_inputs_and_original_exit_status(self):
        success = self.invoke("burn", "--nowait")
        self.assertEqual(success.returncode, 0, (success.stdout, success.stderr))
        self.assertIn("Commander fixture output", success.stdout)
        self.assertIn("programmed and verified", success.stdout)
        self.assertNotIn("10 seconds", success.stdout)
        self.assertEqual(self.arguments()[:-1], [
            "-ExitOnError", "1", "-NoGui", "1", "-AutoConnect", "1", "-Device", "MCXN947_M33_0",
            "-If", "SWD", "-Speed", "5000", "-JTAGConf", "-1,-1", "-CommandFile",
        ])
        executed = [line[7:] for line in success.stdout.splitlines() if line.startswith("J-Link>")]
        stage = Path(executed[-2].split('"')[1]).parent
        self.assertFalse(stage.exists())
        executed = [line.replace(str(stage) + os.sep, "") for line in executed]
        self.assertEqual(executed[:-2], ["r", "h", 'loadfile "BOOT.bin" 0x0', 'loadfile "APP.bin" 0x4000', "r", "g"])
        self.assertRegex(executed[-2], r'(?i)^log ".+"$')
        self.assertEqual(executed[-1], "qc")
        failure = self.invoke("burn", "--nowait", exit_code=23)
        self.assertEqual(failure.returncode, 23, (failure.stdout, failure.stderr))
        self.assertIn("original native error", failure.stderr)
        self.assertIn("programming and verifying firmware", failure.stderr)
        self.assertNotIn("Press Enter", failure.stdout)

    def test_raw_reflash_and_app_only_boot_check(self):
        check_offline_burn(self, self.root, lambda mode: self.invoke("burn", "--nowait", stop=mode))

    def test_incomplete_command_file_cannot_reuse_a_previous_success(self):
        self.assertEqual(self.invoke("burn", "--nowait").returncode, 0)
        stale = self.root / "completed.log"
        stale.write_text("old success")
        for stop in ("early", "partial", "empty"):
            with self.subTest(stop=stop):
                result = self.invoke("burn", "--nowait", stop=stop)
                self.assertIn("Script processing completed.", result.stdout)
                self.assertNotEqual(result.returncode, 0, (result.stdout, result.stderr))
                self.assertIn("not confirmed", result.stderr)
                self.assertNotIn("programmed and verified", result.stdout)
                if stop == "partial":
                    self.assertEqual(result.stdout.count("J-Link>loadfile"), 1)
        self.assertEqual(stale.read_text(), "old success")

    def test_truncated_download_fails_before_commander_starts(self):
        (self.root / "download.jlink").write_bytes(b"r\ng\nqc\n")
        result = self.invoke("burn", "--nowait")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("download.jlink", result.stderr)
        self.assertFalse(self.argv.exists())

    def test_success_shows_the_close_delay(self):
        before = time.monotonic()
        success = self.invoke("burn")
        self.assertEqual(success.returncode, 0, (success.stdout, success.stderr))
        self.assertIn("This window will close in 10 seconds", success.stdout)
        self.assertGreaterEqual(time.monotonic() - before, 9.5)

    def test_successful_log_displays_path_and_waits_for_enter(self):
        with subprocess.Popen(self.command("log"), cwd=self.outside, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, errors="replace") as child:
            progress = queue.Queue()

            def read_prompt():
                lines = []
                for line in child.stdout:
                    lines.append(line)
                    if "Press Enter" in line or "10 seconds" in line:
                        break
                progress.put("".join(lines))

            reader = threading.Thread(target=read_prompt, daemon=True)
            reader.start()
            try:
                before_exit = progress.get(timeout=15)
                self.assertIn("Log saved to", before_exit)
                self.assertIn("Press Enter or close this window.", before_exit)
                self.assertNotIn("10 seconds", before_exit)
                self.assertIsNone(child.poll())
                self.assertIn("RTT first fragment and end", self.log.read_text(encoding="utf-8"))
                _, stderr = child.communicate(input="\n", timeout=15)
                self.assertEqual(child.returncode, 0, (before_exit, stderr))
            finally:
                if child.poll() is None:
                    child.kill()
                reader.join(timeout=5)

    def test_failure_waits_on_console_input_and_keeps_exit_status(self):
        env = dict(os.environ, FLY_TEST_TOOL_STATUS="23")
        with subprocess.Popen(self.command("burn"), cwd=self.outside, env=env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace") as child:
            stdout, stderr = child.communicate(input="\n", timeout=15)
            self.assertEqual(child.returncode, 23, (stdout, stderr))
            self.assertIn("Press Enter", stdout)
            self.assertIn("original native error", stderr)

    def test_lack_of_bundled_library_reports_package_setup_failure(self):
        for library in self.root.glob("tool/jlink/*/*.dll"):
            library.unlink()
        failure = self.invoke("burn", "--nowait")
        self.assertEqual(failure.returncode, 1, (failure.stdout, failure.stderr))
        self.assertIn("opening the offline package", failure.stderr)
        self.assertIn("Extract the complete J-Link ZIP", failure.stderr)
        self.assertFalse(self.argv.exists())

    def test_rtt_ambiguous_selected_shared_and_scanning(self):
        self.addresses.write_text("APP\tv1.2.3+4\t0x20001000\nBOOT\tv1.0.0\t0x20002000\n", encoding="ascii")
        ambiguous = self.invoke("log", "--nowait")
        self.assertEqual(ambiguous.returncode, 2, (ambiguous.stdout, ambiguous.stderr))
        self.assertIn("APP v1.2.3+4 at 0x20001000", ambiguous.stderr)
        self.assertIn("BOOT v1.0.0 at 0x20002000", ambiguous.stderr)
        self.assertFalse(self.argv.exists())

        selected = self.invoke("log", "--partition", "BOOT", "--nowait")
        self.assertEqual(selected.returncode, 0, (selected.stdout, selected.stderr))
        self.assertIn("RTT address for BOOT v1.0.0: 0x20002000", selected.stdout)
        self.assertEqual(self.arguments(), ["--device", "MCXN947_M33_0", "--if", "swd", "--speed", "5000",
                                            "--out_log", "log.txt", "--addr", "0x20002000"])
        self.assertIn("Log saved to", selected.stdout)
        self.assertNotIn("Press Enter", selected.stdout)

        scan = self.invoke("log", "--scan", "--nowait")
        self.assertEqual(scan.returncode, 0, (scan.stdout, scan.stderr))
        self.assertNotIn("--addr", self.arguments())

        self.addresses.write_text("APP\tv1.2.3\t0x20001000\nBOOT\tv1.0.0\t0x20001000\n", encoding="ascii")
        shared = self.invoke("log", "--nowait")
        self.assertEqual(shared.returncode, 0, (shared.stdout, shared.stderr))
        self.assertIn("RTT address for APP", shared.stdout)
        self.assertIn("RTT address for BOOT", shared.stdout)
        self.assertEqual(self.arguments()[-2:], ["--addr", "0x20001000"])

        self.addresses.write_text("", encoding="ascii")
        missing = self.invoke("log", "--nowait", exit_code=25)
        self.assertEqual(missing.returncode, 25, (missing.stdout, missing.stderr))
        self.assertIn("Scanning for the RTT control block", missing.stdout)
        self.assertIn("original native error", missing.stderr)
        self.assertIn("Log saved to", missing.stderr)
        self.assertNotIn("--addr", self.arguments())
        text = self.log.read_text(encoding="utf-8")
        self.assertEqual(text.count("RTT session started "), 4)
        self.assertEqual(text.count("RTT first fragment and end"), 4)

    def test_rtt_displays_and_saves_unterminated_text_while_running(self):
        env = dict(os.environ, FLY_TEST_SLOW_RTT="1")
        with subprocess.Popen(self.command("log", "--nowait"), cwd=self.outside, env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, stdin=subprocess.DEVNULL) as child:
            progress = queue.Queue()
            observed = queue.Queue()

            def relay():
                received = bytearray()
                while block := child.stdout.read(1):
                    received.extend(block)
                    if received.endswith(b"RTT first fragment"):
                        progress.put(True)
                observed.put(bytes(received))

            relay_thread = threading.Thread(target=relay, daemon=True)
            relay_thread.start()
            try:
                progress.get(timeout=15)
                self.assertIsNone(child.poll())
                deadline = time.monotonic() + 0.5
                while b"RTT first fragment" not in self.log.read_bytes() and time.monotonic() < deadline:
                    time.sleep(0.025)
                self.assertIn(b"RTT first fragment", self.log.read_bytes())
                stdout = observed.get(timeout=15)
                self.assertEqual(child.wait(timeout=15), 0, (stdout, child.stderr.read()))
                self.assertIn(b"Log saved to", stdout)
            finally:
                if child.poll() is None:
                    child.kill()
                relay_thread.join(timeout=5)


    @unittest.skipIf(os.name == "nt", "PowerShell process-group interruption tested on the local POSIX host")
    def test_rtt_retains_partial_output_when_interrupted(self):
        self.log.write_text("earlier session\n", encoding="ascii")
        env = dict(os.environ, FLY_TEST_SLOW_RTT="1")
        with subprocess.Popen(self.command("log", "--nowait"), cwd=self.outside, env=env, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, start_new_session=True) as child:
            try:
                deadline = time.monotonic() + 10
                while b"RTT first fragment" not in self.log.read_bytes() and time.monotonic() < deadline:
                    time.sleep(0.025)
                self.assertIsNone(child.poll())
                partial = self.log.read_bytes()
                self.assertTrue(partial.startswith(b"earlier session\n"))
                self.assertIn(b"RTT session started ", partial)
                self.assertTrue(partial.endswith(b"RTT first fragment"))
                os.killpg(child.pid, signal.SIGINT)
                child.wait(timeout=10)
                self.assertEqual(self.log.read_bytes(), partial)
            finally:
                if child.poll() is None:
                    os.killpg(child.pid, signal.SIGKILL)


if __name__ == "__main__":
    unittest.main()
