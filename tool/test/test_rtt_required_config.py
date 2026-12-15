"""Check that template requirements constrain the SEGGER RTT menu option."""

import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

SDK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SDK / "tool/python"))

import project_new
from build import BuildPaths, run_loadconfig
from template_packs import discover, from_registry


class RttRequiredConfigTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = discover(SDK / "templates")

    def setUp(self):
        workspace = TemporaryDirectory(prefix="fly rtt config ")
        self.addCleanup(workspace.cleanup)
        self.project = Path(workspace.name).resolve() / "app"
        environment = patch.dict(os.environ, FLY_SDK_DIR=SDK.as_posix())
        environment.start()
        self.addCleanup(environment.stop)

    def generate(self, *features):
        selection = ["board/frdm-mcxn947-core0", "app/baremetal-nanosig", "tool/jlink", *features]
        composition = from_registry(self.registry, selection, {})
        copies, config = project_new.project_inputs(SDK / "templates/scaffold", composition)
        lock = {"url": "https://example.invalid/sdk.git", "commit": "0" * 40}
        with patch.object(project_new, "sdk_lock", return_value=lock), patch.object(project_new, "prepare_mcuboot_keys"):
            project_new.generate(SDK, self.project, "app", composition, selection, {}, copies, config)
        return BuildPaths(SDK, self.project)

    def test_required_rtt_is_hidden_and_defaults_to_enabled(self):
        paths = self.generate("support/mcuboot")
        config = self.project / "defconfig"
        contents = config.read_text(encoding="utf-8")
        self.assertIn("CONFIG_PACKAGE_SEGGER_RTT=y\n", contents)
        config.write_text(contents.replace("CONFIG_PACKAGE_SEGGER_RTT=y\n", ""), encoding="utf-8")

        rtt = run_loadconfig(paths, config).syms["PACKAGE_SEGGER_RTT"]
        self.assertEqual(rtt.str_value, "y")
        self.assertEqual(rtt.visibility, 0)

    def test_optional_rtt_is_visible_and_can_be_disabled(self):
        paths = self.generate()
        config = self.project / "defconfig"
        rtt = run_loadconfig(paths, config).syms["PACKAGE_SEGGER_RTT"]
        self.assertEqual(rtt.str_value, "y")
        self.assertIn(0, rtt.assignable)

        contents = config.read_text(encoding="utf-8")
        config.write_text(contents.replace("CONFIG_PACKAGE_SEGGER_RTT=y\n", "# CONFIG_PACKAGE_SEGGER_RTT is not set\n"),
                          encoding="utf-8")
        rtt = run_loadconfig(paths, config).syms["PACKAGE_SEGGER_RTT"]
        self.assertEqual(rtt.str_value, "n")
