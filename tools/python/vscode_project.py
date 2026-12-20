import json
import os
import sys
from pathlib import Path

from action_protocol import read_json, write_json
from project_actions import action_command
from template_packs import load_project


COMPILER_CACHE_KEYS = ('CMAKE_C_COMPILER', 'CMAKE_CXX_COMPILER', 'CMAKE_ASM_COMPILER')
TOOL_CACHE_KEYS = (*COMPILER_CACHE_KEYS, 'CMAKE_MAKE_PROGRAM', 'Python3_EXECUTABLE')
CLANGD_MANAGED_OPTIONS = ('--compile-commands-dir', '--query-driver')
WORKSPACE_FOLDER = '${workspaceFolder}'
WORKSPACE_BUILD = f'{WORKSPACE_FOLDER}/build/cmake'


def write_json_if_changed(path, value):
    try:
        if read_json(path) == value:
            return
    except (FileNotFoundError, ValueError):
        pass
    write_json(path, value)


def _update_json(path, generated, merge, *, fallback=True):
    try:
        previous = json.loads(path.read_text(encoding='utf-8-sig'))
        updated = merge(previous, generated)
    except FileNotFoundError:
        previous = None
        updated = generated
    except ValueError:
        if fallback:
            snippet = path.with_name(f'fly-{path.name}')
            write_json_if_changed(snippet, generated)
            print(f'Kept {path}. Merge the FLY entries from {snippet}.', file=sys.stderr)
        return False

    if previous != updated:
        write_json(path, updated)
    return True


def _merge_named_entries(existing, generated, key):
    if not isinstance(existing, list) or any(not isinstance(item, dict) for item in existing):
        raise ValueError('Expected an array of objects')

    pending = {item[key]: item for item in generated}
    merged = []
    for item in existing:
        name = item.get(key)
        if isinstance(name, str) and name in pending:
            merged.append(pending.pop(name))
        else:
            merged.append(item)
    return [*merged, *pending.values()]


def write_owned_entries(path, version, kind, key, generated, owners, group, *, recognize_owned=None):
    _write_owned_entry_groups(path, version, kind, key, {group: generated}, owners,
                              recognize_owned=recognize_owned)


def _write_owned_entry_groups(path, version, kind, key, groups, owners, *, recognize_owned=None, fallback=True):
    try:
        state = read_json(owners)
    except (OSError, ValueError):
        state = {}
    if not isinstance(state, dict):
        state = {}
    previous_owned = []
    for group in groups:
        entries = state.get(group)
        if isinstance(entries, list):
            previous_owned.extend(entries)
    accepted = dict(groups)

    def merge(previous, _):
        if not isinstance(previous, dict) or not isinstance(previous.get(kind, []), list):
            raise ValueError(f'Expected a {kind} configuration')
        entries = previous.get(kind, [])
        managed = [isinstance(entry, dict) and isinstance(entry.get(key), str)
                   and (entry in previous_owned or (recognize_owned is not None and recognize_owned(entry)))
                   for entry in entries]
        retained = [entry for entry, owned in zip(entries, managed) if not owned]
        names = {entry[key] for entry in retained
                 if isinstance(entry, dict) and isinstance(entry.get(key), str)}
        user_default_build = any(
            isinstance(entry.get('group'), dict) and entry['group'].get('kind') == 'build'
            and entry['group'].get('isDefault') for entry in retained if isinstance(entry, dict)
        )
        pending = {}
        for group, items in groups.items():
            accepted[group] = []
            for item in items:
                if item[key] in names:
                    print(f'Kept user {kind} entry {item[key]!r} in {path}.', file=sys.stderr)
                    continue
                if item[key] == 'FLY: Build' and user_default_build:
                    item = dict(item, group='build')
                pending[item[key]] = item
                accepted[group].append(item)

        merged = []
        for entry, owned in zip(entries, managed):
            if not owned:
                merged.append(entry)
            elif entry.get(key) in pending:
                merged.append(pending.pop(entry[key]))
        return {'version': version, **previous, kind: [*merged, *pending.values()]}

    proposal = {'version': version, kind: [item for items in groups.values() for item in items]}
    if not _update_json(path, proposal, merge, fallback=fallback):
        return False
    if any(state.get(group) != items for group, items in accepted.items()):
        state.update(accepted)
        write_json(owners, state)
    return True


def workspace_task(label, arguments):
    return {
        'label': label,
        'type': 'process',
        'command': f'{WORKSPACE_FOLDER}/build.sh',
        'args': list(arguments),
        'windows': {'command': 'cmd.exe', 'args': ['/d', '/c', 'build.bat', *arguments]},
        'options': {'cwd': WORKSPACE_FOLDER},
        'problemMatcher': [],
    }


def _base_tasks(project, composition):
    if composition is None:
        composition = load_project(project)
    tasks = [
        workspace_task('FLY: Setup', ('setup',)),
        workspace_task('FLY: Configure', ('vscode',)),
        dict(workspace_task('FLY: Build', ('build',)), group={'kind': 'build', 'isDefault': True}),
    ]
    if composition.board.data['board']['target_kind'] == 'mcu':
        tasks.append(workspace_task('FLY: Make image', ('make-img',)))
    for name, provider in composition.actions:
        if name == 'debug':
            continue
        tasks.append(workspace_task(f'FLY: {name.capitalize()} ({provider})',
                                    (action_command(name), '--via', provider)))
    return tasks


