"""Exercise the standalone sender over bidirectional pipes."""

import base64
import contextlib
import hashlib
import importlib.util
import io
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Timer
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


SCRIPT = Path(__file__).resolve().parents[2] / "templates/features/mcuboot-shell/fw_send.py"


class SenderTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.raw = bytes(range(71))
        image = Path(folder.name) / "APP.signed.bin"
        image.write_bytes(self.raw)
        self.proc = subprocess.Popen([sys.executable, SCRIPT, image, "--timeout", "0.25"],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        timer = Timer(8, self.proc.kill)
        self.addCleanup(self.proc.communicate)
        self.addCleanup(self.proc.kill)
        self.addCleanup(timer.cancel)
        timer.start()

    def command(self, op, seq, *args):
        line = self.proc.stdout.readline()
        self.assertLessEqual(len(line), 128)
        fields = line.decode("ascii").split()
        self.assertTrue(fields, "sender stopped before issuing command")
        if seq == 1:
            self.session = fields[2]
            self.assertTrue(0 < int(self.session) <= 0xffffffff)
        self.assertEqual(fields, ["fw", op, self.session, str(seq), *args])
        return line

    def begin(self, seq=1):
        self.command("begin", seq, str(len(self.raw)), hashlib.sha256(self.raw).hexdigest())

    def write(self, seq, offset):
        return self.command("write", seq, str(offset), base64.b64encode(
            self.raw[offset:offset + 64]).decode("ascii"))

    def reply(self, seq, op, offset, state="downloading"):
        line = f"@FW {self.session} {seq} {op} OK next={offset} state={state} version=1.0.0+0\r\n"
        self.proc.stdin.write(line[:4].encode())
        self.proc.stdin.flush()
        self.proc.stdin.write(line[4:].encode())
        self.proc.stdin.flush()

    def done(self, success):
        self.proc.wait(timeout=4)
        self.assertEqual(self.proc.stdout.read(), b"")
        log = self.proc.stderr.read().decode()
        self.assertEqual(self.proc.returncode == 0, success, log)
        return log

    def test_noise_stale_replies_and_lost_acknowledgements(self):
        self.begin()
        self.reply(1, "begin", 0)
        first = self.write(2, 0)
        err = f"@FW {self.session} 2 write ERR code=1"
        self.proc.stdin.write(f"log {err}\n{err} extra\n@FW 0 2 write ERR code=1\n".encode())
        self.reply(1, "write", 77)
        self.reply(2, "begin", 77)
        self.assertEqual(first, self.write(2, 0))
        self.reply(2, "write", 64)
        self.write(3, 64)
        self.reply(3, "write", 71)
        self.command("finish", 4)
        self.command("status", 5)
        self.reply(5, "status", 71, "ready")
        self.assertIn(f"fw test {self.session} 6", self.done(True))

    def test_retry_after_status_only(self):
        self.begin()
        self.command("status", 2)
        self.reply(2, "status", 0, "confirmed")
        self.begin(3)
        self.reply(3, "begin", 0)
        for seq, offset, end in ((4, 0, 64), (5, 64, 71)):
            self.write(seq, offset)
            self.reply(seq, "write", end)
        self.command("finish", 6)
        self.command("status", 7)
        self.reply(7, "status", 71)
        self.command("finish", 8)
        self.reply(8, "finish", 71, "ready")
        self.assertIn("ready (71 bytes), running version=1.0.0+0", self.done(True))

    def test_unowned_download_requires_matching_begin(self):
        self.begin()
        self.command("status", 2)
        self.reply(2, "status", 0)
        self.begin(3)
        self.proc.stdin.write(f"@FW {self.session} 3 begin ERR code=2\n".encode())
        self.proc.stdin.flush()
        self.assertIn("code 2", self.done(False))

    def test_writes_have_a_retry_limit(self):
        self.begin()
        self.reply(1, "begin", 0)
        original = self.write(2, 0)
        for _ in range(2):
            self.assertEqual(original, self.write(2, 0))
        self.assertIn("no reply for write", self.done(False))

    def test_wrong_offset_stops_transfer(self):
        self.begin()
        self.reply(1, "begin", 0)
        self.write(2, 0)
        self.reply(2, "write", 63)
        self.assertIn("expected next=64", self.done(False))

    def test_device_error(self):
        self.begin()
        self.proc.stdin.write(f"@FW {self.session} 1 begin ERR code=4\n".encode())
        self.proc.stdin.flush()
        self.assertIn("code 4", self.done(False))

    def test_no_status_reply_stops_transfer(self):
        self.begin()
        self.command("status", 2)
        self.assertIn("no reply", self.done(False))


class SharedSessionTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("fw_send", SCRIPT)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.client = SimpleNamespace(stdout=io.BytesIO(), stdin=io.BytesIO())
        self.events = []

    def rx(self, line):
        self.events.append("rx " + (line + "\r\n").encode().hex())

    def reply(self, seq, op, offset, state):
        self.events.append("sent")
        self.rx(f"@FW 123 {seq} {op} OK next={offset} state={state} version=1.0.0+0")

    def transfer(self):
        self.events.append("ready")
        self.reply(1, "begin", 0, "downloading")
        self.reply(2, "write", 1, "downloading")
        self.reply(3, "finish", 1, "ready")

    def startup(self):
        self.transfer()
        self.reply(4, "test", 1, "pending")
        self.events.append("sent")
        self.rx("[APP] MCUboot version 2.0.0+0 state=trial")
        self.rx("[APP] MCUboot version 2.0.0+0 state=confirmed")
        self.events.append("attached")

    def send(self, activate=True, version="2.0.0+0"):
        self.client.stdout = io.BytesIO(("\n".join(self.events) + "\n").encode())
        sender = self.module.Sender(123, 0.5, self.client)
        target = (version, 0x1234) if activate else None
        with contextlib.redirect_stderr(io.StringIO()):
            sender.send(io.BytesIO(b"x"), 1, "digest", target)

    def test_activation_requires_matching_archive_and_unique_symbol(self):
        with TemporaryDirectory() as folder:
            image = Path(folder).resolve() / "APP.signed.bin"
            image.write_bytes(b"x")
            digest = hashlib.sha256(b"x").hexdigest()
            record = {"sha256": digest}
            part = {"name": "APP", "address": "0x1000", "capacity": 64,
                    "bin": record, "mcuboot": {"version": "2.0.0+0"},
                    "symbols": {"elf": record, "debug_file": record}}
            payload = Mock()
            payload.load_artifact.return_value = {"partitions": [part]}
            payload.manifest_file.return_value = image
            elf = Mock()
            lookup = elf.ElfImage.return_value.writable_symbol_addresses
            with patch.dict(sys.modules, firmware_payload=payload, firmware_elf=elf):
                with self.assertRaisesRegex(ValueError, "matching symbols"):
                    self.module.activation_target(image, "wrong digest")
                lookup.side_effect = [[100], [200], [], [0x1001], [], [200]]
                with self.assertRaisesRegex(ValueError, "one writable"):
                    self.module.activation_target(image, digest)
                with self.assertRaisesRegex(ValueError, "invalid APP"):
                    self.module.activation_target(image, digest)
                self.assertEqual(self.module.activation_target(image, digest), ("2.0.0+0", 200))

    def test_shared_default_stops_at_ready(self):
        self.transfer()
        self.send(False)
        self.assertEqual(self.client.stdin.getvalue().splitlines(), [
            b"line fw begin 123 1 1 digest", b"line fw write 123 2 0 eA==", b"line fw finish 123 3"])

    def test_activation_without_reset_ack(self):
        self.startup()
        self.rx("[APP] MCUboot version 2.0.0+0 state=trial")
        self.rx("[APP] MCUboot version 2.0.0+0 state=confirmed")
        self.send()
        commands = self.client.stdin.getvalue().splitlines()
        self.assertEqual(commands[-2:], [b"line fw test 123 4", b"switch 0x00001234 fw reset 123 5"])
        self.assertEqual(len(commands), 5)

    def test_same_version_trial_with_console_prompt(self):
        self.startup()
        self.rx("nsshell> [APP] MCUboot version 1.0.0+0 state=trial")
        self.rx("[APP] MCUboot version 1.0.0+0 state=confirmed")
        self.send(version="1.0.0+0")
        self.assertNotIn(b"fw status", self.client.stdin.getvalue())

    def test_old_trial_cannot_confirm_after_attach(self):
        self.startup()
        self.rx("[APP] MCUboot version 2.0.0+0 state=confirmed")
        with self.assertRaisesRegex(RuntimeError, "unexpected startup"):
            self.send()
        self.assertEqual(self.client.stdin.getvalue().count(b"fw reset"), 1)

    def test_wrong_version_rejected(self):
        self.startup()
        self.rx("[APP] MCUboot version 1.0.0+0 state=trial")
        with self.assertRaisesRegex(RuntimeError, "unexpected startup"):
            self.send()

    def test_test_must_be_pending(self):
        self.transfer()
        self.reply(4, "test", 1, "ready")
        with self.assertRaisesRegex(RuntimeError, "expected pending"):
            self.send()
        self.assertNotIn(b"reset", self.client.stdin.getvalue())

    def test_queued_delivery_does_not_use_reply_timeout(self):
        self.transfer()
        original = self.module.Sender.wait_for

        def check_wait(sender, event, deadline):
            if event == "sent":
                self.assertIsNone(deadline)
            return original(sender, event, deadline)

        self.module.Sender.wait_for = check_wait
        self.send(False)


if __name__ == "__main__":
    unittest.main()
