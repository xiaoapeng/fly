"""Doctor exit semantics, offline probes, and non-mutating launcher behavior."""

from contextlib import redirect_stdout
import hashlib
import importlib.util
from io import StringIO
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
from time import monotonic, sleep
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

SDK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SDK / 'tools/python'))
sys.path.insert(0, str(SDK / 'tools/tests'))

import check_standalone_projects as standalone
import doctor
from project_actions import Dispatcher

resolver_spec = importlib.util.spec_from_file_location(
    "setup_fly", SDK / "templates/scaffold/tools/python/setup_fly.py"
)
resolver = importlib.util.module_from_spec(resolver_spec)
resolver_spec.loader.exec_module(resolver)


class HostDoctorRegressionTests(unittest.TestCase):
    def test_cmake_version_timeout_preserves_host_build_and_startup_results(self):
        location = tempfile.TemporaryDirectory()
        self.addCleanup(location.cleanup)
        project = Path(location.name)
        (project / 'app').mkdir()
        error = '[UNVERIFIED] CMake: cmake did not respond before its probe deadline'
        executable = project / ('build/cmake/fly_app.exe' if os.name == 'nt' else 'build/cmake/fly_app')
        for build_failed in (False, True):
            with self.subTest(build_failed=build_failed):
                results = [
                    (0, 'Check prerequisites offline'),
                    (0, 'Check prerequisites offline'),
                    (1, error),
                    (2 if build_failed else 0, 'test build output'),
                ]
                if not build_failed:
                    (project / 'app/main.c').write_text('puts("boot ok");', encoding='utf-8')
                    results.extend([(0, 'boot ok\n'), (0, 'test rebuild output'), (0, 'edited app/main.c\n')])
                completed = [subprocess.CompletedProcess([], status, text) for status, text in results]
                output = StringIO()
                with patch.object(standalone.subprocess, 'run', side_effect=completed) as run, \
                        patch.object(standalone, 'check_build_outputs'), redirect_stdout(output):
                    failures = standalone.check_host_project(SDK, project, 'baremetal', 'Debug')
                self.assertIn(error, output.getvalue())
                self.assertIn(f'{project.name}: native doctor', failures)
                if build_failed:
                    self.assertIn(f'{project.name}: Debug compile and link', failures)
                    self.assertIn('native executable startup SKIP (build failed)', output.getvalue())
                    self.assertEqual(run.call_count, 4)
                else:
                    self.assertIn('Debug compile and link PASS', output.getvalue())
                    self.assertIn('native executable startup PASS', output.getvalue())
                    self.assertIn('incremental app/main.c edit PASS', output.getvalue())
                    self.assertEqual(run.call_args.args[0], [str(executable)])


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

    def generate(self, *packs, default=None, board='frdm-mcxn947-core0'):
        arguments = [SDK / 'fly.sh', 'new', 'doctor-test', '--board', board,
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
        compiler_command = shlex.quote(str(compiler))
        old = self.stub('cached alternative', f'unset DOCTOR_TEST_COMPILER\nexec {compiler_command} "$@"\n')
        cache.write_text(f'CMAKE_C_COMPILER:FILEPATH={old}\n', encoding='utf-8')
        self.assertIn('[WARN] Build cache', self.launch())
        self.environment['DOCTOR_TEST_COMPILER'] = 'headers'
        self.assertIn('[OK] Target toolchain', self.launch())
        self.environment.pop('DOCTOR_TEST_COMPILER')
        old = self.stub('cached alternative', f'DOCTOR_TEST_COMPILER=link exec {compiler_command} "$@"\n')
        before = self.snapshot()
        status = self.launch(expected=1)
        self.assertIn(str(old), status)
        self.assertIn('could not link the target C library', status)
        self.assertEqual(before, self.snapshot())
        old.unlink()
        self.assertIn('cached compiler', self.launch(expected=1))

    def test_slow_first_compiler_version_is_within_startup_budget(self):
        self.toolchain()
        self.generate()
        self.environment['DOCTOR_TEST_COMPILER'] = 'cold'
        output = self.launch()
        self.assertIn('[OK] Target toolchain', output)

    def test_slow_cmake_version_is_within_startup_budget(self):
        self.toolchain()
        self.generate()
        cmake = shlex.quote(shutil.which('cmake'))
        stub = self.stub('cmake', f'if [ "$1" = --version ]; then command -p sleep 3; fi\nexec {cmake} "$@"\n')
        output = self.launch()
        self.assertIn('[OK] CMake: cmake version ', output)
        self.assertIn(f'at {stub} (', output)
        self.assertIn('[OK] Target toolchain', output)

    def test_cmake_version_timeout_respects_remaining_budget(self):
        stub = self.stub('cmake', 'exec sleep 30\n')
        with patch.object(doctor.shutil, 'which', return_value=str(stub)):
            started = monotonic()
            with doctor.probe_workspace(0.5) as probes:
                with self.assertRaisesRegex(doctor.ProbeTimeout, r'cmake did not respond .* checking version'):
                    doctor.cmake_check(probes)
            self.assertLess(monotonic() - started, 3)

    def test_unknown_cached_compiler_flags_make_readiness_unverified(self):
        self.toolchain()
        self.generate()
        cache = self.project / 'build/cmake/CMakeCache.txt'
        cache.parent.mkdir(parents=True)
        for entry in ('CMAKE_C_FLAGS:STRING=-nostdinc', 'CMAKE_C_COMPILER_ARG1:STRING=--custom',
                      'CMAKE_SYSROOT:PATH=/custom-sysroot'):
            with self.subTest(entry=entry):
                cache.write_text(entry + '\n', encoding='utf-8')
                before = self.snapshot()
                output = self.launch(expected=1)
                self.assertIn('[UNVERIFIED] Target toolchain', output)
                self.assertIn(entry.split(':', 1)[0], output)
                self.assertEqual(before, self.snapshot())

    @unittest.skipUnless(platform.system() == 'Darwin' and platform.machine() == 'arm64',
                         'native macOS Arm64 compiler required')
    def test_macos_probe_checks_requested_abi(self):
        self.generate(board='host-macos-arm64')
        self.environment['CFLAGS'] = '-O2 -pipe -arch arm64'
        self.assertIn('[OK] Target toolchain', self.launch())
        self.environment['CFLAGS'] = '-Wall -Wextra'
        self.environment['CMAKE_OSX_ARCHITECTURES'] = 'arm64'
        self.assertIn('[OK] Target toolchain', self.launch())
        self.environment['CMAKE_OSX_ARCHITECTURES'] = 'x86_64'
        output = self.launch(expected=1)
        self.assertIn('[FAIL] Target toolchain', output)
        self.assertIn('arm64-macos requires arm64. CMAKE_OSX_ARCHITECTURES requests x86_64.', output)
        cache = self.project / 'build/cmake/CMakeCache.txt'
        cache.parent.mkdir(parents=True)
        cache.write_text('CMAKE_OSX_ARCHITECTURES:STRING=arm64\n', encoding='utf-8')
        self.assertIn('[OK] Target toolchain', self.launch())

    def test_unaudited_architecture_cmake_is_never_invoked(self):
        sdk = self.root / 'sdk with unaudited architecture'
        directory = sdk / 'arch/extension'
        directory.mkdir(parents=True)
        marker = self.root / 'ran extension CMake'
        (directory / 'gcc-config.cmake').write_text(f'file(WRITE "{marker.as_posix()}" "ran")\n', encoding='utf-8')
        approved = sdk / 'tools/python/doctor-audited-architectures.json'
        approved.parent.mkdir(parents=True)
        approved.write_text(json.dumps({'extension': {'path': 'another-path', 'toolchain': 'gcc-arm-none-eabi'}}),
                            encoding='utf-8')
        architecture = SimpleNamespace(id='extension', relative_path='extension', toolchain='gcc-arm-none-eabi',
                                       directory=directory)
        probes = Mock()
        with self.assertRaisesRegex(doctor.ProbeTimeout, 'no audited offline CMake toolchain probe'):
            doctor.toolchain_config(probes, sdk, architecture)
        probes.run.assert_not_called()
        self.assertFalse(marker.exists())

    def test_sdk_optional_discovery_reads_candidate_files_without_running_code(self):
        pack_dir = self.root / 'templates/tools/example'
        pack_dir.mkdir(parents=True)
        marker = self.root / 'ran discovery code'
        bundled = pack_dir / 'tool.exe'
        bundled.write_text('version https://git-lfs.github.com/spec/v1\noid sha256:1212\nsize 123\n',
                           encoding='ascii')
        bundled.chmod(0o755)
        source = pack_dir / 'arbitrary.py'
        source.write_text(f'from pathlib import Path\nPath({str(marker)!r}).touch()\n', encoding='utf-8')
        manifest = pack_dir / 'pack.json'
        data = {
            'schema_version': 1, 'id': 'tool/example', 'kind': 'tool', 'label': 'Example',
            'discovery': {'label': 'Example', 'candidates': [{'root': 'pack', 'path': bundled.name}]},
            'files': [{'source': source.name, 'destination': 'tools/packs/tool/example/arbitrary.py'}],
        }
        manifest.write_text(json.dumps(data), encoding='utf-8')
        pack = doctor.read_pack(manifest)
        self.assertEqual(doctor._optional_discovery(pack)[0], 'INFO')
        bundled.write_text(f'#!/bin/sh\n: > {shlex.quote(str(marker))}\n', encoding='utf-8')
        self.assertEqual(doctor._optional_discovery(pack), ('OK', f'executable found at {bundled.resolve()}'))
        self.assertFalse(marker.exists())
        data['discovery'] = {'label': 'Example', 'source': source.name, 'function': 'probe'}
        manifest.write_text(json.dumps(data), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'discovery missing fields'):
            doctor.read_pack(manifest)

    def test_edited_provider_helper_is_not_used_or_reported_ready(self):
        self.generate('tool/jlink')
        self.stub('JLinkExe', 'exit 42\n')
        self.assertIn('jlink flash-run prerequisites met', self.launch('--action', 'flash-run'))
        helper = self.project / 'tools/packs/tool/jlink/jlink_support.py'
        script = helper.read_text(encoding='utf-8')
        helper.write_bytes(script.replace('\n', '\r\n').encode('utf-8'))
        self.assertIn('jlink flash-run prerequisites met', self.launch('--action', 'flash-run'))
        marker = self.root / 'ran provider helper'
        helper.write_text(script + f'\nPath({str(marker)!r}).touch()\n', encoding='utf-8')
        before = self.snapshot()
        self.assertIn('[UNVERIFIED] flash-run/jlink', self.launch('--action', 'flash-run', expected=1))
        self.assertFalse(marker.exists())
        self.assertEqual(before, self.snapshot())
        helper.unlink()
        self.assertIn('Installed file is missing', self.launch('--action', 'flash-run', expected=1))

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
        (self.project / 'tools/packs/tool/renode/models/frdm-mcxn947-core0.repl').unlink()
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
        (self.project / 'tools/packs/tool/renode/actions.py').write_text(
            f'from pathlib import Path\nPath({str(marker)!r}).touch()\n', encoding='utf-8')
        before = self.snapshot()
        output = self.launch('--action', 'flash-run', expected=1)
        self.assertIn('[UNVERIFIED]', output)
        self.assertFalse(marker.exists())
        self.assertEqual(before, self.snapshot())

    def test_application_cannot_self_authorize_offline_check(self):
        self.generate()
        marker = self.root / 'ran extension'
        extension = self.project / 'tools/packs/tool/test-extension'
        extension.mkdir(parents=True)
        script = 'tools/packs/tool/test-extension/run.py'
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
        sdk = self.root / 'sdk with an unaudited tool'
        shutil.copytree(extension, sdk / 'templates/tools/test-extension')
        dispatcher = Dispatcher(self.project, sdk, build_type='Release')
        self.assertIsNone(doctor.check_offline(dispatcher, dispatcher.select('flash-run'), target='default'))
        self.assertEqual(before, self.snapshot())
        self.assertFalse(marker.exists())

    def test_malformed_audit_registry_cannot_run_provider(self):
        self.generate('tool/renode')
        sdk = self.root / 'sdk with invalid audit data'
        registry = sdk / 'tools/python/doctor-audited-packs.json'
        registry.parent.mkdir(parents=True)
        dispatcher = Dispatcher(self.project, sdk, build_type='Release')
        action = dispatcher.select('flash-run')
        for invalid in ('null', '"tool/renode"', '["app/custom"]'):
            with self.subTest(invalid=invalid):
                registry.write_text(invalid, encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'Invalid audit registry'):
                    doctor.check_offline(dispatcher, action, target='default')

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

    def test_interrupt_during_python_version_reaps_the_wrapper_child(self):
        marker = self.root / 'wrapper PID'
        wrapper = self.stub('slow python startup', f'printf "%s\\n" "$$" > {shlex.quote(str(marker))}\n/bin/sleep 120\n')
        # Reproduce a cold SDK startup with no Python or process-listing
        # utilities in the caller's PATH.
        for name in ('sh', 'dirname'):
            (self.bin / name).symlink_to(shutil.which(name))
        self.environment.update(FLY_PYTHON=str(wrapper), PATH=str(self.bin))

        def group_members(group):
            table = subprocess.check_output(['ps', '-axo', 'pid=,ppid=,pgid=,state=,command='], text=True)
            return [row for line in table.splitlines() if len(row := line.split(None, 4)) == 5
                    and int(row[2]) == group and not row[3].startswith('Z')]

        with subprocess.Popen([SDK / 'fly.sh', 'doctor'], cwd=self.root, env=self.environment,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, start_new_session=True) as process:
            try:
                deadline = monotonic() + 1
                children = []
                while monotonic() < deadline:
                    if marker.is_file():
                        wrapper_pid = marker.read_text(encoding='ascii').strip()
                        children = [row for row in group_members(process.pid)
                                    if row[1] == wrapper_pid and row[4] == '/bin/sleep 120']
                        if children:
                            break
                    sleep(0.02)
                self.assertTrue(children, 'expected a live foreground sleep before SIGINT')
                start = monotonic()
                os.killpg(process.pid, signal.SIGINT)
                output, _ = process.communicate(timeout=3)
                self.assertEqual(process.returncode, 130, output)
                self.assertLess(monotonic() - start, 3)
                self.assertNotIn('prerequisites met', output)
                sleep(max(0, 3.15 - (monotonic() - start)))
                self.assertEqual(group_members(process.pid), [])
                self.assertEqual(list(self.scratch.iterdir()), [])
            finally:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass


class PythonDoctorTests(unittest.TestCase):
    def test_cflags_initialize_only_a_missing_cmake_cache_value(self):
        architecture = SimpleNamespace(host_system=None)
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory)
            with patch.dict(os.environ, {'CFLAGS': '-g -O2 -Wall -Wextra'}):
                self.assertEqual(doctor._compiler_flags(cache, architecture), ['-g', '-O2', '-Wall', '-Wextra'])
                (cache / 'CMakeCache.txt').write_text('CMAKE_C_FLAGS:STRING=\n', encoding='utf-8')
                self.assertEqual(doctor._compiler_flags(cache, architecture), [])
            (cache / 'CMakeCache.txt').unlink()
            for flags in ('-nostdinc', '-Werror -Wframe-larger-than=16'):
                with self.subTest(flags=flags), patch.dict(os.environ, {'CFLAGS': flags}):
                    with self.assertRaisesRegex(doctor.ProbeTimeout, 'compiler flags in CFLAGS'):
                        doctor._compiler_flags(cache, architecture)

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
            with patch.object(doctor.shutil, 'which', return_value=str(alternate)), \
                    patch.dict(os.environ, {'FLY_AUTO_SETUP_PY': '0'}):
                with self.assertRaisesRegex(ValueError, 'Set FLY_PYTHON'):
                    doctor.python_check(probes, root)
                self.assertEqual(doctor.python_check(probes, root, build_python=alternate)[0], 'OK')

    def test_windows_generator_override_beats_ninja_default_and_cache_beats_override(self):
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder)
            probes = Mock()
            probes.run.return_value = (0, 'ninja version 1.11')
            with patch.object(doctor.platform, 'system', return_value='Windows'), \
                    patch.object(doctor.shutil, 'which', side_effect=lambda candidate: candidate if candidate == 'ninja' else None), \
                    patch.dict(os.environ, {'CMAKE_GENERATOR': 'Unix Makefiles'}):
                with self.assertRaisesRegex(ValueError, 'Unix Makefiles'):
                    doctor.cmake_builder(probes, cache)
                (cache / 'CMakeCache.txt').write_text('CMAKE_MAKE_PROGRAM:FILEPATH=ninja\nCMAKE_GENERATOR:INTERNAL=Ninja\n',
                                                     encoding='utf-8')
                self.assertEqual(doctor.cmake_builder(probes, cache)[0], 'OK')

    @unittest.skipUnless(os.name == 'posix', 'uses the POSIX process group cleanup path')
    def test_probe_final_wait_preserves_timeout_and_interrupt(self):
        with doctor.probe_workspace(2) as probes:
            process = Mock(pid=1234)
            timeout = subprocess.TimeoutExpired(['probe'], 2)
            process.wait.side_effect = timeout
            with patch.object(doctor.subprocess, 'Popen', return_value=process), patch.object(doctor.os, 'killpg'):
                process.communicate.side_effect = timeout
                with self.assertRaisesRegex(doctor.ProbeTimeout, 'did not confirm termination'):
                    probes.run(['probe'])
                process.communicate.side_effect = KeyboardInterrupt()
                with self.assertRaises(KeyboardInterrupt):
                    probes.run(['probe'])


if __name__ == '__main__':
    unittest.main()
