import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from threading import Barrier
from time import sleep
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

import build_environment


class PipGuidanceTests(unittest.TestCase):
    def test_transport_error_on_either_pip_stream_precedes_missing_wheel(self):
        launch = subprocess.Popen
        for stream in ('stdout', 'stderr', None):
            with self.subTest(stream=stream):
                child = ('import sys\n'
                         'print("ERROR: No matching distribution found for kconfiglib", file=sys.stderr)\n'
                         + (f'print("There was a problem confirming the SSL certificate: 证书不受信任", '
                            f'file=sys.{stream})\n' if stream else '')
                         + 'sys.exit(1)')
                with redirect_stdout(StringIO()) as raw, redirect_stderr(StringIO()) as note, patch(
                        'build_environment.subprocess.Popen',
                        side_effect=lambda command, **options: launch([sys.executable, '-c', child], **options)):
                    with self.assertRaises(subprocess.CalledProcessError):
                        build_environment._install_dependencies(Path(sys.executable), None, True)
                self.assertIn('No matching distribution found', raw.getvalue())
                self.assertEqual('could not be reached over TLS' in note.getvalue(), stream is not None)
                self.assertEqual('No compatible distribution' in note.getvalue(), stream is None)


class SharedPythonEnvironmentTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="fly python env ")
        self.addCleanup(directory.cleanup)
        self.sdk = Path(directory.name)
        self.venv = self.sdk / ".venv"
        self.python = self.venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        self.current_ready = False
        self.sdk_supported = True
        self.has_pip = True
        self.installed = False
        self.install_failure = False
        self.install_missing_modules = False
        self.creations = []
        self.pip_repairs = []
        self.installations = []
        self.status = StringIO()
        patches = ExitStack()
        self.addCleanup(patches.close)
        patches.enter_context(patch.dict(os.environ, {"FLY_AUTO_SETUP_PY": "1"}))
        patches.enter_context(patch.object(build_environment.subprocess, "run", side_effect=self.run_command))

    def make_interpreter(self):
        self.python.parent.mkdir(parents=True, exist_ok=True)
        self.python.touch()

    def run_command(self, command, *, check=False, **kwargs):
        command = [arg for arg in command if arg != "-I"]
        code = 0
        if command[1:3] == ["-m", "venv"]:
            self.creations.append(Path(command[-1]))
            self.make_interpreter()
        elif command[1:4] == ["-m", "pip", "--version"]:
            code = int(not self.has_pip)
        elif command[1:4] == ["-m", "ensurepip", "--upgrade"]:
            self.pip_repairs.append(Path(command[0]))
            self.has_pip = True
        elif command[1:4] == ["-m", "pip", "install"]:
            self.installations.append((Path(command[0]), tuple(command[-2:])))
            # Let other callers see the interpreter while its packages are still missing.
            sleep(0.04)
            code = int(self.install_failure)
            self.installed = self.has_pip and not (code or self.install_missing_modules)
        elif "-c" in command:
            interpreter = Path(command[0])
            self.assertIn(interpreter, (self.python, Path(sys.executable)))
            if interpreter == self.python and not self.sdk_supported:
                code = 1
            elif "kconfiglib" in command[-1] and "requests" in command[-1]:
                ready = self.installed if interpreter == self.python else self.current_ready
                code = int(not ready)
        if code and check:
            raise subprocess.CalledProcessError(code, command)
        return subprocess.CompletedProcess(command, code)

    def prepare(self):
        return build_environment.prepare_python(self.sdk, output=self.status)

    def test_bootstrap_with_dependencies_still_creates_shared_environment(self):
        self.current_ready = True
        self.assertEqual(self.prepare(), self.python)
        self.assertEqual(self.creations, [self.venv])
        self.assertEqual(self.installations, [(self.python, ("kconfiglib", "requests"))])

    def test_parallel_first_use_installs_once(self):
        start = Barrier(2)

        def prepare_after_start(_):
            start.wait(timeout=5)
            return self.prepare()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(prepare_after_start, range(2))), [self.python, self.python])
        self.assertEqual(self.creations, [self.venv])
        self.assertEqual(self.installations, [(self.python, ("kconfiglib", "requests"))])

    def test_ready_sdk_interpreter_takes_precedence_over_bootstrap(self):
        self.current_ready = True
        self.make_interpreter()
        self.installed = True
        self.assertEqual(self.prepare(), self.python)
        self.assertFalse(self.creations or self.installations)

    def test_ready_sdk_environment_does_not_need_a_writable_cache(self):
        self.make_interpreter()
        self.installed = True
        with patch.object(build_environment, "file_lock", side_effect=PermissionError):
            self.assertEqual(self.prepare(), self.python)
        self.assertEqual(list(self.sdk.iterdir()), [self.venv])

    def test_current_sdk_interpreter_does_not_restart(self):
        self.current_ready = True
        self.make_interpreter()
        self.installed = True
        with patch.object(build_environment.sys, "executable", str(self.python)), \
                patch.object(build_environment.sys, "prefix", str(self.venv)):
            self.assertIsNone(self.prepare())
        self.assertFalse(self.creations or self.installations)

    def test_incomplete_install_retries_in_same_environment(self):
        self.install_failure = True
        with self.assertRaises(subprocess.CalledProcessError):
            self.prepare()
        self.install_failure = False
        self.assertEqual(self.prepare(), self.python)
        self.assertEqual(self.creations, [self.venv])
        self.assertEqual(self.installations, [(self.python, ("kconfiglib", "requests"))] * 2)

    def test_install_failure_can_use_prepared_bootstrap(self):
        self.current_ready = True
        self.install_failure = True
        diagnostics = StringIO()
        with redirect_stderr(diagnostics):
            self.assertIsNone(self.prepare())
        self.assertIn(f"Using {sys.executable}", diagnostics.getvalue())
        self.assertEqual(self.installations, [(self.python, ("kconfiglib", "requests"))])

    def test_unwritable_sdk_can_use_prepared_bootstrap(self):
        self.current_ready = True
        with patch.object(build_environment, "file_lock", side_effect=PermissionError), redirect_stderr(StringIO()):
            self.assertIsNone(self.prepare())
        self.assertFalse(self.creations or self.installations)

    def test_repairs_missing_pip_and_checks_imports_before_reusing_environment(self):
        self.make_interpreter()
        self.has_pip = False
        self.install_missing_modules = True
        with self.assertRaisesRegex(ValueError, "Could not load FLY Python dependencies"):
            self.prepare()

        self.install_missing_modules = False
        self.assertEqual(self.prepare(), self.python)
        self.assertEqual(self.prepare(), self.python)
        self.assertFalse(self.creations)
        self.assertEqual(self.pip_repairs, [self.python])
        self.assertEqual(self.installations, [(self.python, ("kconfiglib", "requests"))] * 2)

    def test_existing_sdk_interpreter_must_be_supported(self):
        self.make_interpreter()
        self.installed = True
        self.sdk_supported = False
        with self.assertRaisesRegex(ValueError, "needs Python 3.8 or later"):
            self.prepare()
        self.assertFalse(self.creations or self.installations)

    def test_auto_setup_disabled_can_use_ready_sdk_environment(self):
        self.make_interpreter()
        self.installed = True
        with patch.dict(os.environ, {"FLY_AUTO_SETUP_PY": "0"}):
            self.assertEqual(self.prepare(), self.python)
        self.assertEqual(list(self.sdk.iterdir()), [self.venv])
        self.assertFalse(self.creations or self.installations)

    def test_auto_setup_disabled_can_use_prepared_bootstrap_without_writes(self):
        self.current_ready = True
        with patch.dict(os.environ, {"FLY_AUTO_SETUP_PY": "0"}):
            self.assertIsNone(self.prepare())
        self.assertEqual(list(self.sdk.iterdir()), [])
        self.assertFalse(self.creations or self.installations)

    def test_auto_setup_disabled_reports_missing_dependencies_without_writes(self):
        with patch.dict(os.environ, {"FLY_AUTO_SETUP_PY": "0"}):
            with self.assertRaisesRegex(ValueError, "kconfiglib.*requests"):
                self.prepare()
        self.assertEqual(list(self.sdk.iterdir()), [])
        self.assertFalse(self.creations or self.installations)


class PythonProbeTests(unittest.TestCase):
    def test_sdk_dependencies_are_not_satisfied_by_modules_from_the_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            outside = Path(directory)
            sdk_venv = outside / "sdk-venv"
            subprocess.run([sys.executable, "-I", "-m", "venv", "--without-pip", str(sdk_venv)], check=True)
            python = sdk_venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            for module in build_environment.DEPENDENCIES:
                (outside / f"{module}.py").touch()
            with patch.dict(os.environ, {"PYTHONPATH": str(outside)}):
                self.assertFalse(build_environment._check_python(python, dependencies=True))
                self.assertTrue(build_environment._check_python(python, dependencies=True, isolated=False))


if __name__ == "__main__":
    unittest.main()
