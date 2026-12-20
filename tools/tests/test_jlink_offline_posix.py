"""Exercise the extracted POSIX RTT launcher without a physical probe."""

import os
from pathlib import Path
import select
import shutil
import signal
import subprocess
from tempfile import TemporaryDirectory
import time
import unittest


LAUNCHER = Path(__file__).resolve().parents[2] / "templates/tools/jlink/offline/log.sh"
READER = """#!/bin/sh
printf '%s\\n' "$@" > reader-arguments
while [ "$1" != --out_log ]; do shift; done
printf 'payload kept\\n' >> "$2"
printf 'payload shown\\n'
if [ "${MOCK_READER_MODE-}" = wait ]; then
    printf '%s\\n' "$$" > reader-pid
    exec sleep 15
fi
if [ "${MOCK_READER_MODE-}" = fail ]; then
    printf 'original RTT reader error\\n' >&2
    exit 37
fi
"""


@unittest.skipUnless(os.name == "posix", "POSIX launcher")
class JlinkOfflinePosixTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory(prefix="fly jlink offline ")
        self.addCleanup(work.cleanup)
        self.work = Path(work.name).resolve()
        self.package = self.work / "项目 with spaces"
        self.package.mkdir()
        shutil.copy2(LAUNCHER, self.package / "log.sh")
        self.command = ["/bin/sh", str(self.package / "log.sh")]
        self.arguments = self.package / "reader-arguments"
        self.log = self.package / "log.txt"
        self.addresses = self.package / "rtt-addresses.tsv"
        self.addresses.write_text("APP\tv1.2.3\t0x20000000\n")
        (self.package / "jlink-settings.tsv").write_text(
            "device\tTEST_DEVICE\ninterface\tSWD\nspeed\t4567\nscan_chain\t-1,-1\n"
        )
        self.readers = []
        for system in ("macos", "linux-x64", "linux-x86"):
            reader = self.package / "tool/jlink" / system / "rtt-shell"
            reader.parent.mkdir(parents=True)
            reader.write_text(READER)
            reader.chmod(0o755)
            self.readers.append(reader)

    def run_log(self, *options, mode=""):
        return subprocess.run(
            [*self.command, *options], cwd=self.work, capture_output=True, text=True, timeout=8,
            env={**os.environ, "MOCK_READER_MODE": mode},
        )

    def test_single_address_starts_sessions_and_appends_to_existing_log(self):
        self.log.write_text("old log without newline")
        for _ in range(2):
            result = self.run_log()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("APP v1.2.3 at 0x20000000", result.stdout)
            self.assertIn("payload shown", result.stdout)
            self.assertIn(str(self.log), result.stdout)
            self.assertEqual(self.arguments.read_text().splitlines(), [
                "--device", "TEST_DEVICE", "--if", "swd", "--speed", "4567",
                "--addr", "0x20000000", "--out_log", "log.txt",
            ])
        log = self.log.read_text()
        self.assertTrue(log.startswith("old log without newline\n"))
        self.assertEqual(log.count("payload kept"), 2)
        self.assertRegex(log, r"--- RTT session started \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ ---")

    def test_multiple_addresses_require_partition_or_scan(self):
        self.addresses.write_text("APP\tv1.2.3+4\t0x20000000\nBOOT\tv1.0.0\t0x20000010\n")
        unclear = self.run_log()
        self.assertEqual(unclear.returncode, 2)
        self.assertIn("APP v1.2.3+4 at 0x20000000", unclear.stderr)
        self.assertIn("BOOT v1.0.0 at 0x20000010", unclear.stderr)
        self.assertFalse(self.arguments.exists())
        self.assertFalse(self.log.exists())

        selected = self.run_log("--partition", "BOOT")
        self.assertEqual(selected.returncode, 0, selected.stderr)
        self.assertIn("0x20000010", self.arguments.read_text().splitlines())
        self.assertNotIn("0x20000000", self.arguments.read_text().splitlines())
        scanned = self.run_log("--scan")
        self.assertEqual(scanned.returncode, 0, scanned.stderr)
        self.assertIn("RTT scan requested", scanned.stdout)
        self.assertNotIn("--addr", self.arguments.read_text().splitlines())

    def test_shared_address_auto_selects_but_partition_with_different_addresses_does_not(self):
        self.addresses.write_text("APP\tv1.2.3\t0x20000000\nBOOT\tv1.0.0\t0x20000000\n")
        common = self.run_log()
        self.assertEqual(common.returncode, 0, common.stderr)
        self.assertIn("APP v1.2.3", common.stdout)
        self.assertIn("BOOT v1.0.0", common.stdout)
        self.assertEqual(self.arguments.read_text().splitlines().count("--addr"), 1)

        self.addresses.write_text("APP\tv1.2.3\t0x20000000\nAPP\tv1.2.3\t0x20000010\n")
        unclear = self.run_log("--partition", "APP")
        self.assertEqual(unclear.returncode, 2)
        self.assertIn("The selected partition has multiple RTT addresses", unclear.stderr)

    def test_no_symbols_scans_and_missing_reader_is_reported(self):
        self.addresses.write_bytes(b"")
        empty = self.run_log()
        self.assertEqual(empty.returncode, 0, empty.stderr)
        self.assertIn("No RTT address in packaged symbols", empty.stdout)
        self.assertNotIn("--addr", self.arguments.read_text().splitlines())
        for reader in self.readers:
            reader.unlink()
        missing = self.run_log()
        self.assertEqual(missing.returncode, 1)
        self.assertIn("RTT reader missing or not executable", missing.stderr)

    def test_reader_failure_preserves_original_error_status_and_data(self):
        failed = self.run_log(mode="fail")
        self.assertEqual(failed.returncode, 37)
        self.assertIn("original RTT reader error", failed.stderr)
        self.assertIn(str(self.log), failed.stderr)
        self.assertIn("payload kept", self.log.read_text())

    def test_cancel_after_data_is_received_reaps_the_reader_and_keeps_the_log(self):
        with subprocess.Popen(
            self.command, cwd=self.work, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, env={**os.environ, "MOCK_READER_MODE": "wait"},
        ) as process:
            pid_file = self.package / "reader-pid"
            try:
                deadline = time.monotonic() + 5
                displayed = b""
                while b"payload shown" not in displayed and time.monotonic() < deadline:
                    if select.select([process.stdout], [], [], 0.05)[0]:
                        displayed += os.read(process.stdout.fileno(), 4096)
                self.assertIn(b"payload shown", displayed)
                reader_pid = ""
                while not reader_pid and time.monotonic() < deadline:
                    try:
                        reader_pid = pid_file.read_text().strip()
                    except FileNotFoundError:
                        time.sleep(0.02)
                self.assertIn("payload kept", self.log.read_text())
                self.assertIsNone(process.poll())
                process.send_signal(signal.SIGTERM)
                _, errors = process.communicate(timeout=5)
                self.assertEqual(process.returncode, 143, errors)
                self.assertIn(str(self.log), errors)
                self.assertIn("payload kept", self.log.read_text())
                with self.assertRaises(ProcessLookupError):
                    os.kill(int(reader_pid), 0)
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()


if __name__ == "__main__":
    unittest.main()
