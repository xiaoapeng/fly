import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from action_protocol import ActionError, KEY_PATTERN, string
from arch_registry import for_board, validate_choice
from build_environment import configure_cli_output, prepare_python
from build_actions import MissingPackageTarget, add_commands, execute as execute_action
from build_reporting import built, header
from cmake_package_targets import request as request_package_targets
from firmware_payload import PACKAGE_RECEIPT
from user_guidance import BuildOutput, build_command, describe_failure, emit, enabled, enter_application
from project_actions import build_tree_lock, cmake_value, parse_endpoint, project_fingerprints, read_build_outputs
from project_ide import DEFER_VSCODE
from template_packs import load_project

ENV_PATH_CONFIG_JSON_FILE_PATH = '.PATH.env.json'
GIT_MIRROR_SOURCE_JSON_FILE_PATH = '.git.mirror-source.json'
GIT_MIRROR_SOURCE_JSON_FILE_PATH_INIT = 'resources/git.mirror-source.json'
REQUIRED_CONFIG_ENV_PREFIX = 'FLY_REQUIRED_CONFIG_'
BOOTSTRAP_SECONDS = '_FLY_BOOTSTRAP_SECONDS'


@dataclass(frozen=True)
class BuildPaths:
    sdk: Path
    project: Path
    query_dir: Path = None

    @property
    def output(self):
        return self.project / 'build'

    @property
    def cmake(self):
        return self.query_dir or self.output / 'cmake'

    @property
    def generated(self):
        return self.output / 'config'

    @property
    def config(self):
        return self.generated / '.config'

    @property
    def images(self):
        return self.project / 'image'

    @property
    def mirror(self):
        return self.output / GIT_MIRROR_SOURCE_JSON_FILE_PATH

    def kconfig(self):
        import kconfiglib

        composition = load_project(self.project)
        board = composition.board
        architecture = for_board(self.sdk / 'arch', board.id, board.data['board'])
        os.environ.update(architecture.kconfig_environment())
        requirements = composition.config_requirements
        required_env = {REQUIRED_CONFIG_ENV_PREFIX + key[len('CONFIG_'):]: 'y'
                        for key in requirements}
        previous = {key: os.environ.pop(key) for key in tuple(os.environ)
                    if key.startswith(REQUIRED_CONFIG_ENV_PREFIX)}
        os.environ.update(required_env)
        try:
            kconf = kconfiglib.Kconfig(str(self.project / 'Kconfig'))
        finally:
            for key in required_env:
                os.environ.pop(key, None)
            os.environ.update(previous)
        return kconf, architecture, requirements


def get_cmake_cache_value(build_dir, key):
    cache = build_dir / 'CMakeCache.txt'
    if cache.is_file():
        with cache.open(encoding='utf-8') as f:
            for line in f:
                if line.startswith(f'{key}:'):
                    _, value = line.split('=', 1)
                    return value.strip()
    return None


def write_generated_config(paths, kconf, architecture):
    paths.generated.mkdir(parents=True, exist_ok=True)
    kconf.write_autoconf(str(paths.generated / 'autoconf.h'))
    config = paths.generated / '.config.cmake'
    inputs = set()
    for name in kconf.kconfig_filenames:
        path = Path(kconf.srctree) / name
        inputs.add(path.resolve().as_posix())
        # Replacing a symlink can leave its previous target unchanged.
        if path.is_symlink():
            inputs.add(path.parent.resolve().as_posix())
    lines = ['# CMake config generated from Kconfig',
             f'set(FLY_ARCH_RELATIVE_DIR "{architecture.relative_path}")',
             'set(FLY_KCONFIG_INPUTS', *(f'    {cmake_value(path)}' for path in sorted(inputs)), ')']
    for line in paths.config.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if line and not line.startswith('#'):
            key, value = line.split('=', 1)
            lines.append(f'set({key.strip()} {value.strip()})')
    content = '\n'.join(lines) + '\n'
    if not config.is_file() or config.read_text(encoding='utf-8') != content:
        config.write_text(content, encoding='utf-8')


