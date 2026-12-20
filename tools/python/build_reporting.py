"""Present actual build results and context-specific commands in an interactive terminal."""

import os
import re
import shutil
import subprocess
from pathlib import Path
from time import monotonic

from action_protocol import read_json
from user_guidance import app_path, build_command, emit, enabled


def _show_command(label, *args):
    try:
        emit(f'{label}\n  {build_command(*args)}')
    except ValueError:
        emit(f'{label}. Run build.bat with the arguments above from a path Command Prompt can quote.')


def header(composition, project, build_type):
    emit(f'FLY · {project.name} · {composition.board.label} · {build_type}')


def built(paths, composition, output, cache, started):
    if not enabled():
        return
    output.describe_memory()
    try:
        elf = Path(read_json(paths.cmake / 'actions.json')['elf_path'])
        if elf.parent != paths.cmake or not elf.is_file():
            return
        display = app_path(paths.project, elf)
        native = composition.board.data['board']['target_kind'] == 'host'
        build_type = cache(paths.cmake, 'CMAKE_BUILD_TYPE') or 'Release'
        label = 'Native program ready' if native else 'Firmware built'
        emit(f'\n{label} · {build_type} · {monotonic() - started:.1f}s\n  {display}')
        if native:
            from user_guidance import command_line

            executable = display if os.name == 'nt' or Path(display).is_absolute() else f'./{display}'
            command = command_line([executable])
            emit(f'Next · run the native program\n  {command}')
        else:
            targets = (cache(paths.cmake, 'FLY_FIRMWARE_IMAGE_TARGETS') or '').split(';')
            if 'default' in targets:
                _show_command('Next · package the firmware', 'make-img')
            elif len(targets) == 1 and targets[0]:
                _show_command('Next · package the firmware', 'make-img', targets[0])
    except (OSError, ValueError, TypeError, KeyError):
        emit(f'Build completed · executable path unavailable · {monotonic() - started:.1f}s')


def package_choices(requested, available, explicit_build_type):
    emit(f'\nFirmware package {requested!r} is not registered in this CMake configuration.')
    if not available:
        emit('No confirmed firmware packages are registered.')
        return
    options = ('--build-type', explicit_build_type) if explicit_build_type else ()
    emit('Available firmware packages')
    for name in sorted(available):
        _show_command(f'  {name}', 'make-img', name, *options)


def archive_file(label, path):
    emit(f'  {label} · {path.name}\n    {path}')


def artifact_summary(project, artifact, path, disposition, started, output=None, *, zip_path=None):
    if not enabled():
        return
    emit(f'\n{disposition} · {artifact["firmware_name"]} · '
         f'{artifact["target"]} / {artifact["build_type"]} · {monotonic() - started:.1f}s')
    for part in artifact['partitions']:
        emit(f'  {part["name"]} {part["version"]} at {part["address"]} · '
             f'{part["bin"]["size"]:,} B / {part["capacity"]:,} B · SHA-256 {part["bin"]["sha256"]}')
        symbols = part['symbols'] or {}
        for label, record in (('BIN', part['bin']), ('ELF', symbols.get('elf')),
                              ('Separate debug', symbols.get('debug_file'))):
            display = app_path(project, path.parent / record['path']) if record else 'not packaged'
            emit(f'    {label} · {display}')
    emit('  Source-level debugging requires the matching source files.')
    if output:
        output.describe_memory()
    emit(f'  Artifact {artifact["artifact_id"]}\n  Manifest {app_path(project, path)}')
    if zip_path is not None:
        archive_file('Common firmware ZIP', zip_path)


