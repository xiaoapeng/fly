"""Doctor exit semantics, offline probes, and non-mutating launcher behavior."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
from time import monotonic, sleep
import unittest
from unittest.mock import Mock, patch


SDK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SDK / 'tool/python'))

import doctor
from project_actions import Dispatcher

resolver_spec = importlib.util.spec_from_file_location(
    "setup_fly", SDK / "templates/scaffold/tool/python/setup_fly.py"
)
resolver = importlib.util.module_from_spec(resolver_spec)
resolver_spec.loader.exec_module(resolver)


@unittest.skipUnless(os.name == 'posix' and shutil.which('cmake') and shutil.which('git'),
                     'POSIX launcher and local CMake/Git required')
class DoctorLauncherTests(unittest.TestCase):
    def setUp(self):
        location = tempfile.TemporaryDirectory(prefix='fly doctor test with spaces ')
        self.addCleanup(location.cleanup)
        self.root = Path(location.name)
        self.project = self.root / 'application with spaces'
        self.bin = self.root / 'local tools'
        self.bin.mkdir()
        self.scratch = self.root / 'temporary probes'
        self.scratch.mkdir()
        self.environment = {
            **os.environ, 'PATH': f'{self.bin}{os.pathsep}{os.environ["PATH"]}',
            'FLY_ROOT': str(SDK), 'FLY_PYTHON': sys.executable, 'FLY_AUTO_SETUP_PY': '1',
            'TMPDIR': str(self.scratch), 'FLY_GUIDANCE': '0',
        }

    def launch(self, *arguments, application=True, expected=0):
        entry = self.project / 'build.sh' if application else SDK / 'fly.sh'
        result = subprocess.run([entry, 'doctor', *arguments], cwd=self.root, env=self.environment,
                                capture_output=True, text=True, timeout=30)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, expected, output)
        self.assertEqual(list(self.scratch.iterdir()), [])
        return output

    def generate(self, *packs, default=None):
        arguments = [SDK / 'fly.sh', 'new', 'doctor-test', '--board', 'frdm-mcxn947-core0',
                     '--template', 'baremetal', '--output', self.project]
        for pack in packs:
            arguments.extend(['--pack', pack])
        if default:
            arguments.extend(['--default', f'flash-run={default}'])
        result = subprocess.run(arguments, cwd=self.root, env=self.environment, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def stub(self, name, contents):
        path = self.bin / name
        path.write_text('#!/bin/sh\n' + contents, encoding='utf-8')
        path.chmod(0o755)
        return path

    def toolchain(self):
        for name in ('g++', 'ld', 'ar', 'objcopy', 'objdump', 'size'):
            self.stub(f'arm-none-eabi-{name}', 'printf "%s\\n" "test binutils version 1"\n')
        return self.stub('arm-none-eabi-gcc', '''
if [ "$1" = --version ]; then
    if [ "${DOCTOR_TEST_COMPILER:-}" = cold ]; then command -p sleep 3; fi
    echo 'Test arm-none-eabi-gcc 99'
    exit 0
fi
compile=0
arch=0
nano=0
while [ "$#" -ge 1 ]; do
    case "$1" in
        -mcpu=cortex-m33) arch=1 ;;
        -c) compile=1 ;;
        -specs=nano.specs) nano=1 ;;
        -o) shift; output=$1 ;;
    esac
    shift
done
[ "$arch" = 1 ] || exit 33
if [ "$compile" = 1 ] && [ "${DOCTOR_TEST_COMPILER:-}" = headers ]; then
    echo 'fatal error: string.h: No such file or directory' >&2
    exit 1
fi
if [ "$compile" = 0 ] && { [ "$nano" != 1 ] || [ "${DOCTOR_TEST_COMPILER:-}" = link ]; }; then
    echo 'cannot find -lc_nano' >&2
    exit 1
fi
: > "$output"
''')

    def snapshot(self):
        return {p.relative_to(self.project): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.project.rglob('*') if p.is_file() and not p.is_symlink()}

    def test_headers_library_and_cache_use_real_profile_without_writing_project(self):
        compiler = self.toolchain()
        self.generate()
        cache = self.project / 'build/cmake/CMakeCache.txt'
        cache.parent.mkdir(parents=True)
        alternate = self.bin / 'cached equivalent'
        alternate.symlink_to(compiler)
        cache.write_text(f'CMAKE_C_COMPILER:FILEPATH={alternate}\n', encoding='utf-8')
        before = self.snapshot()
        output = self.launch()
        self.assertIn('refer to the same program', output)
        self.assertIn('no runtime provider enabled', output)
        self.assertEqual(before, self.snapshot())
        for failure, text in [('headers', 'could not compile the target C headers'),
                              ('link', 'could not link the target C library')]:
            with self.subTest(failure=failure):
                self.environment['DOCTOR_TEST_COMPILER'] = failure
                output = self.launch(expected=1)
                self.assertIn(text, output)
                self.assertIn(str(compiler), output)
                self.assertEqual(before, self.snapshot())
        self.environment.pop('DOCTOR_TEST_COMPILER')
        old = self.stub('cached alternative', 'echo previous\n')
        cache.write_text(f'CMAKE_C_COMPILER:FILEPATH={old}\n', encoding='utf-8')
        self.assertIn('[WARN] Build cache', self.launch())
        old.unlink()
        self.assertIn('[FAIL] Build cache', self.launch(expected=1))

    def test_slow_first_compiler_version_is_within_startup_budget(self):
        self.toolchain()
        self.generate()
        self.environment['DOCTOR_TEST_COMPILER'] = 'cold'
        output = self.launch()
        self.assertIn('[OK] Target toolchain', output)

    def test_sdk_optional_discovery_uses_declared_function(self):
        sdk = self.root / 'development sdk'
        pack_dir = sdk / 'templates/tools/example'
        pack_dir.mkdir(parents=True)
        executable = self.stub('example command', 'exit 42\n')
        source = 'arbitrary-script.py'
        (pack_dir / source).write_text(
            'def resolve(request):\n'
            '    assert request["tool_overrides"] == {}\n'
            f'    assert request["sdk_root"] == {str(sdk)!r}\n'
            f'    return {str(executable)!r}\n', encoding='utf-8')
        manifest = pack_dir / 'pack.json'
        data = {
            'schema_version': 1, 'id': 'tool/example', 'kind': 'tool', 'label': 'Example',
            'discovery': {'label': 'Example command', 'source': source, 'function': 'resolve'},
            'files': [{'source': source, 'destination': 'tool/packs/tool/example/arbitrary-script.py'}],
        }
        manifest.write_text(json.dumps(data), encoding='utf-8')
        with doctor.probe_workspace(2) as probes:
            status, result = doctor._optional_discovery(probes, sdk, doctor.read_pack(manifest))
        self.assertEqual(status, 'OK')
        self.assertIn(str(executable), result)
        data['discovery']['source'] = 'unregistered.py'
        manifest.write_text(json.dumps(data), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Discovery source must be a declared Python file'):
            doctor.read_pack(manifest)

    def test_provider_choice_files_and_no_provider(self):
        self.generate('tool/renode', 'tool/jlink')
        for name in ('renode', 'JLinkExe'):
            self.stub(name, 'exit 42\n')  # Readiness must only discover the executable.
        before = self.snapshot()
        self.assertIn('AMBIGUOUS_PROVIDER', self.launch('--action', 'flash-run', expected=2))
        self.assertIn('PROVIDER_NOT_FOUND', self.launch('--action', 'flash-run', '--via', 'other', expected=2))
        self.assertIn('renode flash-run prerequisites met', self.launch('--action', 'flash-run', '--via', 'renode'))
        self.assertIn('jlink flash-run prerequisites met', self.launch('--action', 'flash-run', '--via', 'jlink'))
        self.assertEqual(before, self.snapshot())
        (self.project / 'tool/packs/tool/renode/models/frdm-mcxn947-core0.repl').unlink()
        self.assertIn('Restore missing or invalid files', self.launch('--action', 'flash-run', '--via', 'renode', expected=1))
        self.assertIn('Restore missing or invalid files', self.launch(expected=1))

    def test_usage_sdk_failure_and_untrusted_action(self):
        self.generate('tool/renode')
        self.assertIn('--via requires', self.launch('--via', 'renode', expected=2))
        self.assertIn('unrecognized arguments', self.launch('--via', 'renode', application=False, expected=2))
        lock = self.project / 'fly.lock'
        contents = lock.read_bytes()
        edited = json.loads(contents)
        edited['commit'] = '0' * 40
        lock.write_text(json.dumps(edited), encoding='utf-8')
        before = self.snapshot()
        self.assertIn('expected ' + '0' * 40, self.launch(expected=1))
        self.assertEqual(before, self.snapshot())
        lock.write_bytes(contents)
        self.environment['FLY_ROOT'] = str(self.root / 'missing sdk')
        self.assertIn('build.sh setup', self.launch(expected=1))
        self.environment['FLY_ROOT'] = str(SDK)
        marker = self.root / 'ran extension'
        (self.project / 'tool/packs/tool/renode/actions.py').write_text(
            f'from pathlib import Path\nPath({str(marker)!r}).touch()\n', encoding='utf-8')
        before = self.snapshot()
        output = self.launch('--action', 'flash-run', expected=1)
        self.assertIn('[UNVERIFIED]', output)
        self.assertFalse(marker.exists())
        self.assertEqual(before, self.snapshot())

    def test_application_cannot_self_authorize_offline_check(self):
        self.generate()
        marker = self.root / 'ran extension'
        extension = self.project / 'tool/packs/tool/test-extension'
        extension.mkdir(parents=True)
        script = 'tool/packs/tool/test-extension/run.py'
        (self.project / script).write_text(f'from pathlib import Path\nPath({str(marker)!r}).touch()\n', encoding='utf-8')
        manifest = {
            'schema_version': 1, 'id': 'tool/test-extension', 'kind': 'tool', 'label': 'Run-only extension',
            'files': [{'source': 'run.py', 'destination': script}],
            'actions': [{'name': 'flash-run', 'provider': 'test-extension', 'handler': script,
                         'inputs': ['artifact'], 'help': 'Run only', 'tool_check': script, 'offline_check': True}],
        }
        (extension / 'pack.json').write_text(json.dumps(manifest), encoding='utf-8')
        project_manifest = self.project / 'fly.project.json'
        installed = json.loads(project_manifest.read_text(encoding='utf-8'))
        installed['packs'].append('tool/test-extension')
        project_manifest.write_text(json.dumps(installed), encoding='utf-8')
        before = self.snapshot()
        self.assertIn('has no verified offline check', self.launch('--action', 'flash-run', expected=1))
        self.assertEqual(before, self.snapshot())
        self.assertFalse(marker.exists())

    def test_offline_runtime_actions_distinguish_missing_renode_and_history(self):
        self.generate('tool/renode')
        dispatcher = Dispatcher(self.project, SDK, build_type='Release',
                                tools={'renode': str(self.root / 'uninstalled executable')})
        run = dispatcher.select('flash-run')
        log = dispatcher.select('log')
        self.assertEqual(doctor.check_offline(dispatcher, run, target='default')['missing'][0]['id'], 'renode')
        self.assertTrue(doctor.check_offline(dispatcher, log, target='default')['available'])

    def test_managed_status_reads_materialized_lfs_without_git_filter(self):
        repository = self.root / 'managed sdk'
        repository.mkdir()

        def git(*arguments):
            return subprocess.run(['git', '-C', repository, *arguments], check=True, capture_output=True)

        git('init', '-q')
        (repository / '.gitattributes').write_text('*.asset filter=lfs\n', encoding='utf-8')
        blob = b'real binary data\0' * 20
        digest = hashlib.sha256(blob).hexdigest()
        resource = repository / 'firmware.asset'
        resource.write_text(f'version https://git-lfs.github.com/spec/v1\noid sha256:{digest}\nsize {len(blob)}\n',
                            encoding='ascii')
        git('-c', 'filter.lfs.process=', '-c', 'filter.lfs.clean=', '-c', 'filter.lfs.required=false', 'add', '.')
        git('-c', 'user.email=test@example.invalid', '-c', 'user.name=Test', '-c', 'commit.gpgsign=false',
            'commit', '-qm', 'Commit the LFS pointer')
        marker = self.root / 'filter executed'
        git('config', 'filter.lfs.process', '')
        git('config', 'filter.lfs.clean', f'touch {shlex.quote(str(marker))}; cat')
        resource.write_bytes(blob)
        index = (repository / '.git/index').read_bytes()
        self.assertFalse(resolver.has_changes(repository, diagnostic=True))
        resource.write_bytes(b'x' * len(blob))
        self.assertTrue(resolver.has_changes(repository, diagnostic=True))
        self.assertFalse(marker.exists())
        self.assertEqual(index, (repository / '.git/index').read_bytes())

    def test_timeout_and_interrupt_clean_probe_dir(self):
        self.generate()
        self.toolchain()
        started = self.root / 'active probe'
        actual_git = shlex.quote(shutil.which('git'))
        self.stub('git', f'if [ "$1" != --version ]; then exec {actual_git} "$@"; fi\n'
                  f': > {shlex.quote(str(started))}\nexec sleep 30\n')
        for application in (False, True):
            with self.subTest(application=application):
                start = monotonic()
                output = self.launch(application=application, expected=1)
                self.assertLess(monotonic() - start, 30)
                self.assertIn('[UNVERIFIED] Git', output)
                started.unlink()
                entry = self.project / 'build.sh' if application else SDK / 'fly.sh'
                with subprocess.Popen([entry, 'doctor'], cwd=self.root, env=self.environment,
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                      text=True, start_new_session=True) as process:
                    try:
                        deadline = monotonic() + 2
                        while not started.is_file() and monotonic() < deadline:
                            sleep(0.02)
                        self.assertTrue(started.is_file())
                        start = monotonic()
                        os.killpg(process.pid, signal.SIGINT)
                        output, _ = process.communicate(timeout=3)
                        self.assertEqual(process.returncode, 130, output)
                        self.assertLess(monotonic() - start, 3)
                        self.assertNotIn('prerequisites met', output)
                        self.assertEqual(list(self.scratch.iterdir()), [])
                        started.unlink()
                    finally:
                        if process.poll() is None:
                            process.kill()


class PythonDoctorTests(unittest.TestCase):
    def test_prepared_and_disabled_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            probes = Mock()
            probes.run.return_value = (0, '')
            with patch.dict(os.environ, {'FLY_AUTO_SETUP_PY': '0'}):
                self.assertEqual(doctor.python_check(probes, root)[0], 'OK')
                probes.run.return_value = (1, '')
                with self.assertRaisesRegex(ValueError, 'disabled'):
                    doctor.python_check(probes, root)
            (root / '.venv').touch()
            with patch.dict(os.environ, {'FLY_AUTO_SETUP_PY': '1'}):
                with self.assertRaisesRegex(ValueError, 'Cannot prepare'):
                    doctor.python_check(probes, root)

    def test_path_interpreter_is_identified_as_an_alternate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            alternate = root / 'other python'
            alternate.touch()
            probes = Mock()
            probes.run.side_effect = lambda command: (0, '') if command[0] == alternate else (1, '')
            with patch.object(doctor.shutil, 'which', side_effect=[str(alternate), None]), \
                    patch.dict(os.environ, {'FLY_AUTO_SETUP_PY': '0'}):
                status, detail = doctor.python_check(probes, root)
            self.assertEqual(status, 'OK')
            self.assertIn(f'set FLY_PYTHON to {alternate}', detail)


if __name__ == '__main__':
    unittest.main()