def _validate_project_config(kconf, architecture, requirements):
    from kconfiglib import BOOL, TRI_TO_STR

    validate_choice(kconf, architecture)
    for key, owners in requirements.items():
        requirement = f'Pack {", ".join(owners)} requires {key}=y'
        symbol = kconf.syms.get(key[len('CONFIG_'):])
        if symbol is None or symbol.orig_type != BOOL:
            raise ValueError(f'{requirement}, but {key} is not a defined boolean Kconfig symbol.')
        if symbol.user_value not in (None, 2):
            requested = TRI_TO_STR[symbol.user_value]
            raise ValueError(f'{requirement}, but the configuration requests {key}={requested}.')
        if symbol.choice is not None:
            other = next((member for member in symbol.choice.syms
                          if member is not symbol and member.user_value == 2), None)
            if other is not None:
                raise ValueError(f'{requirement}, but the configuration requests CONFIG_{other.name}=y.')
        if symbol.str_value != 'y':
            raise ValueError(f'{requirement}, but {key} resolves to {symbol.str_value} '
                             f'for {architecture.id}/{architecture.profile}.')
    for symbol in kconf.unique_defined_syms:
        if symbol.choice is not None and symbol.choice.visibility and symbol.user_value == 2 and not symbol.visibility:
            raise ValueError(f'CONFIG_{symbol.name}=y is unavailable for the selected configuration '
                             f'({architecture.id}/{architecture.profile}).')


def run_loadconfig(paths, input_file):
    kconf, architecture, requirements = paths.kconfig()
    kconf.load_config(str(input_file))
    _validate_project_config(kconf, architecture, requirements)
    paths.config.parent.mkdir(parents=True, exist_ok=True)
    kconf.write_config(str(paths.config))
    write_generated_config(paths, kconf, architecture)
    return kconf


def refresh_config(paths):
    selected = paths.config if paths.config.is_file() else paths.project / 'defconfig'
    return run_loadconfig(paths, selected)


def _prefetch_vendor_archive(paths, kconf, *, guided=False):
    fields = ('LABEL', 'URL', 'SHA256', 'LICENSE_URL')
    symbols = (kconf.syms.get(f'ARCH_VENDOR_ARCHIVE_{field}') for field in fields)
    archive = [sym.str_value if sym is not None else '' for sym in symbols]
    if any(archive):
        from fetch_source_archive import prefetch_licensed_archive

        prefetch_licensed_archive(*archive, cache_dir=paths.sdk / 'dl/archives', guided=guided)


def check_managed_sdk(paths):
    installed = paths.project / 'fly'
    if (not installed.is_symlink() and (installed / '.git/fly-managed').is_file()
            and installed.resolve() == paths.sdk):
        subprocess.run([
            sys.executable, '-B', str(paths.project / 'tools/python/setup_fly.py'), '--check',
        ], cwd=paths.project, check=True)


def run_menuconfig(paths):
    # Windows only needs the optional windows-curses wheel for menuconfig.
    try:
        import menuconfig
    except ImportError as error:
        raise ValueError(
            f'menuconfig UI unavailable ({error}). On Windows run: "{sys.executable}" -m pip install windows-curses'
        ) from error

    refresh_config(paths)
    kconf, _, _ = paths.kconfig()
    # menuconfig writes directly to its input file. Validate the saved copy before
    # replacing the active configuration and its generated outputs.
    with TemporaryDirectory(prefix='menuconfig-', dir=paths.generated) as directory:
        selected = Path(directory) / '.config'
        original_config = paths.config.read_bytes()
        selected.write_bytes(original_config)
        previous = os.environ.get('KCONFIG_CONFIG')
        os.environ['KCONFIG_CONFIG'] = str(selected)
        try:
            menuconfig.menuconfig(kconf)
        finally:
            if previous is None:
                os.environ.pop('KCONFIG_CONFIG', None)
            else:
                os.environ['KCONFIG_CONFIG'] = previous
            # The menu's Save dialog also accepts an explicit output path.
            saved = paths.config.read_bytes() if paths.config.is_file() else None
            if saved != original_config:
                paths.config.write_bytes(original_config)
                if saved is not None:
                    selected.write_bytes(saved)
        run_loadconfig(paths, selected)


