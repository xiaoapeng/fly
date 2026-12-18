import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'python'))

from action_protocol import read_json, write_json
from project_ide import write_debug_configs
from vscode_project import workspace_task, write_owned_entries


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
        composition = SimpleNamespace(
            board=SimpleNamespace(data={'board': {'target_kind': 'mcu'}}),
            app=SimpleNamespace(data={'app': {'firmware_target': 'app'}}),
            actions={('debug', 'fixture'): {'provider': 'fixture', 'debug_profiles': [{
                'id': 'attach', 'input': 'build', 'server': 'owned', 'mode': 'attach',
                'after_connect': [], 'vscode_fragment': 'attach.json',
            }]}},
        )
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
                    write_debug_configs(project, root, build, None, build_type='Release', elf=build / 'app')

            generate(original)
            tasks = read_json(original / '.vscode/tasks.json')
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


if __name__ == '__main__':
    unittest.main()
