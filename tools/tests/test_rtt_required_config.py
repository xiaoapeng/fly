"""Check the SEGGER RTT menu and its settings in generated applications."""

import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

SDK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SDK / "tools/python"))

import project_new
sys.path.insert(0, str(SDK / "packages/mcuboot"))
import keygen
from build import BuildPaths, run_loadconfig
from template_packs import discover, from_registry


RTT_DEFAULTS = {
    "PACKAGE_SEGGER_RTT_UP_CHANNELS": "1",
    "PACKAGE_SEGGER_RTT_DOWN_CHANNELS": "1",
    "PACKAGE_SEGGER_RTT_UP_BUFFER_SIZE": "1024",
    "PACKAGE_SEGGER_RTT_DOWN_BUFFER_SIZE": "16",
}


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
        with patch.object(project_new, "sdk_lock", return_value=lock), patch.object(keygen, "prepare_project"):
            project_new.generate(SDK, self.project, "app", composition, selection, {}, copies, config)
        return BuildPaths(SDK, self.project)

    def test_required_rtt_is_hidden_and_defaults_to_enabled(self):
        paths = self.generate("support/mcuboot-shell")
        config = self.project / "defconfig"
        contents = config.read_text(encoding="utf-8")
        self.assertIn("CONFIG_PACKAGE_SEGGER_RTT=y\n", contents)
        config.write_text(contents.replace("CONFIG_PACKAGE_SEGGER_RTT=y\n", ""), encoding="utf-8")

        symbols = run_loadconfig(paths, config).syms
        rtt = symbols["PACKAGE_SEGGER_RTT"]
        self.assertEqual(rtt.str_value, "y")
        self.assertEqual(rtt.visibility, 0)
        for name, expected in dict(RTT_DEFAULTS, PACKAGE_SEGGER_RTT_DOWN_BUFFER_SIZE="256").items():
            with self.subTest(name=name):
                self.assertEqual(symbols[name].str_value, expected)
                self.assertEqual(symbols[name].visibility, 2)

    def test_mcuboot_receiver_is_optional_without_shell(self):
        paths = self.generate("support/mcuboot")
        config = self.project / "defconfig"
        symbols = run_loadconfig(paths, config).syms
        self.assertEqual(symbols["BOARD_BOOT"].str_value, "y")
        self.assertEqual(symbols["BOARD_UPDATE"].str_value, "n")
        self.assertEqual(symbols["PACKAGE_MCUBOOT_SHELL"].str_value, "n")
        with config.open("a", encoding="utf-8") as stream:
            stream.write("CONFIG_BOARD_UPDATE=y\n")
        symbols = run_loadconfig(paths, config).syms
        self.assertEqual(symbols["BOARD_UPDATE"].str_value, "y")
        self.assertEqual(symbols["PACKAGE_MCUBOOT_SHELL"].str_value, "n")

    def test_mcuboot_shell_requires_receiver_and_console(self):
        paths = self.generate("support/mcuboot-shell")
        symbols = run_loadconfig(paths, self.project / "defconfig").syms
        for name in ("BOARD_BOOT", "BOARD_UPDATE", "PACKAGE_MCUBOOT_SHELL", "PACKAGE_NSSHELL", "PACKAGE_NSSHELL_RTT"):
            with self.subTest(name=name):
                self.assertEqual(symbols[name].str_value, "y")
        self.assertEqual(symbols["PACKAGE_SEGGER_RTT_DOWN_BUFFER_SIZE"].str_value, "256")

    def test_required_rtt_accepts_application_channel_settings(self):
        paths = self.generate("support/mcuboot")
        config = self.project / "defconfig"
        overrides = {
            "PACKAGE_SEGGER_RTT_UP_CHANNELS": "3",
            "PACKAGE_SEGGER_RTT_DOWN_CHANNELS": "2",
            "PACKAGE_SEGGER_RTT_UP_BUFFER_SIZE": "1537",
            "PACKAGE_SEGGER_RTT_DOWN_BUFFER_SIZE": "37",
        }
        with config.open("a", encoding="utf-8") as stream:
            for name, value in overrides.items():
                stream.write(f"CONFIG_{name}={value}\n")

        symbols = run_loadconfig(paths, config).syms
        for name, expected in overrides.items():
            with self.subTest(name=name):
                self.assertEqual(symbols[name].str_value, expected)

    def test_optional_rtt_is_visible_and_can_be_disabled(self):
        paths = self.generate("support/mcuboot")
        config = self.project / "defconfig"
        rtt = run_loadconfig(paths, config).syms["PACKAGE_SEGGER_RTT"]
        self.assertEqual(rtt.str_value, "y")
        self.assertIn(0, rtt.assignable)

        contents = config.read_text(encoding="utf-8")
        config.write_text(contents.replace("CONFIG_PACKAGE_SEGGER_RTT=y\n", "# CONFIG_PACKAGE_SEGGER_RTT is not set\n"),
                          encoding="utf-8")
        symbols = run_loadconfig(paths, config).syms
        self.assertEqual(symbols["PACKAGE_SEGGER_RTT"].str_value, "n")
        for name in RTT_DEFAULTS:
            with self.subTest(name=name):
                self.assertEqual(symbols[name].visibility, 0)
