import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'python'))

from action_protocol import read_json, write_json
from build import BuildPaths, run_build
from project_ide import write_debug_configs
from vscode_project import workspace_task, write_owned_entries


def fixture_composition(target_kind):
    actions = {}
    if target_kind == 'mcu':
        actions[('flash-run', 'fixture')] = {}
        actions[('debug', 'fixture')] = {'provider': 'fixture', 'debug_profiles': [{
            'id': 'attach', 'input': 'build', 'server': 'owned', 'mode': 'attach',
            'after_connect': [], 'vscode_fragment': 'attach.json',
        }]}
    return SimpleNamespace(
        board=SimpleNamespace(data={'board': {'target_kind': target_kind}}),
        actions=actions,
    )


class VscodeProjectTests(unittest.TestCase):
    def test_owned_entries_update_in_place_and_skip_equal_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            tasks = Path(directory) / 'tasks.json'
            owners = Path(directory) / 'fly-owned.json'
            old = workspace_task('FLY: Configure', ('vscode',))
            other = workspace_task('FLY: Board task', ('flash-run', '--via', 'fixture'))
            user = {'label': 'My command', 'command': 'true'}
            write_json(tasks, {'version': '2.0.0', 'tasks': [old, user, other]})
            write_json(owners, {'base-tasks': [old], 'debug-tasks': [other]})

            updated = workspace_task('FLY: Configure', ('vscode', 'Debug'))
            args = (tasks, '2.0.0', 'tasks', 'label', [updated], owners, 'base-tasks')
            write_owned_entries(*args)
            self.assertEqual(read_json(tasks)['tasks'], [updated, user, other])
            self.assertEqual(read_json(owners), {'base-tasks': [updated], 'debug-tasks': [other]})
            with patch('vscode_project.write_json') as write:
                write_owned_entries(*args)
                write.assert_not_called()

    def test_shared_project_replaces_unbound_generated_tasks_and_keeps_user_entries(self):
        composition = fixture_composition('mcu')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            original, shared = root / 'original', root / 'shared'
            original.mkdir()
            for name in ('build.sh', 'build.bat'):
                (original / name).touch()
            write_json(original / 'attach.json', {'executable': '@FLY_EXECUTABLE@'})

            def generate(project):
                dispatcher = SimpleNamespace(project=project, composition=composition,
                                             gdb=lambda _: '/usr/bin/gdb', require_tools=lambda *args: None)
                build = project / 'build/cmake'
                with patch('project_ide.Dispatcher', return_value=dispatcher):
                    write_json(build / 'actions.json', {'build_type': 'Release', 'target': 'my-app.v2',
                                                        'outputs': {'my-app.v2': 'custom.Release.elf'},
                                                        'elf_path': str(build / 'custom.Release.elf')})
                    write_debug_configs(project, root, build, None)

            generate(original)
            tasks = read_json(original / '.vscode/tasks.json')
            bindings = original / '.vscode/fly-debug'
            baseline = set(bindings.glob('*.json'))
            self.assertEqual(len(baseline), 1)
            self.assertEqual(read_json(next(iter(baseline)))['symbols'],
                             [str(original / 'build/cmake' / name) for name in ('custom.Release.elf', 'my-app.v2.debug')])
            (original / 'defconfig').write_text('# comment only\n')
            (original / 'partitions.json').write_text('{"storage": []}')
            generate(original)
            self.assertEqual(set(bindings.glob('*.json')), baseline)
            self.assertEqual(read_json(original / '.vscode/tasks.json'), tasks)
            debug_tasks = [task for task in tasks['tasks'] if task['args'][0] == 'debug']
            self.assertEqual(len(debug_tasks), 2)
            customized = dict(debug_tasks[0], detail='Keep this edited task')
            user = workspace_task('FLY: fixture test', ('debug', '--via', 'fixture'))
            tasks['tasks'].extend([customized, user])
            write_json(original / '.vscode/tasks.json', tasks)

            shutil.copytree(original, shared, ignore=shutil.ignore_patterns(
                'launch.json', 'settings.json', 'fly-owned.json', 'fly-debug',
            ))
            generate(shared)
            vscode = shared / '.vscode'
            regenerated = read_json(vscode / 'tasks.json')['tasks']
            self.assertIn(customized, regenerated)
            self.assertIn(user, regenerated)
            for task in debug_tasks:
                self.assertNotIn(task, regenerated)
            configs = read_json(vscode / 'launch.json')['configurations']
            self.assertEqual(len(configs), 1)
            tasks_by_label = {task['label']: task for task in regenerated}
            for field in ('preLaunchTask', 'postDebugTask'):
                task = tasks_by_label[configs[0][field]]
                self.assertTrue((vscode / 'fly-debug' / f"{task['args'][-1]}.json").is_file())

            with patch('vscode_project.write_json') as write:
                generate(shared)
                write.assert_not_called()

    def test_alternate_cmake_tree_does_not_replace_default_debug_tasks(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory).resolve()
            for name in ('build.sh', 'build.bat'):
                (project / name).touch()
            write_json(project / 'attach.json', {'executable': '@FLY_EXECUTABLE@'})
            dispatcher = SimpleNamespace(project=project, composition=fixture_composition('mcu'),
                                         gdb=lambda _: '/usr/bin/gdb', require_tools=lambda *args: None)
            default, alt = project / 'build/cmake', project / 'alt'
            vscode = project / '.vscode'

            def configure(build, kind):
                write_json(build / 'actions.json', {'build_type': kind, 'target': 'app', 'outputs': {'app': 'app'},
                                                      'elf_path': str(build / 'app')})
                write_debug_configs(project, project, build, None)
                return read_json(vscode / 'launch.json')['configurations'][0]['executable']

            with patch('project_ide.Dispatcher', return_value=dispatcher):
                self.assertEqual(configure(alt, 'Debug'), str(alt / 'app'))
                self.assertEqual(configure(default, 'Release'), str(default / 'app'))
                tasks = (vscode / 'tasks.json').read_bytes()
                self.assertEqual(configure(alt, 'Debug'), str(default / 'app'))
                self.assertEqual((vscode / 'tasks.json').read_bytes(), tasks)

    def test_build_keeps_complete_merge_snippets_for_commented_workspace_files(self):
        for target_kind in ('host', 'mcu'):
            with self.subTest(target_kind=target_kind), tempfile.TemporaryDirectory() as directory:
                project = Path(directory).resolve()
                paths = BuildPaths(project, project)
                for name in ('build.sh', 'build.bat'):
                    (project / name).touch()
                write_json(project / 'attach.json', {'executable': '@FLY_EXECUTABLE@'})
                write_json(paths.cmake / 'actions.json', {
                    'build_type': 'Debug', 'target': 'app', 'outputs': {'app': 'app'},
                    'elf_path': str(paths.cmake / 'app'),
                })
                vscode = project / '.vscode'
                vscode.mkdir()
                settings = vscode / 'settings.json'
                tasks = vscode / 'tasks.json'
                custom_settings = b'{\n  // Keep custom editor settings\n  "editor.tabSize": 3\n}\n'
                custom_tasks = b'{\n  // Keep local tasks\n  "tasks": [{"label": "My task", "command": "true"}]\n}\n'
                settings.write_bytes(custom_settings)
                tasks.write_bytes(custom_tasks)
                launch = vscode / 'launch.json'
                custom_launch = {'name': 'My debugger'}
                write_json(launch, {'configurations': [custom_launch]})
                composition = fixture_composition(target_kind)
                dispatcher = SimpleNamespace(project=project, composition=composition,
                                             gdb=lambda _: str(project / 'gdb'), require_tools=lambda *args: None)
                compiler = (project / 'gcc').as_posix()
                cmake = (project / 'cmake').as_posix()
                cache = {'CMAKE_C_COMPILER': compiler, 'CMAKE_GENERATOR': 'Unix Makefiles',
                         'CMAKE_COMMAND': cmake}

                def first_configure(*args, **kwargs):
                    write_debug_configs(project, project, paths.cmake, None)
                    return True

                with patch('build.enabled', return_value=False), patch('build.run_cmake'), \
                        patch('build.get_cmake_cache_value', side_effect=lambda _directory, key: cache.get(key)), \
                        patch('project_ide.Dispatcher', return_value=dispatcher), \
                        patch('vscode_project.load_project', return_value=composition):
                    with patch('build.configure_project', side_effect=first_configure):
                        run_build(paths, 'Debug', jobs=1)
                    snippet = read_json(vscode / 'fly-settings.json')
                    self.assertEqual(snippet['cmake.configureSettings']['CMAKE_C_COMPILER'], compiler)
                    self.assertEqual(snippet['cmake.generator'], 'Unix Makefiles')
                    self.assertEqual(snippet['cmake.cmakePath'], cmake)
                    self.assertIn(f'--query-driver={compiler}', snippet['clangd.arguments'])
                    generated = read_json(vscode / 'fly-tasks.json')['tasks']
                    task_commands = {tuple(task['args'][:1]) for task in generated}
                    expected = {('setup',), ('vscode',), ('build',)}
                    if target_kind == 'mcu':
                        expected.update({('make-img',), ('flash-run',), ('debug',)})
                        configs = read_json(launch)['configurations']
                        self.assertIn(custom_launch, configs)
                        attach = next(config for config in configs if config['name'] == 'FLY: fixture attach')
                        for key in ('preLaunchTask', 'postDebugTask'):
                            self.assertIn(attach[key], {task['label'] for task in generated})
                    self.assertEqual(task_commands, expected)
                    with patch('build.configure_project', return_value=False), patch('vscode_project.write_json') as write:
                        run_build(paths, 'Debug', jobs=1)
                        write.assert_not_called()

                self.assertEqual(settings.read_bytes(), custom_settings)
                self.assertEqual(tasks.read_bytes(), custom_tasks)
                self.assertEqual(read_json(vscode / 'fly-settings.json'), snippet)
                self.assertEqual(read_json(vscode / 'fly-tasks.json')['tasks'], generated)


if __name__ == '__main__':
    unittest.main()