def run_saveconfig(paths, output_file):
    if Path(output_file).is_absolute():
        raise ValueError('Use a path relative to the project for saveconfig.')
    if not paths.config.is_file():
        refresh_config(paths)
    kconf, architecture, requirements = paths.kconfig()
    kconf.load_config(str(paths.config))
    _validate_project_config(kconf, architecture, requirements)
    config_file = paths.project / output_file
    kconf.write_min_config(str(config_file))
    print(f'Defconfig saved to: {config_file}')


def run_distclean(paths):
    if paths.output.exists():
        shutil.rmtree(paths.output)


def require_cmake():
    if not shutil.which('cmake'):
        raise ValueError('cmake not installed. Please install cmake first.')


def run_cmake(paths, command, *, output=None, guided=False, receipt=None, defer_vscode=False, query=False):
    # Reconfigure and build with the SDK that launched this command, without
    # persisting an explicit CMake override.
    sdk = paths.sdk.as_posix()
    env = dict(os.environ, FLY_APP_SDK_DIR=sdk, FLY_ROOT=sdk)
    env.pop('_FLY_APPLICATION_LAUNCHER', None)
    env.pop('FLY_INTERACTIVE_BUILD', None)
    env.pop(PACKAGE_RECEIPT, None)
    env.pop(DEFER_VSCODE, None)
    if defer_vscode:
        env[DEFER_VSCODE] = '1'
    if receipt is not None:
        env[PACKAGE_RECEIPT] = str(receipt)
    if guided:
        env['FLY_INTERACTIVE_BUILD'] = '1'
    if query:
        # 查询沿用之前保存的发布版本，不把当前终端的临时覆盖写入缓存。
        version_key = get_cmake_cache_value(paths.cmake, 'FLY_RELEASE_VERSION_ENV')
        if version_key:
            env.pop(version_key, None)
        # 查询只展示结果和警告，配置失败时保留完整的标准输出。
        result = subprocess.run(command, cwd=paths.project, env=env, stdout=subprocess.PIPE,
                                text=True, errors='replace')
        if result.returncode:
            print(result.stdout, end='', file=sys.stderr)
            result.check_returncode()
        return
    if output is None:
        subprocess.run(command, cwd=paths.project, env=env, check=True)
        return
    with subprocess.Popen(command, cwd=paths.project, env=env, stdout=subprocess.PIPE,
                          text=True, errors='replace') as process:
        try:
            for line in process.stdout:
                print(line, end='', flush=True)
                output.read(line)
        except KeyboardInterrupt:
            if process.poll() is None:
                process.terminate()
            raise
        code = process.wait()
        if code:
            raise subprocess.CalledProcessError(code, command)


def configured_sdk_path(build_dir):
    return (get_cmake_cache_value(build_dir, 'FLY_RESOLVED_SDK_DIR')
            or get_cmake_cache_value(build_dir, 'FLY_SDK_DIR'))


def action_index_changed(paths, build_type):
    try:
        composition = load_project(paths.project)
        read_build_outputs(composition, paths.cmake, build_type)
        rules, _ = project_fingerprints(paths.project, composition=composition)
        return get_cmake_cache_value(paths.cmake, 'FLY_PROJECT_RULES_HASH') != rules
    except (OSError, KeyError, TypeError, ValueError):
        return True


