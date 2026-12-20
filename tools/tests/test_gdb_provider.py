"""Regressions for the owned and external GDB server lifecycle."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import socket
from subprocess import TimeoutExpired
import sys
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

from action_protocol import read_json, write_json
from gdb_provider import serve, stop
from provider_runtime import ProviderError


def debug_request(work, server, endpoint=None):
    return {
        "request_id": str(uuid4()),
        "project_root": str(work), "sdk_root": str(work),
        "provider": "test", "board": {"id": "board/test", "core_id": "core0"},
        "target": "default", "build_type": "Debug",
        "input": {"kind": "build", "elf_path": str(work / "app.elf"), "debug_file_path": None},
        "options": {
            "profile": server, "mode": "attach", "server": server, "partition": None,
            "endpoint": endpoint, "gdb_path": sys.executable,
        },
    }


def stop_request(request, path, session_id):
    return dict(request, input={"kind": "session", "session_path": str(path), "session_id": session_id})


class ExternalAssociationTests(TestCase):
    def test_missing_stop_task_does_not_leave_an_open_association(self):
        with TemporaryDirectory() as work, socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            host, port = listener.getsockname()
            path = Path(work) / "session.json"
            request = debug_request(Path(work), "external", {"host": host, "port": port})

            def unexpected_callback(*_args):
                self.fail("An external session must not start or inspect an owned server")

            result = serve(
                request, path, {"after_connect": []}, start_server=unexpected_callback,
                ready=unexpected_callback, connected=unexpected_callback, association_timeout=0,
            )
            self.assertEqual(result["session_id"], read_json(path)["session_id"])
            self.assertFalse(stop(stop_request(request, path, result["session_id"]))["stopped"])
            with socket.create_connection((host, port), timeout=1):
                pass


class OwnedAssociationTests(TestCase):
    def setUp(self):
        work = TemporaryDirectory(prefix="fly gdb session ")
        self.addCleanup(work.cleanup)
        self.path = Path(work.name) / "session.json"
        self.request = debug_request(self.path.parent, "owned")
        self.process = Mock(stdin=Mock())
        self.process.poll.return_value = None

    def marker(self, suffix):
        return self.path.with_name(f"{self.path.name}.{suffix}")

    def start_server(self, endpoint, log):
        log.write(f"listening on {endpoint['port']}\n")
        return self.process

    def test_stop_requires_matching_session_and_owner_and_cleans_up_child(self):
        session_id = uuid4()
        identity = {"session_id": str(session_id), "request_id": self.request["request_id"]}
        stale = dict(identity, request_id=str(uuid4()))
        write_json(self.marker("stop"), stale)
        client_seen = Event()
        shutdown = Event()
        self.process.poll.side_effect = lambda: 0 if shutdown.is_set() else None

        def connected(_log):
            client_seen.set()
            return True

        with patch("gdb_provider.uuid4", return_value=session_id), ThreadPoolExecutor(max_workers=1) as pool:
            active = pool.submit(
                serve, self.request, self.path, {"after_connect": ["monitor halt"]},
                start_server=self.start_server, ready=lambda log, endpoint: f"listening on {endpoint['port']}" in log,
                connected=connected, start_timeout=2, connect_timeout=2,
            )
            try:
                self.assertTrue(client_seen.wait(timeout=5), "GDB association did not publish a ready descriptor")
                descriptor = read_json(self.path)
                self.assertEqual(descriptor["state"], "ready")
                self.assertEqual(descriptor["after_connect"], ["monitor halt"])
                self.assertEqual(descriptor["session_id"], identity["session_id"])
                self.assertEqual(descriptor["request_id"], identity["request_id"])
                self.assertEqual(descriptor["elf_path"], self.request["input"]["elf_path"])
                self.assertEqual(read_json(self.marker("owner")), {
                    **identity, "project_root": self.request["project_root"], "sdk_root": self.request["sdk_root"],
                })

                good = stop_request(self.request, self.path, identity["session_id"])
                for invalid in (stop_request(self.request, self.path, str(uuid4())),
                                dict(good, project_root=str(self.path.parent / "other"))):
                    with self.assertRaises(ProviderError) as mismatch:
                        stop(invalid)
                    self.assertEqual(mismatch.exception.code, "SESSION_MISMATCH")
                    self.assertEqual(read_json(self.marker("stop")), stale)

                self.assertFalse(active.done())
                self.assertEqual(stop(good), {"session_id": identity["session_id"], "stopped": True})
                self.assertEqual(active.result(timeout=5), {"session_id": identity["session_id"]})
                self.assertEqual(read_json(self.marker("stop")), identity)
                self.assertEqual(read_json(self.marker("closed")), identity)
                self.assertFalse(stop(good)["stopped"])
            finally:
                shutdown.set()

        self.process.terminate.assert_called_once_with()
        self.process.wait.assert_called_once()
        self.process.stdin.close.assert_called_once_with()

    def test_server_failure_before_ready_does_not_publish_association(self):
        self.process.poll.return_value = 17

        with self.assertRaises(ProviderError) as failed:
            serve(self.request, self.path, {"after_connect": []}, start_server=self.start_server,
                  ready=lambda _log, _endpoint: False, connected=lambda _log: self.fail("no ready server"))

        self.assertEqual(failed.exception.code, "TOOL_FAILED")
        self.assertEqual(failed.exception.exit_code, 17)
        self.assertEqual(failed.exception.data["tool_exit_code"], 17)
        self.assertTrue(self.marker("log").is_file())
        self.assertFalse(self.path.exists())
        self.assertFalse(self.marker("owner").exists())
        self.assertFalse(self.marker("closed").exists())
        self.process.terminate.assert_not_called()
        self.process.stdin.close.assert_called_once_with()

    def test_server_timeout_before_ready_kills_child_if_termination_stalls(self):
        self.process.wait.side_effect = [TimeoutExpired("fake-server", 3), 0]

        with self.assertRaises(ProviderError) as failed:
            serve(self.request, self.path, {"after_connect": []}, start_server=self.start_server,
                  ready=lambda _log, _endpoint: False, connected=lambda _log: self.fail("no ready server"),
                  start_timeout=0)

        self.assertEqual(failed.exception.code, "TIMEOUT")
        self.assertFalse(self.path.exists())
        self.assertFalse(self.marker("owner").exists())
        self.assertFalse(self.marker("closed").exists())
        self.process.terminate.assert_called_once_with()
        self.process.kill.assert_called_once_with()
        self.process.stdin.close.assert_called_once_with()

    def test_clean_exit_after_ready_without_client_closes_association(self):
        def exited_without_client(_log):
            self.process.poll.return_value = 0
            return False

        with self.assertRaises(ProviderError) as failed:
            serve(self.request, self.path, {"after_connect": []}, start_server=self.start_server,
                  ready=lambda _log, _endpoint: True, connected=exited_without_client)

        self.assertEqual(failed.exception.code, "SESSION_NOT_READY")
        descriptor = read_json(self.path)
        self.assertEqual(read_json(self.marker("closed")), {
            "session_id": descriptor["session_id"], "request_id": self.request["request_id"],
        })
        request = stop_request(self.request, self.path, descriptor["session_id"])
        self.assertFalse(stop(request)["stopped"])
        self.assertFalse(self.marker("stop").exists())
        self.process.terminate.assert_not_called()
        self.process.stdin.close.assert_called_once_with()
