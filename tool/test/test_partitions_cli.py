"""Preview Flash placement from a fresh application without building firmware."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


TOOLS = Path(__file__).resolve().parents[1] / "python"


class PartitionCommandTests(unittest.TestCase):
    def test_preview_uses_current_application_file_without_configuring(self):
        with TemporaryDirectory(prefix="fly partition preview ") as root:
            app = Path(root) / "sample"
            env = dict(os.environ, FLY_AUTO_SETUP_PY="0")
            subprocess.run([sys.executable, "-B", TOOLS / "project_new.py", "new", app.name,
                            "--board", "frdm-mcxn947-core0", "--template", "baremetal", "--output", app],
                           cwd=root, env=env, check=True, capture_output=True, timeout=30)
            config = app / "partitions.json"
            self.assertTrue(config.is_file())
            for capacity, valid in (("64K", True), ("1K", False)):
                with self.subTest(capacity=capacity):
                    config.write_text(json.dumps({"storage": [{"name": "params", "size": capacity}]}), encoding="utf-8")
                    result = subprocess.run([sys.executable, "-B", TOOLS / "build.py", "--project-dir",
                                             app, "partitions"], cwd=root, env=env,
                                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
                    self.assertEqual(result.returncode == 0, valid, result.stdout)
                    self.assertIn(b"storage.params", result.stdout)
                    self.assertIn(b"0x001f0000" if valid else b"8192", result.stdout)
                    self.assertNotIn(b"Traceback", result.stdout)
                    self.assertFalse((app / "build").exists())