def configure_project(paths, build_type=None, *, force=False, guided=False, defer_vscode=False, query=False):
    require_cmake()
    _prefetch_vendor_archive(paths, refresh_config(paths), guided=guided)

    previous_source = get_cmake_cache_value(paths.cmake, 'CMAKE_HOME_DIRECTORY')
    previous_type = get_cmake_cache_value(paths.cmake, 'CMAKE_BUILD_TYPE')
    previous_sdk = configured_sdk_path(paths.cmake)
    retained_override = None
    if previous_source and (
        Path(previous_source).resolve() != paths.project
        or not previous_sdk or Path(previous_sdk).resolve() != paths.sdk
    ):
        if (Path(previous_source).resolve() == paths.project
                and get_cmake_cache_value(paths.cmake, 'FLY_RESOLVED_SDK_DIR')):
            retained_override = get_cmake_cache_value(paths.cmake, 'FLY_SDK_DIR')
        # The CMake cache stores absolute source directories.
        (paths.cmake / 'CMakeCache.txt').unlink()
        cmake_files = paths.cmake / 'CMakeFiles'
        if cmake_files.is_dir():
            shutil.rmtree(cmake_files)

    build_tool = get_cmake_cache_value(paths.cmake, 'CMAKE_MAKE_PROGRAM')
    build_program = Path(build_tool).stem if build_tool else ''
    build_type = build_type or previous_type or 'Release'
    version_key = get_cmake_cache_value(paths.cmake, 'FLY_RELEASE_VERSION_ENV')
    configure = (
        (version_key and version_key in os.environ
         and os.environ[version_key] != get_cmake_cache_value(paths.cmake, version_key))
        or query or force or not build_tool or previous_type != build_type
        or (build_program == 'ninja' and not (paths.cmake / 'build.ninja').is_file())
        or (build_program in ('make', 'gmake') and not (paths.cmake / 'Makefile').is_file())
        or not (paths.cmake / 'compile_commands.json').is_file()
        or get_cmake_cache_value(paths.cmake, 'Python3_EXECUTABLE') != Path(sys.executable).as_posix()
        or action_index_changed(paths, build_type)
    )

    if configure:
        # 首次配置就记录自定义目标，避免首次打包重新求值应用的环境变量。
        request_package_targets(paths.cmake)
        command = ['cmake', '-S', str(paths.project), '-B', str(paths.cmake)]
        if not query or paths.query_dir:
            command.extend([
                f'-DCMAKE_BUILD_TYPE:STRING={build_type}',
                '-DCMAKE_EXPORT_COMPILE_COMMANDS:BOOL=TRUE',
                f'-DPython3_EXECUTABLE:FILEPATH={sys.executable}',
            ])
        if retained_override:
            command.append(f'-DFLY_SDK_DIR:PATH={retained_override}')
        if not build_tool and not os.environ.get('CMAKE_GENERATOR') and (
                platform.system() == 'Windows' or not shutil.which('make') and shutil.which('ninja')):
            if shutil.which('ninja'):
                command.extend(['-G', 'Ninja'])
            elif shutil.which('make'):
                command.extend(['-G', 'Unix Makefiles'])
            else:
                raise ValueError('No build tool found. Please install ninja or make.')
        if guided:
            emit(f'Configure · {build_type}')
        run_cmake(paths, command, guided=guided, defer_vscode=defer_vscode or query, query=query)
    return configure


def update_vscode(paths, tool_paths):
    from vscode_project import write_vscode_project

    keys = (
        'CMAKE_GENERATOR', 'CMAKE_C_COMPILER', 'CMAKE_CXX_COMPILER',
        'CMAKE_ASM_COMPILER', 'CMAKE_MAKE_PROGRAM', 'CMAKE_GDB',
        'Python3_EXECUTABLE', 'CMAKE_COMMAND',
    )
    cache = {key: get_cmake_cache_value(paths.cmake, key) for key in keys}
    write_vscode_project(paths.project, paths.cmake, cache, tool_paths)


