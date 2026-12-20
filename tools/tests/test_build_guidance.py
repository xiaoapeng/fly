"""Interactive output uses actual build and provider results."""

import argparse
from hashlib import sha256
import io
import json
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
from build_actions import _debug_lock, _package_result, add_commands, execute
from build_reporting import _check_ready, artifact_summary, run_hints, run_summary
from project_actions import Dispatcher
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
            self.assertIn(str(project), build_command('make-img'))

    def test_current_debug_symbols_stay_pinned_until_session_ends(self):
        from file_lock import file_lock, LockBusy
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp).resolve()
            current = project / 'image/Release/manifest.json'
            current.parent.mkdir(parents=True)
            metadata = {'artifact_id': 'a' * 64, 'target': 'default', 'build_type': 'Release'}
            current.write_text(json.dumps(metadata), encoding='utf-8')
            with _debug_lock(project, current, metadata):
                with self.assertRaises(LockBusy), file_lock(project / 'build/packaging/Release/default/.publish.lock',
                                                           blocking=False):
                    self.fail('publisher acquired the active debugger lock')
            current.write_text(json.dumps(dict(metadata, artifact_id='b' * 64)), encoding='utf-8')
            with self.assertRaises(ActionError), _debug_lock(project, current, metadata):
                self.fail('debugger accepted a replaced manifest')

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
            current = images / 'Release/manifest.json'
            current.parent.mkdir(parents=True)
            current.write_text(json.dumps({'target': 'default', 'build_type': 'Release', 'artifact_id': identity}))
            receipt.write_text('{"artifact_id":"' + identity + '","reused":false}', encoding='utf-8')
            self.assertEqual(_package_result(paths, receipt, 'default', 'Release', cache),
                             (current, 'Package published', None, identity))
            zip_path = current.parent / 'demo_Release_APP-v1.2.3_aaaaaaaa_firmware.ZIP'
            zip_path.touch()
            confirmed = {'artifact_id': identity, 'reused': True, 'archive_path': str(zip_path)}
            receipt.write_text(json.dumps(confirmed), encoding='utf-8')
            self.assertEqual(_package_result(paths, receipt, 'default', 'Release', cache),
                             (current, 'Package reused', zip_path, identity))
            outside = project / 'outside.zip'
            outside.touch()
            for rejected in (outside, Path(zip_path.name), zip_path.with_name('missing.zip')):
                with self.subTest(path=rejected):
                    receipt.write_text(json.dumps({**confirmed, 'archive_path': str(rejected)}), encoding='utf-8')
                    with self.assertRaisesRegex(ActionError, 'ZIP produced by this build is unavailable'):
                        _package_result(paths, receipt, 'default', 'Release', cache)

    def test_make_img_prints_absolute_paths_only_for_archives_produced_by_the_command(self):
        with tempfile.TemporaryDirectory(prefix='fly project ') as temp:
            project = Path(temp).resolve()
            paths = SimpleNamespace(project=project, sdk=project / 'fly', images=project / 'image',
                                    cmake=project / 'build/cmake')
            artifact_id = 'a' * 64
            output = paths.images / 'Release'
            manifest = output / 'manifest.json'
            manifest.parent.mkdir(parents=True)
            manifest.write_text(json.dumps({'target': 'default', 'build_type': 'Release', 'artifact_id': artifact_id}))
            common_zip = output / 'demo_Release_APP-v1.2.3_aaaaaaaa_firmware.zip'
            common_zip.touch()
            export_zip = output / 'demo_Release_APP-v1.2.3_aaaaaaaa_jlink.zip'
            export_zip.write_bytes(b'published offline archive')
            export_result = {'artifact_id': artifact_id, 'archive_path': str(export_zip),
                             'sha256': sha256(export_zip.read_bytes()).hexdigest()}
            artifact = {'artifact_id': artifact_id, 'target': 'default', 'build_type': 'Release',
                        'firmware_name': 'demo', 'partitions': []}

            def build_target(paths, target, *, output, guided, receipt):
                data = {'artifact_id': artifact_id, 'reused': False}
                if not legacy_receipt:
                    data['archive_path'] = str(common_zip)
                receipt.write_text(json.dumps(data), encoding='utf-8')

            for no_rebuild, via, terminals, guidance, legacy_receipt in (
                    (False, None, (True, True), '1', False), (False, None, (True, True), '1', True),
                    (False, 'jlink', (True, True), '1', False), (True, 'jlink', (True, True), '1', False),
                    (False, 'jlink', (False, True), '1', False), (False, 'jlink', (True, False), '1', False),
                    (False, 'jlink', (True, True), '0', False)):
                auto_export = not no_rebuild and via is None and not legacy_receipt
                with self.subTest(no_rebuild=no_rebuild, via=via, terminals=terminals, guidance=guidance,
                                  legacy_receipt=legacy_receipt), patch('build_actions.Dispatcher') as dispatcher, patch(
                        'build_actions.run_hints'), patch('build_actions.request_package_targets', return_value=False), patch(
                        'firmware_payload.find_payload_zip', return_value=common_zip) as fallback, patch.dict(
                        os.environ, {'FLY_GUIDANCE': guidance}):
                    args = SimpleNamespace(command='make-img', target=None, build_type=None, tool=[],
                                           list=False, artifact=manifest if no_rebuild else None, via=via,
                                           no_export=via is None and legacy_receipt)
                    action = {'provider': 'jlink', 'inputs': ['artifact']}
                    dispatcher.return_value.composition.actions = {('export', 'jlink'): action}
                    dispatcher.return_value.select.return_value = action
                    dispatcher.return_value.artifact.return_value = artifact
                    dispatcher.return_value.invoke.return_value = export_result
                    stdout, stderr = io.StringIO(), io.StringIO()
                    stdout.isatty = lambda: terminals[0]
                    stderr.isatty = lambda: terminals[1]
                    with patch('sys.stdout', stdout), patch('sys.stderr', stderr):
                        execute(paths, args, cache=lambda *_: 'Debug' if no_rebuild else None,
                                configure=lambda *args, **kwargs: None, build_target=build_target)
                    if no_rebuild:
                        self.assertEqual(dispatcher.return_value.build_type, 'Release')
                    if legacy_receipt:
                        fallback.assert_called_once_with(manifest, artifact)
                    else:
                        fallback.assert_not_called()
                    text = stderr.getvalue()
                    if all(terminals) and guidance != '0':
                        if no_rebuild:
                            self.assertNotIn('Common firmware ZIP', text)
                            self.assertIn('Existing package verified', text)
                        else:
                            self.assertIn(f'Common firmware ZIP · {common_zip.name}\n    {common_zip}', text)
                        if via or auto_export:
                            self.assertIn(f'Export archive · {export_zip.name}\n    {export_zip}', text)
                    else:
                        self.assertEqual(text, '')
                    expected = export_result if via else {
                        'kind': 'artifact', 'artifact_id': artifact_id, 'manifest_path': str(manifest),
                        'target': 'default', 'build_type': 'Release',
                    }
                    self.assertEqual(json.loads(stdout.getvalue()), expected)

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

    @patch('build_reporting.enabled', return_value=True)
    @patch('user_guidance.enabled', return_value=True)
    def test_package_summary_reports_files_per_partition_from_selected_archive(self, _, __):
        project = Path(tempfile.gettempdir()).resolve() / 'test app'
        manifest = project / 'archive A/manifest.json'

        def partition(name, address, symbols):
            return {'name': name, 'version': 'v1.2.3', 'address': address,
                    'bin': {'size': 16, 'path': f'{name}.bin', 'sha256': 'b' * 64}, 'capacity': 32,
                    'symbols': symbols}

        separate_debug = {'elf': {'path': 'symbols/APP.elf'},
                          'debug_file': {'path': 'symbols/APP.debug'}}
        elf_only = {'elf': {'path': 'symbols/BOOT.elf'}, 'debug_file': None}
        artifact = {
            'firmware_name': 'Example', 'target': 'release', 'build_type': 'Release', 'artifact_id': 'a' * 64,
            'partitions': [partition('APP', '0x0', separate_debug), partition('BOOT', '0x20', elf_only),
                           partition('EXTERNAL', '0x40', None)],
        }
        for disposition, outer_directory in (('Package published', project),
                                             ('Existing package verified', project.parent)):
            root = manifest.parent if outer_directory != project else manifest.parent.relative_to(project)
            with self.subTest(disposition=disposition), patch('user_guidance._outer_directory', outer_directory), patch(
                    'sys.stderr', io.StringIO()) as stderr, patch('sys.stdout', io.StringIO()) as stdout:
                artifact_summary(project, artifact, manifest, disposition, 0)
                self.assertEqual(stdout.getvalue(), '')
                summary = stderr.getvalue().splitlines()
                self.assertIn(f'{disposition} · Example · release / Release', summary[1])
                self.assertIn('APP v1.2.3 at 0x0', summary[2])
                self.assertIn('SHA-256 ' + 'b' * 64, summary[2])
                self.assertEqual(summary[3:6], [
                    f'    BIN · {root / "APP.bin"}',
                    f'    ELF · {root / "symbols/APP.elf"}',
                    f'    Separate debug · {root / "symbols/APP.debug"}',
                ])
                self.assertIn('BOOT v1.2.3 at 0x20', summary[6])
                self.assertEqual(summary[7:10], [
                    f'    BIN · {root / "BOOT.bin"}',
                    f'    ELF · {root / "symbols/BOOT.elf"}',
                    '    Separate debug · not packaged',
                ])
                self.assertIn('EXTERNAL v1.2.3 at 0x40', summary[10])
                self.assertEqual(summary[11:14], [
                    f'    BIN · {root / "EXTERNAL.bin"}',
                    '    ELF · not packaged',
                    '    Separate debug · not packaged',
                ])
                self.assertIn('  Source-level debugging requires the matching source files.', summary)

    def test_disabled_package_summary_does_not_read_archive_or_write_output(self):
        with patch('build_reporting.enabled', return_value=False), patch('build_reporting.emit') as emit:
            artifact_summary(None, None, None, None, 0)
        emit.assert_not_called()

    @patch('doctor.check_offline', side_effect=TimeoutExpired('probe', 2))
    def test_optional_tool_timeout_is_unverified(self, check):
        self.assertIsNone(_check_ready(None, {}, 'default', 'artifact'))

    @patch('build_reporting.enabled', return_value=True)
    @patch('user_guidance.enabled', return_value=True)
    @patch('doctor.check_offline', return_value={'available': True, 'missing': []})
    def test_run_choices_are_bound_to_this_archive(self, check, _, __):
        path = Path('/tmp/fixture')
        artifact = path / 'archive A' / 'manifest.json'
        input_data = {'kind': 'artifact', 'manifest_path': str(artifact), 'artifact_id': 'a' * 64}
        simulation = {'name': 'flash-run', 'provider': 'virtual', 'help': 'sim',
                      'run_hint': {'label': 'Simulate', 'duration_ms': 6000}}
        hardware = {'name': 'flash-run', 'provider': 'probe', 'help': 'write',
                    'run_hint': {'label': 'Write to the connected board'}}
        actions = {('flash-run', item['provider']): item for item in (simulation, hardware)}
        composition = SimpleNamespace(actions=actions, defaults={'log': 'virtual'})
        dispatcher = SimpleNamespace(project=path, composition=composition, tools={})
        buf = io.StringIO()
        with patch('sys.stderr', buf):
            run_hints(dispatcher, 'other', input_data)
        self.assertEqual([call.kwargs['input_data'] for call in check.call_args_list], [input_data, input_data])
        text = buf.getvalue()
        self.assertIn('Choose a run provider', text)
        self.assertEqual(text.count('archive A'), 2)
        self.assertIn('--via virtual --duration-ms 6000 --artifact', text)
        self.assertIn('--via probe --artifact', text)

        check.side_effect = [{'available': False, 'missing': [{'message': 'incompatible image'}]},
                             {'available': True, 'missing': []}]
        with patch('sys.stderr', new_callable=io.StringIO) as buf:
            run_hints(dispatcher, 'other', input_data)
        text = buf.getvalue()
        self.assertIn('virtual · incompatible image', text)
        self.assertNotIn('--via virtual', text)
        self.assertNotIn('Choose a run provider', text)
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
            run_hints(dispatcher, 'default', {'kind': 'artifact', 'artifact_id': 'b' * 64,
                                              'manifest_path': str(root / 'image/A/manifest.json')})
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


class ExportDispatchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='fly export dispatch ')
        self.addCleanup(temp.cleanup)
        project = Path(temp.name).resolve()
        self.paths = SimpleNamespace(project=project, sdk=project / 'fly', cmake=project / 'build/cmake',
                                     images=project / 'image')
        self.identity = 'a' * 64
        self.manifest = project / 'image/Debug/bundle/manifest.json'
        self.manifest.parent.mkdir(parents=True)
        self.manifest.write_text(json.dumps({'target': 'bundle', 'build_type': 'Debug', 'artifact_id': self.identity}))
        self.output = project / 'offline export.zip'
        self.output.write_bytes(b'published offline archive')
        self.export_result = {'artifact_id': self.identity, 'archive_path': str(self.output),
                              'sha256': sha256(self.output.read_bytes()).hexdigest()}
        self.artifact_result = {'kind': 'artifact', 'manifest_path': str(self.manifest),
                                'artifact_id': self.identity, 'target': 'bundle', 'build_type': 'Debug'}

    def receipt(self, _paths, target, *, output, guided, receipt):
        self.assertEqual(target, 'bundle_make_img')
        receipt.write_text(json.dumps({'artifact_id': self.identity, 'reused': False}), encoding='utf-8')

    def dispatch(self, providers, *, default=None, via=None, no_export=False, historical=False,
                 tools=None, result=None, failure=None, include_renode=False):
        args = SimpleNamespace(command='make-img', target='bundle', build_type='Debug', tool=[],
                               list=False, artifact=self.manifest if historical else None, via=via,
                               no_export=no_export)
        actions = {('export', name): {'provider': name, 'inputs': ['artifact']} for name in providers}
        if include_renode:
            actions['flash-run', 'renode'] = {'provider': 'renode', 'inputs': ['artifact']}
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch('build_actions.Dispatcher') as dispatcher, patch('build_actions.enabled', return_value=False), \
                patch('sys.stdout', stdout), patch('sys.stderr', stderr):
            provider = dispatcher.return_value
            provider.composition = SimpleNamespace(actions=actions, defaults={'export': default} if default else {})
            provider.select.side_effect = lambda *args: Dispatcher.select(provider, *args)
            provider.artifact.return_value = self.artifact_result
            provider.require_tools.side_effect = tools
            provider.invoke.side_effect = failure
            provider.invoke.return_value = self.export_result if result is None else result
            builds = []
            configurations = []

            def configure(*args, **unused):
                configurations.append(args)

            def build(*args, **kwargs):
                builds.append(args)
                self.receipt(*args, **kwargs)

            try:
                execute(self.paths, args, cache=lambda *_: None, configure=configure, build_target=build)
            except ActionError as error:
                status = error
            else:
                status = None
        return SimpleNamespace(status=status, stdout=stdout.getvalue(), stderr=stderr.getvalue(),
                               configured=bool(configurations), built=bool(builds),
                               requests=provider.request.call_args_list, invocations=provider.invoke.call_args_list)

    def test_default_policy_and_machine_fields(self):
        for providers, default, via, no_export, historical, renode, expected in (
                ((), None, None, False, False, False, None),
                (('jlink',), None, None, False, False, False, 'jlink'),
                (('jlink',), None, None, False, False, True, 'jlink'),
                (('a', 'b'), 'b', None, False, False, False, 'b'),
                (('a', 'b'), 'b', 'a', False, False, False, 'a'),
                (('a', 'b'), None, None, True, False, False, None),
                (('jlink',), None, None, False, True, False, None),
                (('a', 'b'), None, None, False, True, False, None),
                (('a', 'b'), None, 'a', False, True, False, 'a'),
        ):
            with self.subTest(providers=providers, via=via, no_export=no_export, historical=historical):
                run = self.dispatch(providers, default=default, via=via, no_export=no_export, historical=historical,
                                    include_renode=renode)
                self.assertIsNone(run.status)
                self.assertEqual(run.built, not historical)
                self.assertEqual(run.configured, not historical)
                self.assertEqual(json.loads(run.stdout), self.export_result if via else self.artifact_result)
                self.assertEqual(run.stderr, '')
                if expected:
                    request, = run.requests
                    self.assertEqual(request.args[0]['provider'], expected)
                    self.assertEqual(request.kwargs['input_data']['artifact_id'], self.identity)
                    invocation, = run.invocations
                    self.assertEqual(invocation.kwargs, {'capture': not via})
                else:
                    self.assertFalse(run.requests or run.invocations)

    def test_replaced_manifest_is_not_exported_as_the_requested_artifact(self):
        self.artifact_result['artifact_id'] = 'b' * 64
        run = self.dispatch(('probe',))
        self.assertEqual(run.status.code, 'ARTIFACT_MISMATCH')
        self.assertFalse(run.invocations or run.stdout)

    def test_ambiguous_export_lists_choices_without_publishing(self):
        run = self.dispatch(('other', 'probe'))
        self.assertEqual((run.status.code, run.status.exit_code), ('AMBIGUOUS_PROVIDER', 2))
        for command in ('--via other', '--via probe', '--no-export'):
            self.assertIn(f'make-img bundle --build-type Debug {command}', str(run.status))
        self.assertFalse(run.configured or run.built or run.invocations or run.stdout)

    def test_prerequisite_failure_precedes_configuration_and_keeps_exit_status(self):
        run = self.dispatch(('probe',), tools=ActionError('TOOL_MISSING', 'missing probe', exit_code=5))
        self.assertEqual((run.status.code, run.status.exit_code), ('TOOL_MISSING', 5))
        self.assertIn('No new common package was published', run.stderr)
        self.assertFalse(run.configured or run.built or run.invocations or run.stdout)

    def test_export_failure_reports_the_common_package_without_a_success_result(self):
        run = self.dispatch(('probe',), failure=ActionError('TOOL_FAILED', 'probe failed', exit_code=7))
        self.assertEqual((run.status.code, run.status.exit_code), ('TOOL_FAILED', 7))
        self.assertTrue(run.configured and run.built)
        self.assertIn('The common package was published', run.stderr)
        self.assertIn(str(self.manifest.relative_to(self.paths.project)), run.stderr)
        self.assertNotIn('Export ready', run.stderr)
        self.assertEqual(run.stdout, '')

    def test_offline_result_only_reports_the_verified_file_from_the_current_invocation(self):
        for invalid, expected in (
                ({'archive_path': str(self.output.with_name('missing.zip'))}, 'ARTIFACT_INVALID'),
                ({'sha256': 'b' * 64}, 'ARTIFACT_MISMATCH')):
            with self.subTest(invalid=invalid):
                run = self.dispatch(('probe',), result={**self.export_result, **invalid})
                self.assertEqual(run.status.code, expected)
                self.assertTrue(run.built)
                self.assertIn('The common package was published', run.stderr)
                self.assertEqual(run.stdout, '')

    def test_package_command_requires_hyphen(self):
        parser = argparse.ArgumentParser()
        add_commands(parser.add_subparsers(dest='command'))
        self.assertEqual(parser.parse_args(['make-img']).command, 'make-img')
        with patch('sys.stderr', io.StringIO()), self.assertRaises(SystemExit) as error:
            parser.parse_args(['make_img'])
        self.assertEqual(error.exception.code, 2)

    def test_no_export_and_via_are_mutually_exclusive(self):
        parser = argparse.ArgumentParser()
        add_commands(parser.add_subparsers())
        with patch('sys.stderr', io.StringIO()) as stderr, self.assertRaises(SystemExit) as error:
            parser.parse_args(['make-img', '--no-export', '--via', 'probe'])
        self.assertEqual(error.exception.code, 2)
        self.assertIn('not allowed with argument', stderr.getvalue())
