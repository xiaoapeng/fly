"""Inspect local FLY prerequisites without preparing or running a project."""

import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, time

from action_protocol import ActionError, read_json, validate_result, write_json
from arch_registry import ArchitectureSelection, discover, for_board
from build import BuildPaths, configured_sdk_path, get_cmake_cache_value, load_env
from build_environment import DEPENDENCIES, configure_cli_output
from project_actions import Dispatcher, sdk_python_sources, stage_sdk_provider
from provider_runtime import executable, materialized
from template_packs import PACKAGE_ID, discover as discover_packs, local_path, matches, read_pack


SDK = Path(__file__).resolve().parents[2]
MIN_CMAKE = (3, 21)
CMAKE_VERSION_TIMEOUT = 6
COMPILER_VERSION_TIMEOUT = 6
C_SOURCE = '''#include <stdint.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv) {
    uint32_t length = (uint32_t)strlen(argv[0]) + (uint32_t)argc;
    return (int)strtol(argv[0], 0, 10) + (int)length;
}
'''


class ProbeTimeout(ValueError):
    pass


class Probes:
    def __init__(self, directory, deadline):
        self.directory = directory
        self.deadline = deadline

    def run(self, command, *, timeout=2, env=None):
        remaining = self.deadline - monotonic()
        if remaining <= 0:
            raise ProbeTimeout(f'local checks exceeded their time budget ({command[0]})')
        process = subprocess.Popen(
            [str(part) for part in command], cwd=self.directory,
            env=dict(env if env is not None else os.environ,
                     TMPDIR=str(self.directory), TEMP=str(self.directory), TMP=str(self.directory)),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, errors='replace', start_new_session=os.name != 'nt',
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0,
        )
        try:
            output, _ = process.communicate(timeout=min(timeout, remaining))
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as error:
            if os.name == 'nt':
                taskkill = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/taskkill.exe'
                try:
                    subprocess.run([str(taskkill), '/T', '/F', '/PID', str(process.pid)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=0.75)
                except (OSError, subprocess.TimeoutExpired):
                    pass
                if process.poll() is None:
                    process.kill()
            else:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            try:
                process.wait(timeout=0.75)
            except subprocess.TimeoutExpired:
                if isinstance(error, KeyboardInterrupt):
                    raise error
                raise ProbeTimeout(f'{command[0]} exceeded its deadline and did not confirm termination') from error
            process.stdout.close()
            if isinstance(error, KeyboardInterrupt):
                raise
            raise ProbeTimeout(f'{command[0]} did not respond before its probe deadline') from error
        return process.returncode, output.strip()


@contextmanager
def probe_workspace(seconds):
    with TemporaryDirectory(prefix='fly-doctor-') as directory:
        yield Probes(Path(directory), monotonic() + seconds)


def _check_sdk_action(probes, dispatcher, action, target, input_kind, profile, input_data=None):
    provider, name = action['provider'], action['name']
    pack = next((pack for pack in dispatcher.composition.packs if action in pack.data.get('actions', [])), None)
    if pack is None or 'tool_check' not in action:
        return None
    # The SDK records audited implementations separately from package metadata.
    # An extension cannot authorize its own executable check by declaring it.
    approval = local_path(dispatcher.sdk, 'tools/python/doctor-audited-packs.json', pack.path)
    if not approval.is_file():
        return None
    approved_packs = read_json(approval)
    if not isinstance(approved_packs, list) or not all(
            matches(PACKAGE_ID, item) and item.startswith('tool/') for item in approved_packs):
        raise ValueError(f'Invalid audit registry {approval}. Restore its list of audited tool pack IDs.')
    if pack.id not in approved_packs:
        return None
    registry = dispatcher.sdk / 'templates/tools'
    sdk_manifest = local_path(registry, pack.id.split('/', 1)[1] + '/pack.json', pack.path)
    if not sdk_manifest.is_file():
        return None
    trusted = read_pack(sdk_manifest)
    sdk_action = next((entry for entry in trusted.data.get('actions', [])
                       if entry['name'] == name and entry['provider'] == provider), None)
    if (trusted.id != pack.id or sdk_action is None or not sdk_action.get('offline_check') or
            any(action.get(key) != sdk_action.get(key) for key in ('handler', 'tool_check'))):
        return None

    # The application may edit its scripts. Run only the trusted SDK copies
    # explicitly declared by the pack, with the application's declarative data.
    package_dir, python_sources = sdk_python_sources(trusted)
    try:
        script = Path(action['tool_check']).relative_to(package_dir)
    except ValueError:
        return None
    if script not in python_sources:
        return None
    for relative, source in python_sources.items():
        installed = dispatcher.project / package_dir / relative
        if not installed.is_file():
            return None
        if installed.read_bytes().replace(b'\r\n', b'\n') != source.read_bytes().replace(b'\r\n', b'\n'):
            return None
    with TemporaryDirectory(prefix=f'{provider}-', dir=probes.directory) as directory:
        scratch = Path(directory)
        stage_sdk_provider(scratch, python_sources, pack)
        request = dispatcher.request(action, 'check', target=target, input_data=input_data, options={
            **({'input_kind': input_kind} if input_kind is not None else {}),
            **({'profile': profile['id']} if profile is not None else {}),
        })
        request_path, result_path = scratch / 'request.json', scratch / 'result.json'
        write_json(request_path, request)
        rc, output = probes.run(
            [sys.executable, '-I', '-B', '-c',
             'import runpy, sys; script = sys.argv[1]; sys.argv.pop(1); '
             'sys.path.insert(0, sys.argv.pop(1)); runpy.run_path(script, run_name="__main__")',
             scratch / script, scratch, '--request', request_path, '--result', result_path],
            env=dict(os.environ, FLY_SDK_DIR=str(dispatcher.sdk)),
        )
        try:
            result = validate_result(read_json(result_path), request, rc)
        except (OSError, ValueError) as error:
            raise ValueError(f'{provider} offline check failed ({output or error})') from error
        if result['status'] != 'ok':
            raise ValueError(result['message'])
        missing = result['data']['missing']
    if profile and 'pre_action' in profile:
        prerequisite = profile['pre_action']
        selected = dispatcher.select(prerequisite['action'], prerequisite['provider'])
        result = _check_sdk_action(probes, dispatcher, selected, target, 'artifact', None)
        if result is None:
            return None
        missing.extend(result['missing'])
    return {'available': not missing, 'missing': missing}


def check_offline(dispatcher, action, *, target, input_kind=None, profile=None, input_data=None):
    """Check an SDK built-in without running any code from the application."""
    with probe_workspace(2) as probes:
        return _check_sdk_action(probes, dispatcher, action, target, input_kind, profile, input_data)


def first_line(output):
    return output.splitlines()[0] if output else 'no details from the program'


def candidate_path(name):
    search = [Path(name)] if os.path.dirname(name) else [
        Path(entry) / name for entry in os.get_exec_path()
    ]
    for path in search:
        for suffix in (('', '.exe') if os.name == 'nt' else ('',)):
            candidate = path.with_name(path.name + suffix)
            if candidate.is_file():
                return candidate.absolute()
    return None


def version_check(probes, name, *, minimum=None, timeout=2):
    path = shutil.which(name)
    if not path:
        candidate = candidate_path(name)
        if candidate:
            raise ValueError(f'{candidate} cannot execute')
        raise ValueError(f'{name} was not found in PATH')
    path = os.path.abspath(path)
    status, output = probes.run([path, '--version'], timeout=timeout)
    if status:
        raise ValueError(f'{path} could not run: {first_line(output)}')
    if minimum:
        number = re.search(r'\bversion\s+(\d+)\.(\d+)', output)
        if not number:
            raise ProbeTimeout(f'could not determine the version of {path}')
        if tuple(map(int, number.groups())) < minimum:
            raise ValueError(f'{path} requires version {".".join(map(str, minimum))} or later ({first_line(output)})')
    return f'{first_line(output)} at {path}'


def cmake_check(probes):
    started = monotonic()
    try:
        # A cold start can exceed the short probe limit on CI runners.
        detail = version_check(probes, 'cmake', minimum=MIN_CMAKE, timeout=CMAKE_VERSION_TIMEOUT)
    except ProbeTimeout as error:
        raise ProbeTimeout(f'{error} ({monotonic() - started:.2f}s checking version)') from error
    return 'OK', f'{detail} ({monotonic() - started:.2f}s checking version)'


def python_check(probes, sdk, build_python=None):
    active = Path(build_python or sys.executable)
    venv = sdk / '.venv'
    venv_python = venv / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    command = f'import sys\nif sys.version_info < (3, 8): sys.exit(1)\nimport {", ".join(DEPENDENCIES)}'
    usable = None
    uncertainties = []
    candidates = [(venv_python, ['-I']), (active, [])]
    for name in ('python3', 'python'):
        program = shutil.which(name)
        if program:
            alternative = Path(program).absolute()
            if all(alternative != path for path, _ in candidates):
                candidates.append((alternative, []))
    for python, flags in candidates:
        if not python.is_file():
            continue
        try:
            status, _ = probes.run([python, '-B', *flags, '-c', command])
        except (ProbeTimeout, OSError) as error:
            uncertainties.append(str(error))
            continue
        if not status:
            usable = python
            break
    if usable in (venv_python, active):
        if os.name == 'nt':
            try:
                status, _ = probes.run([usable, '-B', '-c', 'import curses'])
            except (OSError, ProbeTimeout):
                status = 1
            if status:
                print('[INFO] Interactive menu: install windows-curses in the build interpreter if needed.', flush=True)
        return 'OK', f'{", ".join(DEPENDENCIES)} available in {usable}'
    recovery = (f'Set FLY_PYTHON to {usable} to select the prepared interpreter.' if usable else
                'Select an interpreter with the dependencies or enable automatic preparation.')
    if uncertainties:
        raise ProbeTimeout('; '.join(uncertainties))
    if os.environ.get('FLY_AUTO_SETUP_PY', '1') != '1':
        raise ValueError(f'{", ".join(DEPENDENCIES)} missing from the selected interpreter {active}; '
                         f'automatic preparation is disabled. {recovery}')
    cache = sdk / '.cache'
    lock = cache / 'python-venv.lock'
    if ((cache.exists() and (not cache.is_dir() or not os.access(cache, os.W_OK))) or
            (lock.exists() and (not lock.is_file() or not os.access(lock, os.W_OK))) or
            (not cache.exists() and not os.access(sdk, os.W_OK))):
        raise ValueError(f'Cannot use the local Python preparation lock at {lock}. {recovery}')
    destination = venv if venv.exists() else sdk
    if ((venv.exists() and not venv.is_dir()) or
            not os.access(destination, os.W_OK) or
            (not venv_python.is_file() and os.path.lexists(venv_python))):
        raise ValueError(f'Cannot prepare the SDK Python environment at {venv}. {recovery}')
    if venv_python.is_file():
        status, _ = probes.run([venv_python, '-B', '-I', '-c', 'import sys; sys.exit(sys.version_info < (3, 8))'])
        if status:
            raise ValueError(f'SDK environment at {venv} needs Python 3.8 or later. Move it aside and retry.')
        python = venv_python
    else:
        scratch_venv = probes.directory / 'python-venv'
        status, output = probes.run([active, '-B', '-I', '-m', 'venv', '--without-pip', scratch_venv], timeout=4)
        if status:
            raise ValueError(f'Cannot create a test virtual environment: {first_line(output)}. Install Python venv support.')
        python = scratch_venv / venv_python.relative_to(venv)
    status, _ = probes.run([python, '-B', '-I', '-m', 'pip', '--version'])
    if status:
        status, output = probes.run([python, '-B', '-I', '-m', 'ensurepip', '--version'])
        if status:
            raise ValueError(f'Cannot prepare pip for {venv}: {first_line(output)}. Install Python venv and pip support.')
    return 'PENDING', f'{", ".join(DEPENDENCIES)} need automatic preparation on first build; network not checked'


def same_program(first, second):
    try:
        return os.path.samefile(first, second)
    except OSError:
        return Path(first).resolve() == Path(second).resolve()


class Report:
    def __init__(self):
        self.failed = False
        self.pending = False

    def line(self, status, name, detail):
        print(f'[{status}] {name}: {detail}', flush=True)

    def inspect(self, name, check, *, required=True):
        try:
            status, detail = check()
        except ProbeTimeout as error:
            status, detail = 'UNVERIFIED', str(error)
        except (OSError, ValueError) as error:
            status, detail = ('FAIL' if required else 'WARN'), str(error)
        self.line(status, name, detail)
        self.failed |= required and status in ('FAIL', 'UNVERIFIED')
        self.pending |= required and status == 'PENDING'
        return status in ('OK', 'PENDING')

    def finish(self, task):
        state = ('blocked or unverified' if self.failed else
                 'met; Python packages pending (network not checked)' if self.pending else 'met')
        print(f'{task} prerequisites {state}.', flush=True)
        return int(self.failed)


def _effective_cache(paths):
    if not paths:
        return None
    source = get_cmake_cache_value(paths.cmake, 'CMAKE_HOME_DIRECTORY')
    sdk = configured_sdk_path(paths.cmake)
    if source and (Path(source).resolve() != paths.project or not sdk or Path(sdk).resolve() != paths.sdk):
        return None
    return paths.cmake


def cmake_builder(probes, cache):
    cached = get_cmake_cache_value(cache, 'CMAKE_MAKE_PROGRAM') if cache else None
    generator = get_cmake_cache_value(cache, 'CMAKE_GENERATOR') if cache else None
    if not generator:
        generator = os.environ.get('CMAKE_GENERATOR')
    if not generator and platform.system() != 'Windows':
        generator = 'Ninja' if not shutil.which('make') and shutil.which('ninja') else 'Unix Makefiles'
    if cached:
        names = [cached]
    elif generator is None:
        names = ['ninja', 'make']
    elif generator.startswith('Ninja'):
        names = ['ninja', 'ninja-build']
    elif generator == 'Unix Makefiles':
        names = ['gmake', 'make', 'smake']
    elif generator == 'MinGW Makefiles':
        names = ['mingw32-make']
    else:
        raise ProbeTimeout(f'readiness for CMake generator {generator} has not been checked')
    for name in names:
        if shutil.which(name):
            return 'OK', version_check(probes, name)
    if cached:
        raise ValueError(f'cached CMake build program is unavailable: {cached}. Save configuration before cleaning the build directory.')
    raise ValueError(f'install Ninja or Make for {generator or "the selected CMake generator"}')


def _cmake_quote(value):
    value = str(value)
    level = '='
    while f']{level}]' in value:
        level += '='
    return f'[{level}[{value}]{level}]'


def _architecture_audit(sdk):
    registry = local_path(sdk, 'tools/python/doctor-audited-architectures.json', sdk)
    if not registry.is_file():
        return {}
    approved = read_json(registry)
    if not isinstance(approved, dict):
        raise ProbeTimeout(f'invalid architecture audit registry {registry}')
    return approved


def _architecture_approved(architecture, approved):
    return approved.get(architecture.id) == {'path': architecture.relative_path, 'toolchain': architecture.toolchain}


def toolchain_config(probes, sdk, architecture):
    """Read compiler paths and flags from the build's own CMake selection."""
    if not _architecture_approved(architecture, _architecture_audit(sdk)):
        raise ProbeTimeout(f'architecture {architecture.id} has no audited offline CMake toolchain probe')
    config = probes.directory / 'toolchain.cmake'
    output = probes.directory / 'toolchain.txt'
    variables = {
        'CMAKE_FIND_NO_INSTALL_PREFIX': 'TRUE',
        'CONFIG_ARCH_TOOLCHAIN': architecture.toolchain,
        'CONFIG_ARCH_ISA': architecture.isa,
        'CONFIG_ARCH_CORE': architecture.cpu,
        'CONFIG_ARCH_FLOAT_ABI': architecture.float_abi,
        'CONFIG_ARCH_FPU': architecture.fpu,
        'CONFIG_ARCH_MARCH': architecture.march,
        'CONFIG_ARCH_ABI': architecture.abi,
    }
    keys = ('CROSS_COMPILE_PREFIX', 'COMPILE_FLAGS', 'LINK_FLAGS', 'CMAKE_C_COMPILER',
            'CMAKE_CXX_COMPILER', 'CMAKE_LINKER', 'CMAKE_AR', 'CMAKE_OBJCOPY', 'CMAKE_OBJDUMP', 'CMAKE_SIZE')
    commands = ['cmake_minimum_required(VERSION 3.21)']
    commands.extend(f'set({name} {_cmake_quote(value)})' for name, value in variables.items())
    # In script mode, save the directory options that the SDK would set.
    for command, flags in (('add_compile_options', 'COMPILE_FLAGS'), ('add_link_options', 'LINK_FLAGS'),
                           ('add_definitions', 'COMPILE_FLAGS')):
        commands.extend([f'macro({command})', f'  set_property(GLOBAL APPEND PROPERTY {flags} ${{ARGV}})', 'endmacro()'])
    # Match the include order in cmake/fly-configure.cmake.
    includes = (architecture.directory / 'gcc-config.cmake', sdk / 'cmake/tool-chain-general.cmake',
                sdk / 'cmake/arch-config.cmake')
    commands.extend(f'include({_cmake_quote(path.as_posix())})' for path in includes)
    commands.extend([
        '_fly_configure_architecture()',
        'get_property(COMPILE_FLAGS GLOBAL PROPERTY COMPILE_FLAGS)',
        'get_property(LINK_FLAGS GLOBAL PROPERTY LINK_FLAGS)',
        f'file(WRITE {_cmake_quote(output.as_posix())} "")',
        *(f'file(APPEND {_cmake_quote(output.as_posix())} "{key}=${{{key}}}\\n")' for key in keys),
    ])
    config.write_text('\n'.join(commands), encoding='utf-8')
    cmake = shutil.which('cmake')
    status, detail = probes.run([os.path.abspath(cmake), '-P', config])
    if status:
        raise ProbeTimeout(f'could not query the SDK toolchain settings: {detail}')
    return dict(line.split('=', 1) for line in output.read_text(encoding='utf-8').splitlines())


def _compiler_flags(cache, architecture):
    def cached(key):
        return get_cmake_cache_value(cache, key) if cache else None

    build_type = (cached('CMAKE_BUILD_TYPE') or 'Release').upper()
    unsupported = ('CMAKE_C_COMPILER_ARG1', 'CMAKE_SYSROOT', 'CMAKE_SYSROOT_COMPILE', 'CMAKE_SYSROOT_LINK',
                   'CMAKE_OSX_SYSROOT', 'CMAKE_EXE_LINKER_FLAGS', f'CMAKE_EXE_LINKER_FLAGS_{build_type}')
    for key in unsupported:
        if cached(key):
            raise ProbeTimeout(f'cached compiler setting {key} requires checking the actual CMake build')

    # CMake uses CFLAGS to initialize a missing entry and preserves a cached empty value.
    base_flags = cached('CMAKE_C_FLAGS')
    base_key = 'CMAKE_C_FLAGS'
    if base_flags is None:
        base_key = 'CFLAGS'
        base_flags = os.environ.get(base_key)
    config_key = f'CMAKE_C_FLAGS_{build_type}'
    flags = []

    def add_arch(key, target):
        if not re.fullmatch(r'[A-Za-z0-9_]+', target):
            raise ProbeTimeout(f'{key} requires checking the actual CMake build')
        if target != architecture.cpu and (architecture.cpu, target) != ('arm64', 'arm64e'):
            raise ValueError(f'{architecture.id} requires {architecture.cpu}. {key} requests {target}.')
        flags.extend(('-arch', target))

    for key, value in ((base_key, base_flags), (config_key, cached(config_key))):
        tokens = iter((value or '').split())
        for flag in tokens:
            if flag == '-arch' and architecture.host_system == 'Darwin':
                add_arch(key, next(tokens, ''))
            # Source-specific warnings can reject the probe while the application builds.
            elif re.fullmatch(r'-pipe|-g|-O[0-3sgz]|-DNDEBUG|-Wall|-Wextra|-Werror', flag):
                flags.append(flag)
            else:
                raise ProbeTimeout(f'compiler flags in {key} require checking the actual CMake build')
    if architecture.host_system == 'Darwin':
        key = 'CMAKE_OSX_ARCHITECTURES'
        architectures = cached(key)
        if architectures is None:
            architectures = os.environ.get(key, '')
        for target in filter(None, architectures.split(';')):
            add_arch(key, target)
    return flags


def compiler_check(probes, sdk, architecture, *, cache=None):
    if architecture.host_system and architecture.host_system != platform.system():
        raise ValueError(f'{architecture.id} requires {architecture.host_system}, current system is {platform.system()}')
    flags = _compiler_flags(cache, architecture)
    settings = toolchain_config(probes, sdk, architecture)
    current = settings['CMAKE_C_COMPILER']
    cached = get_cmake_cache_value(cache, 'CMAKE_C_COMPILER') if cache else None
    compiler = current
    if cached:
        recovery = ('Search starts with SDK .PATH.env.json entries, then PATH and CMake search paths. '
                    'Save configuration outside build/ with saveconfig before cleaning, then restore with loadconfig.')
        compiler = shutil.which(cached)
        if not compiler:
            raise ValueError(f'cached compiler {cached} cannot execute; current search selects {current or "no compiler"}. {recovery}')
        if current and not current.endswith('-NOTFOUND') and same_program(compiler, current):
            print(f'[OK] Build cache: cached and current compiler refer to the same program ({cached}, {current})', flush=True)
        else:
            alternate = current if current and not current.endswith('-NOTFOUND') else 'no compiler'
            print(f'[WARN] Build cache: cached compiler {cached}; current search selects {alternate}. {recovery}', flush=True)
        for setting in settings:
            if setting.startswith('CMAKE_'):
                settings[setting] = get_cmake_cache_value(cache, setting) or settings[setting]
        settings['CMAKE_C_COMPILER'] = compiler
    elif cache is not None:
        print('[OK] Build cache: no cached compiler (normal for a fresh build)', flush=True)
    suffix = 'clang' if architecture.toolchain == 'clang-host-darwin' else 'gcc'
    expected = settings['CROSS_COMPILE_PREFIX'] + suffix
    if not compiler or compiler.endswith('-NOTFOUND'):
        candidate = candidate_path(expected)
        raise ValueError(f'{candidate} cannot execute' if candidate else
                         f'{expected} could not be found. Install the {architecture.toolchain} toolchain or check its search path.')
    origin = 'CMake cache' if cached else 'SDK .PATH.env.json entries, then PATH and CMake search paths'
    print(f'[INFO] Compiler selected: {compiler} ({origin})', flush=True)
    versions = {}
    required_tools = ('CXX_COMPILER', 'LINKER')
    if architecture.isa != 'host':
        required_tools += ('AR', 'OBJCOPY', 'OBJDUMP', 'SIZE')
    for tool in ('C_COMPILER', *required_tools):
        path = settings[f'CMAKE_{tool}']
        if not path or path.endswith('-NOTFOUND'):
            raise ValueError(f'{tool} missing for {compiler}. Install the complete {architecture.toolchain} toolchain.')
        # Apple ld's -v prints its version but exits with a missing-arguments error.
        if tool == 'LINKER' and architecture.host_system == 'Darwin':
            continue
        timeout = COMPILER_VERSION_TIMEOUT if tool in ('C_COMPILER', 'CXX_COMPILER') else 2
        try:
            status, output = probes.run([path, '--version'], timeout=timeout)
        except OSError as error:
            raise ValueError(f'{path} cannot execute: {error.strerror}') from error
        if status:
            raise ValueError(f'{path} cannot execute successfully: {first_line(output)}')
        versions[tool] = first_line(output)

    source = probes.directory / 'headers.c'
    obj = probes.directory / 'headers.o'
    binary = probes.directory / 'subprogram.exe'
    source.write_text(C_SOURCE, encoding='ascii')
    compile_flags = [flag for flag in settings['COMPILE_FLAGS'].split(';') if flag]
    link_flags = [flag for flag in settings['LINK_FLAGS'].split(';') if flag]
    env = dict(os.environ, CCACHE_DISABLE='1')
    status, output = probes.run([compiler, *flags, *compile_flags, '-c', source, '-o', obj], timeout=3, env=env)
    if status or not obj.is_file():
        raise ValueError(f'{compiler} could not compile the target C headers (<stdint.h>, <stdlib.h>, <string.h>):\n'
                         f'{output}\nInstall the complete {architecture.toolchain} toolchain.')
    # Some bare-metal profiles omit the startup objects intentionally. Specify
    # our probe entry point, then exercise the same target C library selection.
    if '-nostartfiles' in link_flags:
        link_flags.append('-Wl,-e,main')
    status, output = probes.run([compiler, *flags, *link_flags, obj, '-o', binary], timeout=3, env=env)
    if status or not binary.is_file():
        raise ValueError(f'{compiler} could not link the target C library:\n{output}\n'
                         f'Install the complete {architecture.toolchain} toolchain and its target C library.')
    return compiler, f'{versions["C_COMPILER"]}; target C headers and C library passed'


def _optional_discovery(pack):
    system = platform.system()
    machine = platform.machine().casefold()
    for candidate in pack.data['discovery']['candidates']:
        if candidate.get('system', system) != system:
            continue
        if 'machines' in candidate and machine not in {value.casefold() for value in candidate['machines']}:
            continue
        root, relative = candidate['root'], candidate['path']
        if root == 'path':
            path = executable(shutil.which(relative))
        elif root == 'pack':
            bundled = local_path(pack.path.parent, relative, pack.path)
            path = executable(bundled)
        else:
            directory = Path.home() if root == 'home' else Path(Path(sys.executable).anchor)
            path = executable(directory / relative)
        if path and materialized(path):
            return 'OK', f'executable found at {path}'
    return 'INFO', 'executable not found (optional)'


def _cross_toolchains(sdk):
    seen = set()
    approved = _architecture_audit(sdk)
    for architecture in discover(sdk / 'arch').values():
        if architecture.isa == 'host':
            continue
        if _architecture_approved(architecture, approved):
            if architecture.toolchain in seen:
                continue
            seen.add(architecture.toolchain)
        profile = next(iter(architecture.profiles))
        yield ArchitectureSelection(**vars(architecture), profile=profile, **architecture.profiles[profile])


def _inspect_actions(report, probes, dispatcher, *, selected=None, windows=False, cached_gdb=None):
    if selected is None and not any(name == 'flash-run' for name, _ in dispatcher.composition.actions):
        target_kind = dispatcher.composition.board.data['board']['target_kind']
        detail = ('run the native executable after building' if target_kind == 'host'
                  else 'no runtime provider enabled; this application can build and package firmware')
        report.line('INFO', 'flash-run', detail)
    for action in [selected] if selected is not None else dispatcher.composition.actions.values():
        name, provider = action['name'], action['provider']
        for profile in action.get('debug_profiles', [None]):
            label = f'{name}/{provider}' + (f'/{profile["id"]}' if profile else '')

            def inspect():
                try:
                    status = _check_sdk_action(probes, dispatcher, action, 'default', profile['input'] if profile else None, profile)
                except (OSError, ValueError) as error:
                    raise ProbeTimeout(str(error)) from error
                if status is None:
                    raise ProbeTimeout('this extension has no verified offline check; consult its action help')
                missing = [entry['message'] for entry in status['missing']]
                if profile:
                    try:
                        dispatcher.gdb(cached_gdb)
                    except ActionError as error:
                        missing.append(str(error))
                    if profile['server'] == 'external':
                        missing.append('specify --endpoint HOST:PORT for this debug profile')
                if missing:
                    launcher = 'build.bat' if windows else './build.sh'
                    hint = f' Verify with {launcher} flash-run --list.' if name == 'flash-run' else ''
                    raise ValueError('; '.join(missing) + '.' + hint)
                if provider == 'renode' and name == 'log':
                    return 'OK', 'historical log reading needs no Renode executable; records were not checked'
                return 'OK', 'local tools and resources found; execution and device connection were not tested'

            report.inspect(label, inspect, required=selected is not None)


def application(sdk, project, options, sdk_info, *, build_python=None):
    return _run(sdk, project, options, sdk_info, build_python=build_python)


def _run(sdk, project, options, sdk_info=None, *, build_python=None):
    configure_cli_output()
    report = Report()
    paths = BuildPaths(sdk, project) if project else None
    cache = _effective_cache(paths)
    seconds = 19
    if os.environ.get('FLY_DOCTOR_DEADLINE'):
        seconds = min(seconds, float(os.environ['FLY_DOCTOR_DEADLINE']) - time())
    with probe_workspace(seconds) as probes:
        dispatcher = None
        selected = None
        if project:
            try:
                for file in ('CMakeLists.txt', 'Kconfig', 'app/CMakeLists.txt', 'tools/cmake/app-sdk.cmake'):
                    if not (project / file).is_file():
                        raise ValueError(f'installed project file is missing: {project / file}')
                build_type = get_cmake_cache_value(paths.cmake, 'CMAKE_BUILD_TYPE') or 'Release'
                dispatcher = Dispatcher(project, sdk, build_dir=paths.cmake, build_type=build_type)
                board = dispatcher.composition.board
                architecture = for_board(sdk / 'arch', board.id, board.data['board'])
                print(f'FLY application {project.name} · {board.label} · {build_type}', flush=True)
            except (OSError, ValueError) as error:
                report.line('FAIL', 'Project files', f'{error}. Restore missing or invalid files from the matching application version.')
                report.line('INFO', 'Dependent checks', 'build and action prerequisites were not checked')
                return 1
            if sdk_info:
                source, expected, actual = sdk_info
                report.line('OK', 'SDK', f'{sdk} via {source}; fly.lock expects {expected or "no commit"}; selected {actual or "commit unspecified"}')
            if options.action:
                try:
                    selected = dispatcher.select(options.action, options.via)
                except ActionError as error:
                    report.line('FAIL', error.code, error.args[0])
                    return error.exit_code
        else:
            print(f'FLY environment · {platform.system()} {platform.machine()}', flush=True)
            report.line('INFO', 'SDK', str(sdk))

        if not report.inspect('Tool search path', lambda: ('OK', ', '.join(load_env(sdk)) or 'PATH and CMake search paths')):
            report.line('INFO', 'Dependent checks', 'tool lookups were not checked')
            return 1
        if selected is None:
            report.line('OK', 'Python', f'{platform.python_version()} at {sys.executable}')
            report.inspect('Git', lambda: ('OK', version_check(probes, 'git')))
            cmake = report.inspect('CMake', lambda: cmake_check(probes))
            report.inspect('Build program', lambda: cmake_builder(probes, cache))
            report.inspect('Python packages', lambda: python_check(probes, sdk, build_python))
            if dispatcher:
                if cmake:
                    try:
                        _, detail = compiler_check(probes, sdk, architecture, cache=cache)
                        report.line('OK', 'Target toolchain', detail)
                    except (OSError, ValueError) as error:
                        report.failed = True
                        status = 'UNVERIFIED' if isinstance(error, ProbeTimeout) else 'FAIL'
                        report.line(status, 'Target toolchain', str(error))
                else:
                    report.line('INFO', 'Target toolchain', 'compiler selection was not checked because CMake is unavailable')
            elif cmake:
                for architecture in _cross_toolchains(sdk):
                    isa = 'ARM' if architecture.isa == 'arm' else 'RISC-V'
                    report.inspect(f'{isa} {architecture.toolchain} ({architecture.id}/{architecture.profile})',
                                   lambda: ('OK', compiler_check(probes, sdk, architecture)[1]), required=False)
        if dispatcher:
            _inspect_actions(report, probes, dispatcher, selected=selected, windows=os.name == 'nt',
                             cached_gdb=get_cmake_cache_value(paths.cmake, 'CMAKE_GDB'))
        else:
            try:
                packs = discover_packs(sdk / 'templates')
            except (OSError, ValueError) as error:
                report.line('UNVERIFIED', 'Optional tools', str(error))
            else:
                for pack in packs.values():
                    if 'discovery' in pack.data:
                        report.inspect(pack.data['discovery']['label'], lambda: _optional_discovery(pack),
                                       required=False)
        if selected:
            return report.finish(f'{selected["provider"]} flash-run')
        return report.finish('Build' if project else 'Base build')


def main(arguments=None):
    parser = argparse.ArgumentParser(prog='fly.bat doctor' if os.name == 'nt' else './fly.sh doctor',
                                     description='Check local SDK prerequisites offline.')
    options = parser.parse_args(arguments)
    try:
        return _run(SDK, None, options)
    except KeyboardInterrupt:
        print('FLY doctor interrupted.', file=sys.stderr)
        return 130
    except (OSError, ValueError) as error:
        print(f'[FAIL] FLY doctor: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    signal.signal(signal.SIGINT, signal.default_int_handler)
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    raise SystemExit(main())