def run_build(paths, build_type=None, jobs=None, tool_paths=(), *, started=None):
    if started is None:
        started = monotonic()
    guided = enabled()
    composition = load_project(paths.project) if guided else None
    try:
        configured = configure_project(paths, build_type, guided=guided)
    except (OSError, ValueError, subprocess.CalledProcessError):
        emit('Could not configure the build. Check the configuration or toolchain diagnostic above.')
        raise
    if (paths.project / 'build.sh').is_file() or (paths.project / 'build.bat').is_file():
        try:
            update_vscode(paths, tool_paths)
            vscode = paths.project / '.vscode'
            if not configured:
                from vscode_project import write_vscode_tasks

                if (not (vscode / 'launch.json').is_file() or not (vscode / 'tasks.json').is_file()
                        or not write_vscode_tasks(paths.project, composition)):
                    from project_ide import write_debug_configs

                    write_debug_configs(paths.project, paths.sdk, paths.cmake,
                                        get_cmake_cache_value(paths.cmake, 'CMAKE_GDB'))
        except (OSError, ValueError) as error:
            print(f'Could not update VS Code configuration: {error}', file=sys.stderr)
    jobs = jobs if jobs is not None else (os.cpu_count() or 1)
    output = BuildOutput() if guided else None
    if guided:
        emit('Build · running the configured build')
    try:
        run_cmake(paths, [
            'cmake', '--build', str(paths.cmake), '--target', 'all', f'-j{jobs}', '--',
        ], output=output, guided=guided)
    except subprocess.CalledProcessError:
        if output and output.stage:
            emit(f'Native build failed. Last reported stage: {output.stage}.')
        raise
    if guided:
        built(paths, composition, output, get_cmake_cache_value, started)


def check_build_tree(paths):
    if not (paths.cmake / 'CMakeCache.txt').is_file():
        raise ValueError('Build directory is not configured. Run build first.')
    configured_sdk = configured_sdk_path(paths.cmake)
    configured_project = get_cmake_cache_value(paths.cmake, 'CMAKE_HOME_DIRECTORY')
    if not configured_sdk or Path(configured_sdk).resolve() != paths.sdk:
        raise ValueError('The FLY SDK location changed. Check your SDK selection and save any -D options '
                         'before reconfiguring or rebuilding.')
    if not configured_project or Path(configured_project).resolve() != paths.project:
        raise ValueError('The project location changed. Run build first.')


def run_target(paths, target, *, output=None, guided=False, receipt=None):
    require_cmake()
    check_build_tree(paths)
    run_cmake(paths, ['cmake', '--build', str(paths.cmake), '--target', target],
              output=output, guided=guided, receipt=receipt)


def run_append_path_env(source_dir, env_path):
    env_PATH_data = []
    env_path = os.path.abspath(env_path)
    env_path_config_json_path = f"{source_dir}/{ENV_PATH_CONFIG_JSON_FILE_PATH}"
    if not os.path.exists(env_path):
        print(f"Path does not exist: {env_path}")
        sys.exit(1)
    if os.path.exists(env_path_config_json_path):
        with open(env_path_config_json_path, 'r') as f:
            env_PATH_data = json.load(f)
    env_PATH_data.append(env_path)
    with open(env_path_config_json_path, 'w') as f:
        json.dump(env_PATH_data, f, indent=4)

def run_package_mirror(paths, list=False, enable=None, disable=None, update=False):
    from fetch_git_project import MirrorSourceManager, mirror_config_lock
    from git_source_cache import write_if_changed

    with mirror_config_lock(paths.mirror):
        if not paths.mirror.is_file():
            source = paths.sdk / GIT_MIRROR_SOURCE_JSON_FILE_PATH_INIT
            write_if_changed(paths.mirror, source.read_text(encoding='utf-8'))
            print(f"Mirror source config initialized: {paths.mirror}")

        mirror_sources = json.loads(paths.mirror.read_text(encoding='utf-8'))
        changed = False
        for item in mirror_sources:
            name = item['name']
            toggled = name in (enable, disable)
            if toggled:
                item['enable'] = name != disable
                changed = True
            if list or toggled:
                state = 'enable' if item['enable'] else 'disable'
                print(f"{name:<40} [{state:<7}]")

        if changed:
            write_if_changed(paths.mirror, json.dumps(mirror_sources, ensure_ascii=False, indent=4))
        if update:
            manager = MirrorSourceManager(paths.mirror)
            manager.find_best_mirror_source(force_update=True)


