"""Interactive output uses actual build and provider results."""

import io
import os
from pathlib import Path
import shlex
from subprocess import TimeoutExpired
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'python'))

from action_protocol import ActionError
from build_actions import _package_result
from build_reporting import _check_ready, run_hints, run_summary
from user_guidance import BuildOutput, app_path, build_command, command_line, enabled


class GuidanceTests(unittest.TestCase):
    def test_only_interactive_with_both_terminal_streams(self):
        with patch('sys.stdout.isatty', return_value=True), patch('sys.stderr.isatty', return_value=True):
            with patch.dict(os.environ, {'FLY_GUIDANCE': '1'}):
                self.assertTrue(enabled())
            with patch.dict(os.environ, {'FLY_GUIDANCE': '0'}):
                self.assertFalse(enabled())
            with patch('sys.stderr.isatty', return_value=False):
                self.assertFalse(enabled())
            with patch('sys.stdout.isatty', return_value=False):
                self.assertFalse(enabled())

    @patch('user_guidance._application', Path('/tmp/fixture'))
    @patch('sys.stdout.isatty', return_value=True)
    @patch('sys.stderr.isatty', return_value=True)
    def test_cmake_does_not_enable_application_guidance(self, stderr_tty, stdout_tty):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(enabled())
        with patch.dict(os.environ, {'_FLY_APPLICATION_LAUNCHER': '1'}, clear=True):
            self.assertTrue(enabled())

    def test_shell_arguments_keep_spaces(self):
        args = ['./build.sh', '--artifact', "an app's path/manifest.json"]
        self.assertEqual(shlex.split(command_line(args, windows=False)), args)
        self.assertEqual(command_line(['build.bat', '--artifact', r'D:\my app\manifest.json'], windows=True),
                         r'build.bat --artifact "D:\my app\manifest.json"')

    def test_paths_keep_correct_base_and_option_values(self):
        project = Path('/tmp/some app')
        archive = project / '-history/manifest.json'
        with patch('user_guidance._application', project), patch('user_guidance._outer_directory', project):
            self.assertEqual(app_path(project, archive), f'.{os.sep}-history{os.sep}manifest.json')
        with patch('user_guidance._application', project), patch('user_guidance._outer_directory', project.parent):
            self.assertEqual(app_path(project, archive), str(archive))
            self.assertIn(str(project), build_command('make_img'))

    def test_builtin_packager_cannot_silently_use_previous_current(self):
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp).resolve()
            receipt = project / 'receipt.json'
            images = project / 'image'
            paths = SimpleNamespace(project=project, images=images, cmake=project / 'build/cmake')
            cache = lambda path, key: 'default'
            with self.assertRaisesRegex(ActionError, 'did not report an artifact'):
                _package_result(paths, receipt, 'default', 'Release', cache)
            identity = 'a' * 64
            current = images / 'default/Release' / identity / 'manifest.json'
            current.parent.mkdir(parents=True)
            current.touch()
            receipt.write_text('{"artifact_id":"' + identity + '","reused":false}', encoding='utf-8')
            self.assertEqual(_package_result(paths, receipt, 'default', 'Release', cache),
                             (current, 'Package published'))

    def test_build_report_uses_only_current_process(self):
        output = BuildOutput()
        for line in ('Memory region         Used Size  Region Size  %age Used',
                     '  m_text:       36272 B     785408 B      4.62%',
                     '   m_ram:      1258 B      256 KB      0.48%',
                     '   unallocated:   0 B      0 B',
                     '   late:      200 B       1 KB     19.53%',
                     '[100%] Built target fly_app', 'm_stale:    44 B      128 B      34.3%'):
            output.read(line)
        self.assertEqual(output.memory, [('m_text', '36272 B', '785408 B'), ('m_ram', '1258 B', '256 KB'),
                                         ('unallocated', '0 B', '0 B'), ('late', '200 B', '1 KB')])
        self.assertFalse(BuildOutput().memory)

    @patch('doctor.check_offline', side_effect=TimeoutExpired('probe', 2))
    def test_optional_tool_timeout_is_unverified(self, check):
        self.assertIsNone(_check_ready(None, {}, 'default', 'artifact'))

    @patch('build_reporting.enabled', return_value=True)
    @patch('user_guidance.enabled', return_value=True)
    @patch('build_reporting._check_ready', return_value={'available': True, 'missing': []})
    def test_run_choices_are_bound_to_this_archive(self, check, _, __):
        path = Path('/tmp/fixture')
        artifact = path / 'archive A' / 'manifest.json'
        simulation = {'name': 'flash-run', 'provider': 'virtual', 'help': 'sim',
                      'run_hint': {'label': 'Simulate', 'duration_ms': 6000}}
        hardware = {'name': 'flash-run', 'provider': 'probe', 'help': 'write',
                    'run_hint': {'label': 'Write to the connected board'}}
        actions = {('flash-run', item['provider']): item for item in (simulation, hardware)}
        composition = SimpleNamespace(actions=actions, defaults={'log': 'virtual'})
        dispatcher = SimpleNamespace(project=path, composition=composition, tools={})
        buf = io.StringIO()
        with patch('sys.stderr', buf):
            run_hints(dispatcher, 'other', artifact)
        text = buf.getvalue()
        self.assertIn('Choose a run provider', text)
        self.assertEqual(text.count('archive A'), 2)
        self.assertIn('--via virtual --duration-ms 6000 --artifact', text)
        self.assertIn('--via probe --artifact', text)

    @patch('build_reporting.enabled', return_value=True)
    @patch('user_guidance.enabled', return_value=True)
    @patch('build_reporting._check_ready', return_value={'available': False, 'missing': [{'message': 'program missing'}]})
    def test_unavailable_default_does_not_suggest_alternate(self, _, __, ___):
        virtual = {'provider': 'virtual'}
        probe = {'provider': 'probe'}
        actions = {('flash-run', 'virtual'): virtual, ('flash-run', 'probe'): probe}
        composition = SimpleNamespace(actions=actions, defaults={'flash-run': 'probe'})
        root = Path('/tmp/fixture')
        dispatcher = SimpleNamespace(project=root, composition=composition, tools={}, select=lambda name: probe)
        buf = io.StringIO()
        with patch('sys.stderr', buf):
            run_hints(dispatcher, 'default', root / 'image/A/manifest.json')
        self.assertIn('probe · program missing', buf.getvalue())
        self.assertNotIn('--via', buf.getvalue())
        self.assertNotIn('virtual', buf.getvalue())

    @patch('build_reporting.enabled', return_value=True)
    @patch('user_guidance.enabled', return_value=True)
    def test_run_summary_uses_this_run_and_observed_output(self, _, __):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            record = root / 'run A/record.json'
            record.parent.mkdir()
            record.write_text('{"status":"ok","artifact_id":"a","rtt_log":"rtt.log"}', encoding='utf-8')
            log = record.with_name('rtt.log')
            log.write_text('[1.0] [ SYS] heartbeat\n', encoding='utf-8')
            (root / 'example.c').touch()
            pack = SimpleNamespace(data={'readme': {'example_source': 'example.c', 'example_log': 'heartbeat'}})
            dispatcher = SimpleNamespace(project=root, composition=SimpleNamespace(packs=[pack]))
            data = {'record_path': str(record), 'artifact_id': 'a', 'virtual_ms': 2500}
            buf = io.StringIO()
            with patch('sys.stderr', buf):
                run_summary(dispatcher, {'provider': 'sim'}, 'default', data)
            self.assertIn(str(Path('run A/rtt.log')), buf.getvalue())
            self.assertIn('After editing example.c', buf.getvalue())
            log.write_bytes(b'')
            with patch('sys.stderr', io.StringIO()) as empty:
                run_summary(dispatcher, {'provider': 'sim'}, 'default', data)
            self.assertIn('No RTT output was observed', empty.getvalue())
            self.assertIn(str(Path('run A/rtt.log')), empty.getvalue())
            self.assertNotIn('After editing', empty.getvalue())
