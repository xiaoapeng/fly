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
            if (!strncmp(line, "VerifyBin ", 10) && mode && !strcmp(mode, "race")
                && strstr(line, "0x20054000")) {
                fclose(script);
                return 99;
            }
            if (mode && !strcmp(mode, "replace") && !strncmp(line, "loadfile ", 9)) {
                char *first = strchr(line, '"'), *last = strrchr(line, '"');
                if (!first || first == last) return 91;
                *last = '\0';
                FILE *image = fopen(first + 1, "rb");
                char bytes[4];
                if (!image || fread(bytes, 1, 4, image) != 4 || memcmp(bytes, "test", 4)) return 92;
                fclose(image);
            }
            if (!strncmp(line, "VerifyBin ", 10) && strstr(line, ".primary-reset.bin")) {
                char *first = strchr(line, '"'), *last = strrchr(line, '"');
                if (!first || first == last || strncmp(last + 1, ", 0x3e000", 9)) return 90;
                *last = '\0';
                FILE *sector = fopen(first + 1, "rb");
                if (!sector) return 89;
                for (int index = 0; index < 8192; ++index) if (fgetc(sector) != 255) return 88;
                if (fgetc(sector) != EOF) return 87;
                fclose(sector);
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
                int stale = mode && !strcmp(mode, "stale");
                int native_data = mode && !strcmp(mode, "native-data");
                int native_trial = mode && !strcmp(mode, "native-trial");
                int plain = mode && (!strcmp(mode, "plain") || !strcmp(mode, "small") || stale || native_data || native_trial);
                int factory = mode && !strcmp(mode, "factory");
                int installing = mode && !strcmp(mode, "installing");
                if (addr == 0 && length == 8 && !factory) {
                    if (plain) memcpy(data, "\x00\xe0\x04\x20\x7d\x04\0\0", 8);
                    else memcpy(data, "\xe0\xff\x05\x20\x99\0\0\0", 8);
                }
                if (addr == 0x10000 && (!plain || stale || native_trial) && !factory && !installing)
                    memcpy(data, "\x3d\xb8\xf3\x96", 4);
                if (addr == 0x2005fff0) memcpy(data, installing ? "\x02\0\0\0" : "\x03\0\0\0", 4);
                if (addr == 0x3e000 && mode && !strcmp(mode, "plain")) data[10] = 0xab;
                if (addr == 0x20054000 && (!plain || stale || native_trial) && !factory && !installing) {
                    memset(data, 0, sizeof data);
                    memcpy(data, "FLY1", 4);
                    if (native_trial || (mode && !strcmp(mode, "trial"))) data[32] = 4;
                    if (mode && !strcmp(mode, "busy")) data[4] = 1;
                }
                if (addr == 0x131ff0 && mode && !strcmp(mode, "pending")) data[0] = 0x10;
                if (addr == 0x3e000 && mode && !strcmp(mode, "swap")) data[8192 - 16] = 0x10;
                if (addr == 0x131ff0 && native_data) memset(data, 0x5a, length);
                if (addr == 0x3e000 && native_data)
                    memcpy(data + length - 16, "\x10\x00\x2d\xe1\x5d\x29\x41\x0b\x8d\x77\x67\x9c\x11\x0f\x1f\x8a", 16);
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


def check_native_reflash(test, root, burn):
    # Match the vectors, primary trailer and DATA read back by the native-data fixture.
    app = bytearray(b"\xff" * 0x40000)
    app[:8] = bytes.fromhex("00e004207d040000")
    app[-16:] = bytes.fromhex("10002de15d29410b8d77679c110f1f8a")
    commands = "qc\n// MCUboot 0 native\n"
    for name, image in (("APP.bin", app), ("DATA.bin", b"Z" * 0x2000)):
        (root / name).write_bytes(image)
        commands += f"// SHA256 {hashlib.sha256(image).hexdigest()} {name}\n"
    commands += provider._command_body([{"address": "0x0"}, {"address": "0x130000"}], ["APP.bin", "DATA.bin"])
    settings = ("MCXN947_M33_0", "SWD", "4000", "-1,-1")
    (root / "download.jlink").write_bytes(commands.encode("ascii"))
    (root / "jlink-settings.tsv").write_bytes(provider._settings_table(settings, commands).encode("ascii"))
    for state in ("factory", "native-data"):
        with test.subTest(state=state):
            result = burn(state)
            test.assertEqual(result.returncode, 0, result.stderr)
            test.assertEqual(result.stdout.count("J-Link>VerifyBin"), 6)
            loads = [line.split('"')[-2:] for line in result.stdout.splitlines() if line.startswith("J-Link>loadfile ")]
            test.assertEqual([(Path(path).name, address.strip()) for path, address in loads],
                             [("APP.bin", "0x0"), ("DATA.bin", "0x130000")])
            test.assertNotIn("j-link>erase", result.stdout.lower())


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
        settings = ("MCXN947_M33_0", "SWD", "5000", "-1,-1")
        commands = provider._command_body([{"address": "0x0"}, {"address": "0x4000"}],
                                          ["BOOT.bin", "APP.bin"])
        (self.root / "download.jlink").write_bytes(commands.encode("ascii"))
        (self.root / "jlink-settings.tsv").write_bytes(provider._settings_table(settings, commands).encode("ascii"))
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
        self.assertEqual(executed[:-2], ["r", "h", 'loadfile "BOOT.bin" 0x0', 'loadfile "APP.bin" 0x4000', "r", "g"])
        self.assertRegex(executed[-2], r'(?i)^log ".+"$')
        self.assertEqual(executed[-1], "qc")
        failure = self.invoke("burn", "--nowait", exit_code=23)
        self.assertEqual(failure.returncode, 23, (failure.stdout, failure.stderr))
        self.assertIn("original native error", failure.stderr)
        self.assertIn("programming and verifying firmware", failure.stderr)
        self.assertNotIn("Press Enter", failure.stdout)

    def install_preflight(self):
        name = "jlink-offline.ps1"
        body = (OFFLINE / name).read_text(encoding="utf-8")
        adapter = provider._programming_adapter("MCXN947")
        (self.root / name).write_bytes(provider._embed_preflight(body, adapter, name).encode("utf-8"))

    def test_native_reflash(self):
        self.install_preflight()
        check_native_reflash(self, self.root, lambda state: self.invoke("burn", "--nowait", stop=state))

    def test_mcx_preflight_without_sdk(self):
        settings = ("MCXN947_M33_0", "SWD", "4000", "-1,-1")
        binary = (self.root / "APP.signed.bin")
        binary.write_bytes(b"test")
        commands = ("qc\n// MCUboot 0 -\n"
                    "// SHA256 9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08 APP.signed.bin\n"
                    "r\nh\nloadfile \"APP.signed.bin\" 0x10000\nr\ng\nqc\n")
        (self.root / "download.jlink").write_bytes(commands.encode("ascii"))
        (self.root / "jlink-settings.tsv").write_bytes(provider._settings_table(settings, commands).encode("ascii"))
        missing = self.invoke("burn", "--nowait")
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("Missing target preflight", missing.stderr)
        self.assertNotIn("J-Link>", missing.stdout)
        self.install_preflight()
        for mode in ("trial", "pending", "swap", "busy", "race", "installing", "plain", "factory", "ok", "replace"):
            with self.subTest(mode=mode):
                result = self.invoke("burn", "--nowait", stop=mode)
                self.assertIn("SaveBin", result.stdout, result.stderr)
                if mode == "race":
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(result.stdout.count("J-Link>VerifyBin"), 6)
                    self.assertNotRegex(result.stdout, r"J-Link>(r\s|h\s|loadfile)")
                elif mode in ("ok", "plain", "factory", "replace"):
                    self.assertEqual(result.stdout.count("J-Link>VerifyBin"), 6)
                    if mode == "replace":
                        self.assertEqual(binary.read_bytes(), b"swap")
                        path = result.stdout.split('J-Link>loadfile "')[1].split('"')[0]
                        self.assertFalse(Path(path).exists(), "Private image copy should have been removed")
                    self.assertEqual(result.returncode, 0, (result.stderr, result.stdout))
                    self.assertIn('J-Link>loadfile', result.stdout)
                    self.assertEqual(self.arguments()[:2], ["-SelectEmuBySN", "1234"])
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("MCUboot update active", result.stderr)
                    self.assertNotIn("J-Link>loadfile", result.stdout)
        binary.write_bytes(b"test")
        for state, kind, reset in (("plain", "offset-v1", True), ("small", "offset-v1", False),
                                   ("ok", "offset-v1", False), ("stale", "-", False),
                                   ("native-data", "native", False), ("native-data", "offset-v1", False),
                                   ("native-trial", "native", False), ("installing", "native", False),
                                   ("ok", "legacy", False), ("plain", "legacy", False),
                                   ("factory", "legacy", False)):
            with self.subTest(state=state, kind=kind):
                package = commands.replace("MCUboot 0 -", f"MCUboot 0 {kind}")
                (self.root / "download.jlink").write_bytes(package.encode("ascii"))
                table = provider._settings_table(settings, package)
                (self.root / "jlink-settings.tsv").write_bytes(table.encode("ascii"))
                outcome = self.invoke("burn", "--nowait", stop=state)
                if kind == "legacy":
                    self.assertNotEqual(outcome.returncode, 0)
                    self.assertIn("Legacy signed APP", outcome.stderr)
                    self.assertNotIn("J-Link>SaveBin", outcome.stdout)
                    self.assertNotIn("J-Link>loadfile", outcome.stdout)
                elif state == "native-data" and kind == "offset-v1":
                    self.assertNotEqual(outcome.returncode, 0)
                    self.assertIn("secondary slot has existing data", outcome.stderr)
                    self.assertNotIn("J-Link>loadfile", outcome.stdout)
                elif state in ("native-trial", "installing"):
                    self.assertNotEqual(outcome.returncode, 0)
                    self.assertIn("MCUboot update active", outcome.stderr)
                    self.assertNotRegex(outcome.stdout, r"J-Link>(r\s|h\s|loadfile)")
                else:
                    self.assertEqual(outcome.returncode, 0, outcome.stderr)
                    self.assertNotIn("j-link>erase", outcome.stdout.lower())
                    self.assertEqual(outcome.stdout.count('exec SetDisableSkipBlankDataOnProg = 1'), int(reset))
                    self.assertEqual(outcome.stdout.count('exec SetDisableSkipBlankDataOnProg = 0'), int(reset))
                    self.assertEqual(outcome.stdout.count('.primary-reset.bin" 0x3e000'), int(reset))
                    self.assertEqual(outcome.stdout.count('.primary-reset.bin", 0x3e000'), int(reset))
        binary.write_bytes(b"changed")
        result = self.invoke("burn", "--nowait")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("APP.signed.bin", result.stderr)
        self.assertNotIn("SaveBin", result.stdout)

    def test_app_only_requires_the_actual_boot_digest(self):
        self.install_preflight()
        settings = ("MCXN947_M33_0", "SWD", "4000", "-1,-1")
        for boot in (bytes(4), b"\xff" * 4):
            with self.subTest(boot=boot):
                commands = (f"qc\n// MCUboot 4 {hashlib.sha256(boot).hexdigest()}\n"
                            'r\nh\nloadfile "APP.signed.bin" 0x10000\nr\ng\nqc\n')
                (self.root / "download.jlink").write_bytes(commands.encode("ascii"))
                table = provider._settings_table(settings, commands)
                (self.root / "jlink-settings.tsv").write_bytes(table.encode("ascii"))
                result = self.invoke("burn", "--nowait")
                # The fixture returns four erased BOOT bytes.
                if boot == bytes(4):
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("matching BOOT", result.stderr)
                    self.assertNotIn("J-Link>loadfile", result.stdout)
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout.count("J-Link>VerifyBin"), 7)
                    self.assertIn("J-Link>loadfile", result.stdout)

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