def load_env(source_dir):
    path_config = source_dir / ENV_PATH_CONFIG_JSON_FILE_PATH
    if not path_config.is_file():
        return []
    tool_paths = json.loads(path_config.read_text(encoding='utf-8'))
    os.environ['PATH'] = os.pathsep.join([*tool_paths, os.environ.get('PATH', '')])
    return tool_paths


def main():
    started = monotonic()
    continuation = os.environ.pop(BOOTSTRAP_SECONDS, None)
    try:
        bootstrap = float(continuation or '0')
        if 0 <= bootstrap < 86400:
            started -= bootstrap
    except ValueError:
        pass
    configure_cli_output()
    parser = argparse.ArgumentParser(
        prog=build_command(),
        description='Build a FLY application. With no command, run build.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=('Launcher commands:\n'
                '  %(prog)s setup    Install or check the SDK specified by fly.lock.\n'
                '  %(prog)s doctor   Check local prerequisites offline.'),
    )
    parser.add_argument('--project-dir', type=Path, required=True, help=argparse.SUPPRESS)

    subparsers = parser.add_subparsers(dest='command', title='commands', metavar='[COMMAND]')
    # CMake 单独调用 prepare，应用启动器无需展示它。
    subparsers.add_parser('prepare')
    components_help = 'Configure the project and list linkable fly:: targets without compiling.'
    subparsers.add_parser('components', help=components_help, description=components_help)
    partitions_help = 'Validate partitions.json and show the Flash layout without building.'
    subparsers.add_parser('partitions', help=partitions_help, description=partitions_help)

    # Subparser for menuconfig
    parser_menuconfig = subparsers.add_parser('menuconfig', help='Open menuconfig UI.')

    # Subparser for saveconfig
    parser_saveconfig = subparsers.add_parser('saveconfig', help='Save current config as a minimal file.')
    parser_saveconfig.add_argument('savefile_name', type=str,nargs='?', default="defconfig", help='Output filename (default: defconfig).')

    # Subparser for loadconfig
    parser_loadconfig = subparsers.add_parser('loadconfig', help='Load config file.')
    parser_loadconfig.add_argument('loadfile_name', type=str, help='Input config filepath.')

    # clean
    parser_clean = subparsers.add_parser('clean', help='Clean build outputs (keep config).')

    # distclean 
    parser_distclean = subparsers.add_parser('distclean', help='Delete build and generated configs, keeping top-level image packages.')

    add_commands(subparsers)

    # Subparser for build
    parser_build = subparsers.add_parser('build', help='Build project.')
    parser_build.add_argument('build_type', type=str, nargs='?', default=None, help='Build type (e.g. Debug/Release/MinSizeRel).')
    parser_build.add_argument('-j', '--jobs', type=int, default=argparse.SUPPRESS, help='Number of parallel jobs.')
    parser.add_argument('-j', '--jobs', type=int, default=os.cpu_count(), help='Number of parallel jobs.')

    parser_vscode = subparsers.add_parser('vscode', help='Configure the project and generate VS Code settings.')
    parser_vscode.add_argument('build_type', nargs='?', help='CMake build type, for example Debug or Release.')
    parser_vscode.add_argument('--artifact', type=Path, help='Bind archive debug to this manifest.json.')
    parser_vscode.add_argument('--endpoint', type=parse_endpoint, help='Enable external GDB profiles at HOST:PORT.')

    # Subparser for package_update <pack_name> -l --list 
    parser_package_update = subparsers.add_parser('package_update', help='Update package dependencies.')
    parser_package_update.add_argument('pack_name', type=str, nargs='?', default='all', help='Package name (default: all).')
    parser_package_update.add_argument('-l', '--list', action='store_true', help='List updatable dependency packages.')

    # Subparser for package_mirror [-l,--list] [-e,--enable <name>] [-d,--disable <name>] [-u,--update]
    parser_package_mirror = subparsers.add_parser('package_mirror', help='Manage package mirror source settings.')
    parser_package_mirror.add_argument('-l', '--list', action='store_true', help='List mirror source status.')
    parser_package_mirror.add_argument('-e', '--enable', type=str, nargs='?', default=None, help='Enable specified mirror source.')
    parser_package_mirror.add_argument('-d', '--disable', type=str, nargs='?', default=None, help='Disable specified mirror source.')
    parser_package_mirror.add_argument('-u', '--update', action='store_true', help='Refresh mirror benchmark and best source.')

    # Add the PATH environment variable
    parser_add_path = subparsers.add_parser('add_path_env', help='Append path to FLY PATH config.')
    parser_add_path.add_argument('env_path', type=str, help='Path to append.')

    args = parser.parse_args()
    sdk = Path(__file__).resolve().parents[2]
    paths = BuildPaths(sdk, args.project_dir.resolve())
    if paths.project == sdk:
        parser.error('Specify an application directory. Use fly.sh or fly.bat new to create one.')
    if not (paths.project / 'Kconfig').is_file() or not (paths.project / 'CMakeLists.txt').is_file():
        parser.error(f'A FLY application requires Kconfig and CMakeLists.txt in {paths.project}')
    if not (paths.project / 'fly.project.json').is_file():
        parser.error('No fly.project.json. Generate a project with fly.sh new or fly.bat new.')

    os.environ['FLY_SDK_DIR'] = sdk.as_posix()
    os.environ['PYTHONDONTWRITEBYTECODE'] = '1'

    display_command = args.command or 'build'
    display_args = sys.argv[sys.argv.index(args.command) + 1:] if args.command in sys.argv else []

    def report_failure(error):
        if (isinstance(error, MissingPackageTarget)
                or display_command == 'make-img' and getattr(error, 'code', None) == 'AMBIGUOUS_PROVIDER'):
            return
        if ((display_command == 'build' or display_command == 'make-img' and not args.list)
                and enabled()):
            try:
                describe_failure(display_command, display_args, started, error)
            except ValueError:
                pass

    try:
        launch_dir = Path.cwd()
        enter_application(paths.project, launch_dir)
        os.chdir(paths.project)
        if args.command == 'partitions':
            return subprocess.call([sys.executable, sdk / 'tools/python/partitions.py', '--project', paths.project])
        tool_paths = load_env(paths.sdk)
        if args.command == 'distclean':
            with build_tree_lock(paths.project):
                run_distclean(paths)
            return 0
        if args.command == 'add_path_env':
            run_append_path_env(sdk, args.env_path)
            return 0
        if args.command == 'rttlog':
            print('rttlog is deprecated. Use ./build.sh log instead.', file=sys.stderr)
        if (args.command in ('capabilities', 'flash-run', 'log', 'debug', 'rttlog')
                or args.command == 'make-img' and not args.list and args.artifact is not None):
            run_project_action(paths, args, started=started)
            return 0

        if args.command == 'prepare':
            check_managed_sdk(paths)
        if (continuation is None and enabled() and display_command in ('build', 'make-img')):
            try:
                composition = load_project(paths.project)
            except (OSError, ValueError):
                # The usual configuration path reports what could not be loaded.
                pass
            else:
                build_type = (getattr(args, 'build_type', None)
                              or get_cmake_cache_value(paths.cmake, 'CMAKE_BUILD_TYPE') or 'Release')
                header(composition, paths.project, build_type)
        interpreter = prepare_python(paths.sdk, output=sys.stderr if args.command == 'prepare' else None,
                                     guided=display_command in ('build', 'make-img') and enabled(),
                                     project_name=paths.project.name)
        if interpreter is not None:
            child_env = dict(os.environ)
            if display_command in ('build', 'make-img') and enabled():
                child_env[BOOTSTRAP_SECONDS] = str(monotonic() - started)
            return subprocess.call([str(interpreter), '-B', str(Path(__file__).resolve()), *sys.argv[1:]],
                                   cwd=launch_dir, env=child_env)

        import kconfiglib

        try:
            run_command(paths, args, tool_paths, started=started)
        except kconfiglib.KconfigError as error:
            raise ValueError(str(error)) from error
    except ActionError as error:
        print(f'Error: {error}', file=sys.stderr)
        report_failure(error)
        return error.exit_code
    except KeyboardInterrupt:
        print('Cancelled.', file=sys.stderr)
        return 130
    except (OSError, ValueError) as error:
        print(f'Error: {error}', file=sys.stderr)
        report_failure(error)
        return 1
    except subprocess.CalledProcessError as error:
        print(f'Build command failed with exit code {error.returncode}', file=sys.stderr)
        report_failure(error)
        return error.returncode
    return 0


