"""Run the user-facing J-Link mailbox client without a physical device."""

from contextlib import redirect_stdout
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch


CLIENT = Path(__file__).resolve().parents[2] / "templates/features/mcuboot/mcuboot.py"
spec = importlib.util.spec_from_file_location("mcx_update", CLIENT)
client = importlib.util.module_from_spec(spec)
spec.loader.exec_module(client)


class OfflineLink:
    def JLINKARM_ReadMemEx(self, *args):
        return -1


class Mailbox:
    def __init__(self):
        self.header = [client.MAGIC] + [0] * 15
        self.header[10] = 1
        self.body = b""
        self.received = b""
        self.commands = []
        self.reject = False

    def read(self):
        return tuple(self.header)

    def write(self, offset, data):
        if offset == 64:
            self.body = data
            return
        if offset == 12:
            self.header[3:7] = struct.unpack("<4I", data)
            return
        assert offset == 4
        number, = struct.unpack("<I", data)
        self.header[1:3] = [number, number]
        command, pos, size, total = self.header[3:7]
        self.commands.append(command)
        if command == client.BEGIN:
            self.digest, self.size = self.body, total
            self.header[8] = 1
        elif command == client.WRITE:
            assert pos == len(self.received) and 0 < size == len(self.body) <= 1024
            self.received += self.body
        elif command == client.FINISH:
            assert self.size == len(self.received) and hashlib.sha256(self.received).digest() == self.digest
            self.header[8] = 2
            if self.reject:
                self.header[7] = 5
        elif command == client.REQUEST_TEST:
            self.header[8] = 3
        elif command == client.RESET:
            self.header[1:3] = [0, 0]
            if self.header[8] == 3:
                self.header[8] = 4
                self.header[10:14] = struct.unpack_from("<BBHI", self.received, 20)
            elif self.header[8] == 4:
                self.header[8], self.header[10:14] = 0, [1, 0, 0, 0]
        elif command == client.CONFIRM:
            self.header[8] = 0


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.probe = Mailbox()
        self.image = struct.pack("<IIHHIIBBHI", 0x96f3b83d, 0, 1024, 0, 2048, 0, 2, 3, 4, 999) + bytes(3001)

    def invoke(self, action, image=None):
        output = io.StringIO()
        with redirect_stdout(output), patch.object(client.time, "sleep"):
            client.run(self.probe, action, image)
        return output.getvalue()

    def test_transfer_and_confirm(self):
        self.assertIn("version=2.3.4+999 state=trial", self.invoke("upgrade", self.image))
        self.assertEqual(self.probe.received, self.image)
        with self.assertRaisesRegex(RuntimeError, "in trial"):
            self.invoke("upgrade", self.image)
        self.assertEqual(self.probe.commands.count(client.BEGIN), 1)
        self.invoke("confirm")
        self.assertIn("version=2.3.4+999 state=confirmed", self.invoke("reset"))

    def test_download_without_activation_then_reset_to_revert(self):
        self.assertIn("state=ready", self.invoke("download", self.image))
        self.assertNotIn(client.REQUEST_TEST, self.probe.commands)
        self.invoke("request-test")
        self.assertIn("version=1.0.0+0 state=confirmed", self.invoke("reset"))

    def test_rejection_never_activates(self):
        self.probe.reject = True
        with self.assertRaisesRegex(RuntimeError, "signature rejected"):
            self.invoke("upgrade", self.image)
        self.assertNotIn(client.REQUEST_TEST, self.probe.commands)
        self.assertNotIn(client.RESET, self.probe.commands)

    def test_busy_or_absent_mailbox_never_writes(self):
        self.probe.header[1] = 1
        with self.assertRaisesRegex(RuntimeError, "busy"):
            self.invoke("status")
        self.probe.header[0] = 0
        with patch.object(client.time, "monotonic", side_effect=[0, 1, 10]), self.assertRaisesRegex(
                RuntimeError, "not ready"):
            self.invoke("status")
        self.assertFalse(self.probe.commands)

    def test_status_waits_for_boot_publication_without_premature_writes(self):
        read = self.probe.read
        samples = iter([None, (0,) * 16, (0,) * 16])

        def booting():
            sample = next(samples, True)
            if sample is True:
                return read()
            self.assertEqual(self.probe.commands, [])
            if sample is None:
                return client.Probe(OfflineLink(), 0).read()
            return sample

        with patch.object(self.probe, "read", side_effect=booting):
            self.assertIn("state=confirmed", self.invoke("status"))
        self.assertEqual(self.probe.commands, [client.STATUS])

    def test_status_retries_only_the_read_after_ack_and_preserves_device_errors(self):
        for result in (0, 6):
            with self.subTest(result=result):
                self.probe = Mailbox()
                self.probe.header[7] = result
                read = self.probe.read

                def samples():
                    yield read()
                    self.assertEqual(self.probe.header[1:3], [1, 1])
                    yield client.MailboxReadError("probe disconnected")
                    yield read()

                with patch.object(self.probe, "read", side_effect=samples()) as reads:
                    if result:
                        with self.assertRaisesRegex(RuntimeError, "unavailable"):
                            self.invoke("status")
                    else:
                        self.assertIn("state=confirmed", self.invoke("status"))
                self.assertEqual(reads.call_count, 3)
                self.assertEqual(self.probe.commands, [client.STATUS])

    def test_status_permanent_loss_after_ack_uses_original_deadline(self):
        read = self.probe.read

        def offline_after_ack():
            if self.probe.commands:
                return client.Probe(OfflineLink(), 0).read()
            return read()

        with patch.object(self.probe, "read", side_effect=offline_after_ack) as reads, patch.object(
                client.time, "monotonic", side_effect=[0, 0, 0, 1, 29, 30]), self.assertRaisesRegex(
                client.MailboxReadError, "Cannot read MCUboot application mailbox"):
            self.invoke("status")
        self.assertEqual(reads.call_count, 3)
        self.assertEqual(self.probe.commands, [client.STATUS])

    def test_reset_loss_before_ack_waits_for_new_app_and_queries_it_once(self):
        read = self.probe.read
        samples = iter([None, None, (0,) * 16])

        def rebooting():
            if self.probe.commands[-1:] == [client.RESET]:
                sample = next(samples, True)
                if sample is None:
                    return client.Probe(OfflineLink(), 0).read()
                if sample is not True:
                    return sample
            return read()

        with patch.object(self.probe, "read", side_effect=rebooting):
            self.assertIn("state=trial", self.invoke("upgrade", self.image))
            samples = iter([None, (0,) * 16])
            self.assertIn("state=confirmed", self.invoke("reset"))
        self.assertEqual(self.probe.commands.count(client.RESET), 2)
        self.assertEqual(self.probe.commands[-3:], [client.STATUS, client.RESET, client.STATUS])

    def test_reset_transport_never_returns_does_not_replay(self):
        read = self.probe.read

        def offline():
            if client.RESET in self.probe.commands:
                return client.Probe(OfflineLink(), 0).read()
            return read()

        with patch.object(self.probe, "read", side_effect=offline), patch.object(
                client.time, "monotonic", side_effect=range(200)), self.assertRaisesRegex(
                RuntimeError, "Cannot read MCUboot application mailbox"):
            self.invoke("reset")
        self.assertEqual(self.probe.commands, [client.STATUS, client.RESET])

    def test_explicit_reset_rejection_stops_immediately(self):
        write = self.probe.write

        def reject(offset, data):
            write(offset, data)
            if self.probe.commands[-1:] == [client.RESET]:
                self.probe.header[1:3] = [struct.unpack("<I", data)[0]] * 2
                self.probe.header[7] = 6

        with patch.object(self.probe, "write", side_effect=reject), self.assertRaisesRegex(
                RuntimeError, "unavailable"):
            self.invoke("reset")
        self.assertEqual(self.probe.commands, [client.STATUS, client.RESET])

    def test_default_image_verifies_current_manifest_and_sha(self):
        with tempfile.TemporaryDirectory() as work, patch.object(client, "__file__", str(Path(work) / "mcuboot.py")):
            root = Path(work) / "image"
            root.mkdir()
            pointer = dict(artifact_id="id", manifest_path="manifest.json")
            (root / "CURRENT.json").write_text(json.dumps(pointer))
            binary = root / "APP.signed.bin"
            binary.write_bytes(self.image)
            part = dict(name="APP", mcuboot={}, bin=dict(path=binary.name, sha256=hashlib.sha256(self.image).hexdigest()))
            (root / "manifest.json").write_text(json.dumps(dict(artifact_id="id", partitions=[part])))
            layout = dict(header_size=0x400, slot_size=0x30000, trailer_size=0x2000)
            self.assertEqual(client.read_image(None, layout), self.image)
            binary.write_bytes(self.image + b"!")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                client.read_image(None, layout)
            binary.write_bytes(bytes(0x2e001))
            with self.assertRaisesRegex(ValueError, "capacity"):
                client.read_image(binary, layout)
