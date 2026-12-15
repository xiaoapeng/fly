"""Old project scripts must not bypass programming checks in the selected SDK."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

SDK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SDK / "tool/python"))

from action_protocol import ActionError, read_json, write_json
from firmware_payload import create_payload
from project_actions import Dispatcher


class ProgrammingHandlerTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory(prefix="fly upgraded SDK ")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.project = self.root / "old"
        self.sdk = self.root / "sdk"
        self.source = self.sdk / "templates/tools/jlink"
        shutil.copytree(SDK / "templates/tools/jlink", self.source,
                        ignore=shutil.ignore_patterns("assets", "__pycache__"))
        shutil.copytree(SDK / "tool/python", self.sdk / "tool/python", ignore=shutil.ignore_patterns("__pycache__"))
        self.adapter = self.sdk / "package/mcuboot/mcxn947"
        self.adapter.mkdir(parents=True)
        for name in ("jlink.py", "jlink-burn.sh", "jlink-burn.ps1", "legacy-layout.json"):
            shutil.copyfile(SDK / "package/mcuboot/mcxn947" / name, self.adapter / name)
        # Use inert stand-ins for bundled assets, never execute a device tool.
        for file in (SDK / "templates/tools/jlink/assets").glob("*/*"):
            asset = self.source / "assets" / file.parent.name / file.name
            asset.parent.mkdir(parents=True, exist_ok=True)
            asset.write_bytes(b"fixture")
            asset.chmod(0o755)
        subprocess.run([sys.executable, "-B", SDK / "tool/python/project_new.py", "new", "old",
                        "--board", "frdm-mcxn947-core0", "--template", "baremetal", "--pack", "tool/jlink",
                        "--pack", "tool/renode", "--default", "flash-run=jlink", "--default", "log=jlink",
                        "--output", self.project], check=True, capture_output=True)
        self.installed = self.project / "tool/packs/tool/jlink"
        config = read_json(self.installed / "pack.json")
        config["settings"]["speed"] = 1200
        write_json(self.installed / "pack.json", config)
        for name in ("flash_actions.py", "jlink_support.py"):
            (self.installed / name).write_text("raise RuntimeError('stale provider executed')\n", encoding="utf-8")
        self.dispatcher = Dispatcher(self.project, self.sdk, tools={"jlink": str(self.root / "missing")},
                                     build_type="Release")
        raw = self.root / "raw.bin"
        raw.write_bytes(b"plain application")
        result = create_payload(self.project, target="default", build_type="Release", chip="MCXN947",
                                firmware_name="old", firmware_parts=[f"APP:1.0.0:0x0:4096:{raw}"])
        self.artifact = dict(kind="artifact", manifest_path=result["manifest_path"], artifact_id=result["artifact_id"])

    def test_old_application_uses_new_checks_and_exports_guarded_zip(self):
        action = self.dispatcher.select("flash-run")
        self.assertFalse(self.dispatcher.check(action)["available"])
        request = self.dispatcher.request(action, "execute", input_data=self.artifact)
        with self.assertRaisesRegex(ActionError, "TOOL_MISSING"):
            self.dispatcher.invoke(action, request, capture=True)
        export = self.dispatcher.select("export")
        request = self.dispatcher.request(export, "execute", input_data=self.artifact)
        result = self.dispatcher.invoke(export, request, capture=True)
        with ZipFile(result["archive_path"]) as archive:
            self.assertIn(b"speed\t1200", archive.read("jlink-settings.tsv"))
            self.assertIn(b"// MCUboot", archive.read("download.jlink"))
            self.assertIn(b'check_target()', archive.read("burn.sh"))
            self.assertIn(b'function Confirm-Target', archive.read("jlink-offline.ps1"))
            self.assertNotIn(b"# FLY_JLINK_PREFLIGHT", archive.read("burn.sh"))
        self.assertIn("stale provider", (self.installed / "flash_actions.py").read_text())

    def test_missing_board_adapter_blocks_export(self):
        (self.adapter / "jlink.py").unlink()
        action = self.dispatcher.select("export")
        request = self.dispatcher.request(action, "execute", input_data=self.artifact)
        with self.assertRaisesRegex(ActionError, "Restore J-Link programming adapters"):
            self.dispatcher.invoke(action, request, capture=True)

    def test_trial_refusal_survives_dispatch_and_preserves_real_tool_errors(self):
        if __package__:
            from .test_jlink_offline_windows import FIXTURE
        else:
            from test_jlink_offline_windows import FIXTURE
        compiler = shutil.which("gcc")
        if not compiler:
            self.skipTest("gcc required for Commander stand-in")
        commander = self.root / "Commander.exe"
        subprocess.run([compiler, "-std=c11", "-x", "c", "-", "-o", commander],
                       input=FIXTURE, text=True, check=True)
        self.dispatcher.tools["jlink"] = str(commander)
        action = self.dispatcher.select("flash-run")
        request = self.dispatcher.request(action, "execute", input_data=self.artifact)
        for mode, expected, status in (("trial", "INCOMPATIBLE_TARGET", 1), ("early", "EXECUTION_ERROR", 1),
                                       ("race", "TOOL_FAILED", 99)):
            with self.subTest(mode=mode), patch.dict(os.environ, FLY_TEST_STOP=mode):
                with self.assertRaises(ActionError) as caught:
                    self.dispatcher.invoke(action, request, capture=True)
                error = caught.exception
                self.assertEqual(error.code, expected, str(error))
                self.assertEqual(error.exit_code, status)
                if mode == "trial":
                    for command in ("status", "confirm", "reset"):
                        self.assertIn("mcuboot.py " + command, str(error))
                    self.assertNotIn("tool_exit_code", error.data)
                if mode == "race":
                    self.assertEqual(error.data["tool_exit_code"], status)

    def test_missing_whole_tool_pack_blocks_old_writes_and_exports_only(self):
        shutil.rmtree(self.source)
        for name in ("flash-run", "export"):
            action = self.dispatcher.select(name)
            for operation in ("check", "execute"):
                with self.subTest(name=name, operation=operation):
                    request = self.dispatcher.request(action, operation,
                                                      input_data=self.artifact if operation == "execute" else None)
                    with self.assertRaisesRegex(ActionError, "Restore the matching SDK tool pack tool/jlink"):
                        self.dispatcher.invoke(action, request, capture=True)
        self.check_local_handlers()

    def test_missing_sdk_manifest_cannot_fall_back_to_the_old_handler(self):
        (self.source / "pack.json").unlink()
        with self.assertRaisesRegex(ActionError, "Restore the matching SDK tool pack"):
            self.dispatcher.check(self.dispatcher.select("flash-run"))

    def test_missing_sdk_helper_cannot_fall_back_to_the_old_handler(self):
        (self.source / "jlink_support.py").unlink()
        with self.assertRaisesRegex(ActionError, "Restore the matching SDK tool pack"):
            self.dispatcher.check(self.dispatcher.select("flash-run"))

    def test_other_boards_and_log_still_select_project_handlers(self):
        self.check_local_handlers()

    def check_local_handlers(self):
        for board, name, provider in (("board/frdm-mcxn947-core0", "log", "jlink"),
                                      ("board/frdm-mcxn947-core0", "flash-run", "renode"),
                                      ("board/gd32e230c8", "flash-run", "jlink")):
            self.dispatcher.board["id"] = board
            action = self.dispatcher.select(name, provider)
            request = self.dispatcher.request(action, "check")
            self.assertEqual(self.dispatcher._provider_script(action["handler"], request, self.root),
                             self.project / action["handler"])


if __name__ == "__main__":
    unittest.main()