def run_project_action(paths, args, *, started=None):
    execute_action(paths, args, cache=get_cmake_cache_value,
                   configure=configure_project, build_target=run_target, started=started)


def run_command(paths, args, tool_paths, *, started=None):
    if args.command == 'prepare':
        refresh_config(paths)
        print(Path(sys.executable).as_posix())
        return
    if args.command == 'components' or (args.command == 'make-img' and args.list):
        with build_tree_lock(paths.project):
            run_query(paths, args)
        return
    if args.command == 'make-img':
        run_project_action(paths, args, started=started)
        return
    with build_tree_lock(paths.project):
        run_build_command(paths, args, tool_paths, started=started)


def run_query(paths, args):
    current = get_cmake_cache_value(paths.cmake, 'CMAKE_BUILD_TYPE')
    if (paths.cmake / 'CMakeCache.txt').is_file():
        check_build_tree(paths)
    requested = getattr(args, 'build_type', None)
    build_type = string(requested or current or 'Release', 'build type', pattern=KEY_PATTERN)
    # 首次查询和跨类型查询都不能改变下一次构建的默认类型。
    if current and current != build_type:
        print(f'Querying {build_type} with project defaults, without {current} cache overrides.', file=sys.stderr)
    with (TemporaryDirectory(prefix='fly-query-') if current != build_type else nullcontext()) as temp:
        if temp:
            paths = BuildPaths(paths.sdk, paths.project, Path(temp).resolve())
        configure_project(paths, build_type, query=True)
        if args.command == 'make-img':
            run_project_action(paths, args)
            return
        components = get_cmake_cache_value(paths.cmake, 'FLY_COMPONENTS')
        if not components:
            raise ValueError('CMake did not register any FLY components.')
        print('Available components')
        for component in sorted(components.split(';')):
            print(f'  {component}')


