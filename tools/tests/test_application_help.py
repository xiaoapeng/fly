"""Application help uses the commands available in the generated project."""

import os
from pathlib import Path
import subprocess
import sys
import unittest


SDK = Path(__file__).resolve().parents[2]
LAUNCHER = 'build.bat' if os.name == 'nt' else './build.sh'


class ApplicationHelpTests(unittest.TestCase):
    def help_output(self, script, *args):
        return subprocess.check_output(
            [sys.executable, '-B', SDK / script, *args, '--help'], text=True)

    def test_application_commands(self):
        output = self.help_output('tools/python/build.py')
        for command in ('setup', 'doctor', 'build', 'menuconfig', 'make-img', 'flash-run'):
            self.assertIn(command, output)
        self.assertIn(LAUNCHER, output)
        for internal in ('build.py', '--project-dir', 'PROJECT_DIR', 'prepare'):
            self.assertNotIn(internal, output)

    def test_subcommands(self):
        for command in ('build', 'make-img', 'flash-run'):
            with self.subTest(command=command):
                output = self.help_output('tools/python/build.py', command)
                self.assertIn(f'{LAUNCHER} {command}', output)
                self.assertNotIn('--project-dir', output)

    def test_launcher_commands(self):
        for command in ('setup', 'doctor'):
            with self.subTest(command=command):
                output = self.help_output('templates/scaffold/tools/python/setup_fly.py', '--build', command)
                self.assertIn(f'{LAUNCHER} {command}', output)
                self.assertNotIn('setup_fly.py', output)


if __name__ == '__main__':
    unittest.main()