def _check_ready(dispatcher, action, target, kind, input_data=None):
    from doctor import check_offline

    try:
        return check_offline(dispatcher, action, target=target, input_kind=kind, input_data=input_data)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def run_hints(dispatcher, target, input_data):
    if not enabled():
        return
    actions = dispatcher.composition.actions
    candidates = [item for (name, _), item in actions.items() if name == 'flash-run']
    if not candidates:
        emit('No run provider is enabled for this project.')
        return
    default = dispatcher.composition.defaults.get('flash-run')
    if default:
        candidates = [dispatcher.select('flash-run')]
    ready = []
    for action in candidates:
        provider = action['provider']
        availability = _check_ready(dispatcher, action, target, 'artifact', input_data)
        if availability is None or not availability['available']:
            if availability is None:
                emit(f'{provider} · readiness unverified')
            else:
                for missing in availability['missing']:
                    emit(f'{provider} · {missing["message"]}')
            continue
        ready.append(action)
    if not ready:
        _show_command('Check run providers', 'flash-run', '--list')
    elif len(ready) > 1:
        emit('Choose a run provider for this package.')
    for action in ready:
        provider = action['provider']
        hint = action.get('run_hint', {})
        label = hint.get('label', action['help'])
        args = ['flash-run', '--via', provider]
        if 'duration_ms' in hint:
            args.extend(('--duration-ms', hint['duration_ms']))
            label += f' for {hint["duration_ms"] / 1000:g} seconds of virtual time'
        args.extend(('--artifact', app_path(dispatcher.project, input_data['manifest_path'])))
        for name, path in dispatcher.tools.items():
            args.extend(('--tool', f'{name}={path}'))
        _show_command(label, *args)


def _example_hint(dispatcher, logfile, target, build_type):
    for pack in dispatcher.composition.packs:
        example = pack.data.get('readme', {})
        source, marker = example.get('example_source'), example.get('example_log')
        if not source or not marker or not (dispatcher.project / source).is_file():
            continue
        pattern = re.compile(rb'\][ \t]+' + re.escape(marker.encode('utf-8')) + rb'[ \t\r]*$')
        with logfile.open('rb') as stream:
            if any(pattern.search(line) for line in stream):
                args = ['make-img', target]
                if build_type:
                    args.extend(('--build-type', build_type))
                _show_command(f'After editing {source}, package your changes', *args)
                break


def _archive_has_log_sink(dispatcher, artifact_path, artifact):
    from firmware_payload import manifest_file

    markers = {pack.data.get('log_sink', {}).get('symbol') for pack in dispatcher.composition.packs}
    markers.discard(None)
    if not markers:
        return False
    prefix, separator, _ = dispatcher.composition.board.data['board']['toolchain'].rpartition('-')
    tool = dispatcher.tools.get('nm') or shutil.which(f'{prefix}-nm' if separator else 'nm')
    if not tool:
        return False
    for part in artifact['partitions']:
        if not part['symbols']:
            continue
        try:
            elf = manifest_file(artifact_path, part['symbols']['elf'])
            listing = subprocess.run([tool, '--defined-only', '--format=posix', str(elf)], timeout=2,
                                     capture_output=True, text=True, check=True, errors='replace')
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
        if any(line.partition(' ')[0] in markers for line in listing.stdout.splitlines()):
            return True
    return False


def run_summary(dispatcher, action, target, data, *, artifact_path=None, artifact=None):
    if not enabled():
        return
    provider = action['provider']
    if data['record_path']:
        try:
            record = Path(data['record_path'])
            metadata = read_json(record)
            if metadata['status'] != 'ok' or metadata['artifact_id'] != data['artifact_id']:
                return
            logfile = record.parent / metadata['rtt_log']
            try:
                contained = logfile.resolve().parent == record.parent.resolve()
            except RuntimeError:
                contained = False
            if not contained:
                emit('Run completed. The RTT log path is unavailable.')
                return
            if not logfile.is_file():
                emit('Run completed. The RTT log file is unavailable.')
                return
            emit(f'\nRun completed · {data["virtual_ms"]} ms virtual time\n'
                 f'  RTT from this run: {app_path(dispatcher.project, logfile)}')
            if logfile.stat().st_size:
                _example_hint(dispatcher, logfile, target, artifact and artifact['build_type'])
            else:
                emit('No RTT output was observed.')
        except (OSError, ValueError, TypeError, KeyError):
            emit('Run completed. The log record is unavailable.')
        return

    log = dispatcher.composition.actions.get(('log', provider))
    if (log and log['inputs'] == ['none'] and artifact is not None
            and _archive_has_log_sink(dispatcher, artifact_path, artifact)):
        availability = _check_ready(dispatcher, log, target, 'none')
        if availability and availability['available']:
            args = ['log', target, '--via', provider]
            for name, path in dispatcher.tools.items():
                args.extend(('--tool', f'{name}={path}'))
            _show_command('Read live logs from the connected board', *args)