def run_build_command(paths, args, tool_paths, *, started=None):
    if args.command == 'menuconfig':
        run_menuconfig(paths)
    elif args.command == 'saveconfig':
        run_saveconfig(paths, args.savefile_name)
    elif args.command == 'loadconfig':
        run_loadconfig(paths, args.loadfile_name)
    elif args.command == 'clean':
        require_cmake()
        if (paths.cmake / 'CMakeCache.txt').is_file():
            run_target(paths, 'clean')
    elif args.command == 'package_update':
        target = 'show_list' if args.list else args.pack_name
        run_target(paths, f'package_update_{target}')
    elif args.command == 'package_mirror':
        run_package_mirror(paths, args.list, args.enable, args.disable, args.update)
    elif args.command == 'vscode':
        from project_ide import bind_artifact, write_debug_configs
        from vscode_project import write_json_if_changed

        if args.artifact is not None:
            bind_artifact(paths.project, paths.sdk, args.artifact)
        if args.endpoint is not None:
            write_json_if_changed(paths.project / '.vscode/fly-debug-endpoint.json', args.endpoint)
        configure_project(paths, args.build_type, force=True, defer_vscode=True)
        update_vscode(paths, tool_paths)
        write_debug_configs(paths.project, paths.sdk, paths.cmake,
                            get_cmake_cache_value(paths.cmake, 'CMAKE_GDB'))
    else:
        run_build(paths, getattr(args, 'build_type', None), args.jobs, tool_paths, started=started)


if __name__ == '__main__':
    sys.exit(main())
