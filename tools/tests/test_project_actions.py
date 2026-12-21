"""Contract regressions for template pack actions, independent of device tools."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'python'))

from action_protocol import ActionError, load_request, read_json, result, validate_result, validate_session, write_json
from file_lock import LockBusy, file_lock
from firmware_payload import ArtifactError, create_payload
from project_actions import Dispatcher, binding_key, choose_profile, verify_build_symbols, write_build_symbols
from project_ide import bind_artifact
from provider_runtime import validate_artifact
from vscode_project import write_owned_entries


class ActionContracts(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='fly action contracts ')
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.make_pack('board/dummy', board={
            'target_kind': 'mcu', 'chip': 'fixture', 'core': {'id': 'core0', 'architecture': 'arm-cortex-m3'},
            'arch': 'dummy', 'toolchain': 'arm-none-eabi-gcc',
            'clock_hz': 1000, 'memories': [{'id': 'app', 'kind': 'flash', 'address': 0, 'size': 4096}],
        })
        self.make_pack('app/dummy', app={'config_defaults': [], 'expected_log': []})
        def handler(name, provider, inputs, profiles=None):
            script = f'tools/packs/tool/{provider}/actions.py'
            action = {'name': name, 'provider': provider, 'handler': script, 'inputs': inputs,
                      'help': f'Fixture {name}', 'tool_check': script}
            if profiles:
                action['debug_profiles'] = profiles
            return action

        base = {'input': 'artifact', 'mode': 'attach', 'after_connect': []}
        self.flash_run = handler('flash-run', 'dummy', ['artifact'])
        self.simulation = handler('flash-run', 'simulator', ['artifact'])
        self.debug = handler('debug', 'dummy', ['artifact'], [
            dict(base, id='owned', server='owned'),
            dict(base, id='outside', server='external'),
            dict(base, id='program', server='owned', pre_action={'action': 'flash-run', 'provider': 'dummy'}),
        ])
        write_json(self.root / 'fly.project.json', {
            'schema_version': 1, 'packs': ['board/dummy', 'app/dummy', 'tool/dummy', 'tool/simulator'],
            'defaults': {},
        })
        script = (
            'import os, sys\n'
            'from pathlib import Path\n'
            'sys.path.insert(0, str(Path(os.environ["FLY_SDK_DIR"]) / "tools/python"))\n'
            'from action_protocol import load_request, result, write_json\n'
            'request = load_request(sys.argv[2])\n'
            'assert request["operation"] == "check" and request["build_dir"] is None\n'
            'missing = [{"id":"local-server","message":"No local server"}] '
            'if request["options"].get("profile") == "owned" else []\n'
            'write_json(sys.argv[4], result(request, data={"available": not missing, "missing": missing}))\n'
        )
        for actions in ([self.flash_run, self.debug], [self.simulation]):
            action = actions[0]
            destination = action['handler']
            self.make_pack(f'tool/{action["provider"]}', actions=actions,
                           files=[{'source': 'actions.py', 'destination': destination}])
            (self.root / destination).write_text(script, encoding='utf-8')
        self.dispatch = Dispatcher(self.root, Path(__file__).resolve().parents[2], build_type='Release')
        self.input = {'kind': 'artifact', 'manifest_path': str(self.root / 'manifest.json'), 'artifact_id': 'a' * 64}

    def make_pack(self, pack_id, **data):
        kind, name = pack_id.split('/')
        write_json(self.root / 'tools/packs' / kind / name / 'pack.json', {
            'schema_version': 1, 'id': pack_id, 'kind': kind,
            'label': name, 'files': [], **data,
        })

    def test_partition_changes_invalidate_build_rules_and_symbols(self):
        from project_actions import project_fingerprints

        layout = self.root / 'partitions.json'
        write_json(layout, {'storage': [{'name': 'params', 'size': '64K'}]})
        original = layout.stat().st_mtime_ns
        rules, symbols = project_fingerprints(self.root)
        write_json(layout, {'storage': [{'name': 'params', 'size': '32K'}]})
        os.utime(layout, ns=(original, original))
        new_rules, new_symbols = project_fingerprints(self.root)
        self.assertNotEqual(rules, new_rules)
        self.assertNotEqual(symbols, new_symbols)

    @unittest.skipUnless(shutil.which('cmake'), 'CMake is required')
    def test_generated_index_uses_actual_elf_path(self):
        from project_actions import read_build_outputs, write_index

        build = self.root / "build with spaces"
        build.mkdir()
        # 清单文本中可能包含生成表达式的字面量，不能交给 CMake 求值。
        pack = self.root / "tools/packs/tool/dummy/pack.json"
        metadata = read_json(pack)
        metadata["actions"][0]["help"] = "Example $<CONFIG>"
        write_json(pack, metadata)
        composition = Dispatcher(self.root, self.dispatch.sdk).composition
        write_index(self.root, build, "Release", "my-app.v2")
        (self.root / "CMakeLists.txt").write_text("""