def write_vscode_tasks(project, composition=None, *, debug_tasks=None, recognize_debug_task=None):
    groups = {}
    if (project / 'build.sh').is_file() and (project / 'build.bat').is_file():
        groups['base-tasks'] = _base_tasks(project, composition)
    if debug_tasks is not None:
        groups['debug-tasks'] = debug_tasks
    if not groups:
        return True

    def recognize_owned(task):
        return (any(task in items for items in groups.values())
                or (recognize_debug_task is not None and recognize_debug_task(task)))

    vscode = project / '.vscode'
    # Only the full generation has enough data for a complete merge snippet.
    return _write_owned_entry_groups(vscode / 'tasks.json', '2.0.0', 'tasks', 'label', groups,
                                     vscode / 'fly-owned.json', recognize_owned=recognize_owned,
                                     fallback=debug_tasks is not None)


def _cmake_settings(build_dir):
    return {
        'cmake.sourceDirectory': WORKSPACE_FOLDER,
        'cmake.buildDirectory': build_dir,
        'cmake.useCMakePresets': 'never',
        'cmake.configureOnOpen': False,
        'cmake.configureSettings': {
            'CMAKE_EXPORT_COMPILE_COMMANDS': True,
        },
    }


def write_vscode_scaffold(project, composition=None, *, debug_tasks=(), recognize_debug_task=None):
    write_vscode_tasks(project, composition, debug_tasks=debug_tasks, recognize_debug_task=recognize_debug_task)
    vscode = project / '.vscode'
    settings = vscode / 'settings.json'
    # Keep a merge snippet that may already contain the configured toolchain.
    if not settings.is_file() or not (vscode / 'fly-settings.json').is_file():
        _update_json(settings, _cmake_settings(WORKSPACE_BUILD), lambda previous, _: previous)


def _merge_settings(previous, generated):
    if not isinstance(previous, dict):
        raise ValueError('Expected a workspace settings object')

    updated = {**previous, **generated}
    for key in ('cmake.configureSettings', 'cmake.environment'):
        existing = previous.get(key, {})
        if not isinstance(existing, dict):
            raise ValueError(f'Expected an object for {key}')
        updated[key] = {**existing, **generated[key]}
    updated['cmake.configureSettings'].pop('FLY_PROJECT_DIR', None)

    existing_args = previous.get('clangd.arguments', [])
    if not isinstance(existing_args, list) or any(not isinstance(arg, str) for arg in existing_args):
        raise ValueError('Expected an array of strings for clangd.arguments')

    clangd_args = []
    skip_value = False
    for arg in existing_args:
        if skip_value and not arg.startswith('-'):
            skip_value = False
            continue
        option, equals, _ = arg.partition('=')
        skip_value = option in CLANGD_MANAGED_OPTIONS and not equals
        if option not in CLANGD_MANAGED_OPTIONS:
            clangd_args.append(arg)
    updated['clangd.arguments'] = [*clangd_args, *generated['clangd.arguments']]
    return updated


def _cache_path(cache, key):
    value = cache.get(key)
    if value and not value.endswith('-NOTFOUND') and Path(value).is_absolute():
        return Path(value)
    return None


def write_vscode_project(project, cmake_dir, cache, tool_paths):
    project = Path(project).resolve()
    cmake_dir = Path(cmake_dir).resolve()
    vscode = project / '.vscode'

    tool_executables = {}
    for key in TOOL_CACHE_KEYS:
        path = _cache_path(cache, key)
        if path is not None:
            tool_executables[key] = path

    compiler_drivers = dict.fromkeys(tool_executables[key].as_posix()
                                     for key in COMPILER_CACHE_KEYS if key in tool_executables)
    clangd_args = [f'--compile-commands-dir={cmake_dir.as_posix()}']
    if compiler_drivers:
        clangd_args.append('--query-driver=' + ','.join(compiler_drivers))

    tool_dirs = [str(path.parent) for path in tool_executables.values()]
    gdb = _cache_path(cache, 'CMAKE_GDB')
    if gdb is not None:
        tool_dirs.append(str(gdb.parent))
    path_entries = dict.fromkeys([*map(str, tool_paths), *tool_dirs, '${env:PATH}'])

    build_dir = cmake_dir.as_posix()
    if project in cmake_dir.parents:
        build_dir = f'{WORKSPACE_FOLDER}/{cmake_dir.relative_to(project).as_posix()}'
    settings = _cmake_settings(build_dir)
    settings['cmake.configureSettings'].update({key: path.as_posix() for key, path in tool_executables.items()})
    settings['cmake.environment'] = {'PATH': os.pathsep.join(path_entries)}
    settings['clangd.arguments'] = clangd_args
    if cache.get('CMAKE_GENERATOR'):
        settings['cmake.generator'] = cache['CMAKE_GENERATOR']
    cmake = _cache_path(cache, 'CMAKE_COMMAND')
    if cmake is not None:
        settings['cmake.cmakePath'] = cmake.as_posix()
    _update_json(vscode / 'settings.json', settings, _merge_settings)

    compilers = {language: tool_executables[key].as_posix()
                 for language, key in zip(('C', 'CXX'), COMPILER_CACHE_KEYS) if key in tool_executables}
    if compilers:
        kits = [{'name': 'FLY', 'compilers': compilers}]
        _update_json(vscode / 'cmake-kits.json', kits,
                     lambda previous, generated: _merge_named_entries(previous, generated, 'name'))