cmake_minimum_required(VERSION 3.21)
project(fixture NONE)
add_executable(my-app.v2 IMPORTED)
set_target_properties(my-app.v2 PROPERTIES
    IMPORTED_LOCATION "${CMAKE_BINARY_DIR}/custom firmware.elf")
file(GENERATE OUTPUT "${CMAKE_BINARY_DIR}/actions.json" INPUT "${CMAKE_BINARY_DIR}/actions.json.in")
""", encoding="utf-8")
        subprocess.run(["cmake", "-S", self.root, "-B", build, "-DCMAKE_BUILD_TYPE=Release"],
                       check=True, capture_output=True)
        self.assertEqual(read_build_outputs(composition, build, "Release"),
                         (build / "custom firmware.elf", build / "my-app.v2.debug"))

    def test_action_index_tracks_build_directory_and_configuration(self):
        from build import BuildPaths, action_index_changed
        from project_actions import project_fingerprints, write_index

        paths = BuildPaths(self.dispatch.sdk, self.root)
        paths.cmake.mkdir(parents=True)
        cache = paths.cmake / 'CMakeCache.txt'
        rules, _ = project_fingerprints(self.root)
        cache.write_text(f'FLY_PROJECT_RULES_HASH:INTERNAL={rules}\n')
        self.assertTrue(action_index_changed(paths, 'Release'))
        write_index(self.root, paths.cmake, 'Release', 'fly_app', paths.cmake / 'fly_app')
        index = paths.cmake / 'actions.json'
        release = read_json(index)
        self.assertNotIn('fingerprint', release)
        other = self.root / 'alt'
        write_index(self.root, other, 'Debug', 'fly_app', other / 'fly_app')
        self.assertEqual(read_json(index), release)
        self.assertFalse((paths.generated / 'actions.json').exists())
        self.assertFalse(action_index_changed(paths, 'Release'))
        self.assertTrue(action_index_changed(paths, 'Debug'))
        for field, value in (('build_dir', str(other)), ('build_type', 'Debug'), ('actions', []),
                             ('defaults', {'log': 'dummy'}), ('elf_path', str(other / 'fly_app')),
                             ('target', 'other'), ('elf_path', str(paths.cmake / 'other'))):
            with self.subTest(field=field, value=value):
                write_json(index, {**release, field: value})
                self.assertTrue(action_index_changed(paths, 'Release'))

    @unittest.skipUnless(shutil.which('cmake'), 'CMake is required')
    def test_pack_script_and_build_tree_rollback_invalidate_actions(self):
        from build import BuildPaths, action_index_changed
        from project_actions import write_cmake, write_index

        paths = BuildPaths(self.dispatch.sdk, self.root)
        (self.root / 'CMakeLists.txt').write_text(
            'cmake_minimum_required(VERSION 3.21)\nproject(fixture NONE)\n'
            'include("${CMAKE_BINARY_DIR}/fly-packs.cmake")\n')

        def configure():
            write_cmake(self.root, paths.cmake / 'fly-packs.cmake')
            subprocess.run(['cmake', '-S', self.root, '-B', paths.cmake], check=True,
                           capture_output=True, timeout=30)

        script = self.root / 'feature/project.cmake'
        script.parent.mkdir()
        script.write_text('set(version 1)\n')
        self.make_pack('support/feature', selectable=True, cmake='feature/project.cmake',
                       files=[{'source': 'project.cmake', 'destination': 'feature/project.cmake'}])
        project = read_json(self.root / 'fly.project.json')
        project['packs'].append('support/feature')
        write_json(self.root / 'fly.project.json', project)
        cache = paths.cmake / 'CMakeCache.txt'
        configure()
        write_index(self.root, paths.cmake, 'Release', 'fly_app', paths.cmake / 'fly_app')
        self.assertFalse(action_index_changed(paths, 'Release'))

        original = script.stat().st_mtime_ns
        script.write_text('set(version 2)\n')
        os.utime(script, ns=(original, original))
        self.assertTrue(action_index_changed(paths, 'Release'))
        # The action declarations are unchanged. Only the cached build rules
        # distinguish this restored tree from a freshly configured one.
        old_cache = cache.read_bytes()
        configure()
        self.assertFalse(action_index_changed(paths, 'Release'))
        cache.write_bytes(old_cache)
        self.assertTrue(action_index_changed(paths, 'Release'))
        cache.unlink()
        self.assertTrue(action_index_changed(paths, 'Release'))

    def test_archive_consumers_only_match_the_receiving_chip(self):
        raw = self.root / 'raw.bin'
        raw.write_bytes(b'FIRMWARE')
        current = create_payload(self.root, target='default', build_type='Release', chip='fixture',
                                 firmware_name='current', firmware_parts=[f'APP:1.0.0:0x90000000:160:{raw}'])
        path = Path(current['manifest_path'])
        original = read_json(path)
        self.assertEqual(self.dispatch.artifact(path), original)
        source = dict(self.input, manifest_path=str(path), artifact_id=original['artifact_id'])
        request = self.dispatch.request(self.flash_run, 'execute', input_data=source)
        self.assertEqual(validate_artifact(request), (path, original))
        bind_artifact(self.root, self.dispatch.sdk, path)
        self.assertEqual(read_json(self.root / '.vscode/fly-artifact.json'), {
            'manifest_path': str(path), 'artifact_id': original['artifact_id'],
        })
        with patch.dict(self.dispatch.board, chip='different-chip'):
            with self.assertRaisesRegex(ActionError, 'Artifact chip'):
                self.dispatch.artifact(path)
        different = dict(request, board=dict(request['board'], chip='different-chip'))
        with self.assertRaisesRegex(ArtifactError, 'Artifact chip'):
            validate_artifact(different)
        self.assertEqual(read_json(path), original)

    def test_old_archives_cannot_be_run_or_bound_to_debugger(self):
        for version in (1, 2):
            with self.subTest(version=version):
                folder = self.root / f'v{version}'
                with ZipFile(Path(__file__).with_name('fixtures') / f'firmware-schema-v{version}.zip') as archive:
                    archive.extractall(folder)
                path = folder / 'manifest.json'
                source = dict(self.input, manifest_path=str(path), artifact_id=read_json(path)['artifact_id'])
                request = self.dispatch.request(self.flash_run, 'execute', input_data=source)
                with self.assertRaisesRegex(ArtifactError, '(?i)rebuild'):
                    validate_artifact(request)
                with self.assertRaisesRegex(ActionError, '(?i)rebuild'):
                    bind_artifact(self.root, self.dispatch.sdk, path)
                self.assertFalse((self.root / '.vscode/fly-artifact.json').exists())

    def test_tool_check_distinguishes_owned_and_external_without_build(self):
        debug = self.dispatch.select('debug', 'dummy')
        flash_run = self.dispatch.select('flash-run', 'dummy')
        owned, outside, _ = self.debug['debug_profiles']
        self.assertFalse(self.dispatch.check(debug, input_kind='artifact', profile=owned)['available'])
        self.assertTrue(self.dispatch.check(debug, input_kind='artifact', profile=outside)['available'])
        self.assertTrue(self.dispatch.check(flash_run, input_kind='artifact')['available'])
        self.assertFalse((self.root / 'build').exists())

    def test_captured_provider_output_uses_unicode_under_legacy_console_encoding(self):
        script = self.root / self.flash_run['tool_check']
        contents = script.read_text(encoding='utf-8')
        script.write_text('print("离线工具结果")\n' + contents, encoding='utf-8')
        with patch.dict(os.environ, {'PYTHONIOENCODING': 'ascii'}):
            status = self.dispatch.check(self.flash_run, input_kind='artifact')
        self.assertTrue(status['available'])

    def test_flash_profile_requires_explicit_choice(self):
        self.assertEqual(choose_profile(self.debug, input_kind='artifact')['id'], 'owned')
        self.assertEqual(choose_profile(self.debug, profile_id='program')['id'], 'program')
        with self.assertRaises(ActionError):
            choose_profile({'debug_profiles': [self.debug['debug_profiles'][-1]]}, input_kind='artifact')

    def test_failed_pre_action_keeps_exit_code_and_never_launches_gdb(self):
        profile = choose_profile(self.debug, profile_id='program')
        request = self.dispatch.request(self.debug, 'execute', input_data=self.input, options={
            'profile': 'program', 'mode': 'attach', 'server': 'owned', 'client': 'cli',
            'gdb_path': str(self.root / 'gdb'), 'partition': 'APP', 'endpoint': None,
        })
        self.dispatch.flash_run = Mock(side_effect=ActionError('TOOL_FAILED', 'probe failed', exit_code=7))
        with self.assertRaises(ActionError) as error:
            self.dispatch.execute_debug(self.debug, request, profile, self.root / 'app.elf', None, artifact={})
        self.assertEqual(error.exception.exit_code, 7)
        self.dispatch.flash_run.assert_called_once()
        pre_request = self.dispatch.flash_run.call_args[0][1]
        self.assertEqual(pre_request['action'], 'flash-run')
        self.assertEqual(pre_request['provider'], 'dummy')
        self.assertEqual(pre_request['input'], request['input'])
        self.assertNotEqual(pre_request['request_id'], request['request_id'])
        prerequisite = error.exception.data['prerequisite']
        self.assertEqual(prerequisite['action'], 'flash-run')
        self.assertEqual(prerequisite['artifact_id'], self.input['artifact_id'])

    def test_flash_run_lists_both_and_requires_provider_when_ambiguous(self):
        output = StringIO()
        with redirect_stdout(output):
            self.dispatch.list('flash-run', 'default')
        for provider in ('dummy', 'simulator'):
            self.assertIn(f'flash-run default --via {provider}', output.getvalue())
        self.assertNotIn('(default)', output.getvalue())

        with self.assertRaises(ActionError) as error:
            self.dispatch.select('flash-run')
        self.assertEqual(error.exception.code, 'AMBIGUOUS_PROVIDER')
        self.assertEqual(error.exception.exit_code, 2)
        self.assertEqual(self.dispatch.select('flash-run', 'simulator'), self.simulation)

        project_path = self.root / 'fly.project.json'
        write_json(project_path, dict(read_json(project_path), defaults={'flash-run': 'dummy'}))
        dispatch = Dispatcher(self.root, self.dispatch.sdk, build_type='Release')
        self.assertEqual(dispatch.select('flash-run'), self.flash_run)
        self.assertEqual(dispatch.select('flash-run', 'simulator'), self.simulation)

    def test_flash_run_validates_each_providers_artifact_and_runtime(self):
        partitions = [{'name': 'APP', 'address': '0x0', 'sha256': 'b' * 64}]
        artifact = {'partitions': [{'name': 'APP', 'address': '0x0', 'bin': {'sha256': 'b' * 64}}]}
        for action, record_path, virtual_ms in (
            (self.flash_run, None, None),
            (self.simulation, str(self.root / 'simulation.json'), 100),
        ):
            with self.subTest(provider=action['provider']):
                request = self.dispatch.request(action, 'execute', input_data=self.input)
                data = {'artifact_id': self.input['artifact_id'], 'partitions': partitions,
                        'record_path': record_path, 'virtual_ms': virtual_ms}
                response = result(request, data=data)
                self.assertEqual(validate_result(response, request, 0), response)
                with patch.object(self.dispatch, 'invoke', return_value=data):
                    self.assertEqual(self.dispatch.flash_run(action, request, artifact), data)
                for changed in ({'address': '0x4'}, {'sha256': 'c' * 64}):
                    mismatched = dict(data, partitions=[dict(partitions[0], **changed)])
                    with patch.object(self.dispatch, 'invoke', return_value=mismatched):
                        with self.assertRaises(ActionError) as error:
                            self.dispatch.flash_run(action, request, artifact)
                    self.assertEqual(error.exception.code, 'ARTIFACT_MISMATCH')

                for invalid in ({'artifact_id': 'd' * 64}, {'partitions': []},
                                {'record_path': None, 'virtual_ms': 100},
                                {'record_path': str(self.root / 'missing-time.json'), 'virtual_ms': None}):
                    with self.assertRaises(ValueError):
                        validate_result(result(request, data=dict(data, **invalid)), request, 0)

    def test_rejects_unknown_request_field_and_result_mismatch(self):
        request = self.dispatch.request(self.flash_run, 'execute', input_data=self.input)
        path = self.root / 'request.json'
        write_json(path, dict(request, surprise=True))
        with self.assertRaises(ValueError):
            load_request(path)
        failure = result(request, data={'tool_exit_code': 7}, code='TOOL_FAILED', message='probe failed')
        self.assertEqual(validate_result(failure, request, 7), failure)
        with self.assertRaises(ValueError):
            validate_result(failure, request, 0)
        with self.assertRaises(ValueError):
            validate_result(failure, request, 8)

    def test_ide_stop_keeps_session_until_provider_acknowledges(self):
        options = {'profile': 'owned', 'mode': 'attach', 'server': 'owned', 'client': 'ide',
                   'gdb_path': str(self.root / 'gdb'), 'partition': 'APP',
                   'endpoint': {'host': '127.0.0.1', 'port': 3333}}
        request = self.dispatch.request(self.debug, 'execute', input_data=self.input, options=options)
        directory = self.root / 'binding'
        session = self.root / 'session.json'
        write_json(session, {'session_id': 'test'})
        write_json(directory / 'active.json', {'request': request, 'session': str(session)})

        def acknowledge(*args):
            with self.assertRaises(LockBusy):
                with file_lock(directory / 'stop.lock', blocking=False):
                    self.fail('cleanup raced the stop request')

        with patch.object(self.dispatch, '_request_stop', side_effect=acknowledge) as stop:
            self.dispatch.stop_ide(directory)
            stop.assert_called_once()
        with file_lock(directory / 'stop.lock', blocking=False):
            (directory / 'active.json').unlink()
        self.dispatch.stop_ide(directory)

    def test_rejects_wrong_ready_session(self):
        profile = choose_profile(self.debug, input_kind='artifact')
        options = {'profile': 'owned', 'mode': 'attach', 'server': 'owned', 'client': 'ide',
                   'gdb_path': str(self.root / 'gdb'), 'partition': 'APP',
                   'endpoint': {'host': '127.0.0.1', 'port': 3333}}
        request = self.dispatch.request(self.debug, 'execute', input_data=self.input, options=options)
        elf = self.root / 'app.elf'
        session = {
            'schema_version': 1, 'state': 'ready', 'session_id': '5620834b-51d6-4afe-8de7-ded0df1cc143',
            'request_id': request['request_id'], 'provider': request['provider'],
            'board_id': request['board']['id'], 'core_id': request['board']['core_id'],
            'target': request['target'], 'build_type': request['build_type'],
            'profile': options['profile'], 'mode': options['mode'], 'server': options['server'],
            'endpoint': options['endpoint'], 'artifact_id': self.input['artifact_id'],
            'gdb_path': options['gdb_path'], 'elf_path': str(elf), 'debug_file_path': None,
            'partition': options['partition'], 'after_connect': [],
        }
        self.assertEqual(validate_session(session, request, profile, elf, None), session)
        with self.assertRaises(ValueError):
            validate_session(dict(session, after_connect=['continue']), request, profile, elf, None)
        with self.assertRaises(ValueError):
            validate_session(dict(session, endpoint={'host': '127.0.0.1', 'port': 3334}),
                             request, profile, elf, None)

    def test_vscode_keeps_custom_item_with_the_same_name(self):
        path, owners = self.root / 'launch.json', self.root / 'owned.json'
        user = {'name': 'my profile', 'request': 'launch'}
        write_json(path, {'configurations': [user]})
        options = ('0.2.0', 'configurations', 'name')
        write_owned_entries(path, *options, [
            {'name': 'my profile', 'request': 'attach'}, {'name': 'generated', 'request': 'attach'},
        ], owners, 'debug-launch')
        write_owned_entries(path, *options, [], owners, 'debug-launch')
        self.assertEqual(read_json(path)['configurations'], [user])

    def test_archive_rebinding_and_endpoint_change_get_distinct_task_keys(self):
        initial = {'provider': 'dummy', 'options': {'profile': 'owned', 'endpoint': 25000},
                   'input': self.input}
        modified = dict(initial, input=dict(self.input, artifact_id='b' * 64))
        other_endpoint = dict(initial, options=dict(initial['options'], endpoint=25001))
        board = self.dispatch.composition.board.data['board']
        profile = self.debug['debug_profiles'][0]
        keys = {binding_key(item, board, profile, {}) for item in (initial, modified, other_endpoint)}
        self.assertEqual(len(keys), 3)
        self.assertNotIn(binding_key(initial, board, dict(profile, after_connect=['continue']), {}), keys)
        self.assertNotIn(binding_key(initial, board, profile, {'request': 'attach'}), keys)

    def test_stale_ide_binding_requests_regeneration_before_starting_tools(self):
        from build import BuildPaths
        from build_actions import _execute_binding

        paths = BuildPaths(self.dispatch.sdk, self.root)
        write_json(self.root / '.vscode/fly-debug/dummy-owned-123.json',
                   {'provider': 'dummy', 'options': {'profile': 'owned'}})
        with redirect_stdout(StringIO()), self.assertRaisesRegex(ActionError, 'SESSION_MISMATCH.*vscode'):
            _execute_binding(paths, self.dispatch, 'dummy-owned-123')

    def test_configure_cannot_relabel_a_previous_builds_symbols(self):
        elf, debug = self.root / 'app.elf', self.root / 'app.debug'
        elf.write_bytes(b'ELF')
        debug.write_bytes(b'DWARF')
        write_build_symbols(self.root, 'Release', elf, debug)
        verify_build_symbols(self.root, 'Release', elf, debug)
        with self.assertRaisesRegex(ActionError, 'different configuration'):
            verify_build_symbols(self.root, 'Debug', elf, debug)
        elf.write_bytes(b'a different ELF')
        with self.assertRaises(ActionError):
            verify_build_symbols(self.root, 'Release', elf, debug)


if __name__ == '__main__':
    unittest.main()
