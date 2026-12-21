"""CLI resolution of build and published firmware inputs."""

import argparse
import json
import sys
from contextlib import contextmanager
from hashlib import sha256
from subprocess import CalledProcessError
from tempfile import TemporaryDirectory
from pathlib import Path
from time import monotonic

from action_protocol import ActionError, HASH_PATTERN, ID_PATTERN, KEY_PATTERN, read_json, string
from build_reporting import archive_file, artifact_summary, package_choices, run_hints, run_summary
from cmake_package_targets import configured_package_targets, request as request_package_targets
from user_guidance import BuildOutput, app_path, build_command, emit, enabled
from project_actions import (Dispatcher, binding_key, build_tree_lock, choose_profile, file_lock, parse_endpoint,
                             read_build_outputs, verify_build_symbols)
from project_ide import debug_fragment


class MissingPackageTarget(CalledProcessError):
    """The configured CMake graph confirms the failed package target is absent."""


def _tool(value):
    name, separator, path = value.partition('=')
    if not separator or not path:
        raise argparse.ArgumentTypeError('Use --tool ID=/path/to/tool')
    try:
        string(name, 'tool ID', pattern=KEY_PATTERN)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error
    return name, str(Path(path).resolve())


def add_commands(subparsers):
    capabilities = subparsers.add_parser('capabilities', help='List selected packs, capabilities, and available actions.')
    capabilities.add_argument('--json', action='store_true', help='Print the capability catalogue as JSON')
    capabilities.add_argument('--target', help='Named image target (default: default)')
    capabilities.add_argument('--build-type', help='Select the build configuration')
    capabilities.add_argument('--tool', action='append', type=_tool, default=[], metavar='ID=PATH',
                              help='Override a tool executable or resource directory')
    capabilities.add_argument('--endpoint', type=parse_endpoint, metavar='HOST:PORT',
                              help='Check an external debug profile with this endpoint')
    for name, help_text in (
        ('make-img', 'Build firmware and export it with the selected provider.'),
        ('flash-run', 'Load and start a published firmware archive.'),
        ('log', 'Read logs from a provider.'),
        ('debug', 'Debug a build or a firmware archive.'),
        ('rttlog', 'Deprecated alias for log.'),
    ):
        command = subparsers.add_parser(name, help=help_text, description=help_text)
        target_help = ('Firmware package name (default: default)'
                       if name == 'make-img' else 'Named image target (default: default)')
        command.add_argument('target', nargs='?', help=target_help)
        provider = command
        if name == 'make-img':
            provider = command.add_mutually_exclusive_group()
            provider.add_argument('--no-export', action='store_true',
                                  help='Publish only the common firmware archive')
        provider.add_argument('--via', metavar='PROVIDER', help='Choose an enabled provider')
        list_help = ('List configured firmware images, export providers and tool status'
                     if name == 'make-img' else 'List providers and tool status')
        command.add_argument('--list', action='store_true', help=list_help)
        command.add_argument('--artifact', type=Path, help='Use this firmware manifest.json')
        command.add_argument('--build-type', help='Select the build configuration')
        command.add_argument('--tool', action='append', type=_tool, default=[], metavar='ID=PATH',
                             help='Override a tool executable or resource directory')
        if name == 'flash-run':
            command.add_argument('--duration-ms', type=int, help='Virtual runtime in milliseconds for simulation')
        if name == 'debug':
            command.add_argument('--profile', help='Select the debug profile')
            command.add_argument('--mode', choices=('start', 'attach'))
            command.add_argument('--server', choices=('owned', 'external'))
            command.add_argument('--endpoint', type=parse_endpoint, metavar='HOST:PORT')
            command.add_argument('--partition', help='Partition to debug in a multi-partition archive')
            command.add_argument('--ide-binding', help=argparse.SUPPRESS)
            command.add_argument('--ide-stop', help=argparse.SUPPRESS)


def _load_current(paths, target, build_type):
    from firmware_payload import find_artifact

    try:
        return find_artifact(paths.project, target, build_type)
    except (OSError, ValueError) as error:
        retry = build_command('make-img', target, '--build-type', build_type)
        raise ActionError(getattr(error, 'code', 'ARTIFACT_INVALID'), f'{error} — run {retry}') from error


@contextmanager
def _debug_lock(project, artifact_path, artifact):
    # 固定路径的符号可能在等待 GDB 连接时被重新发布。解压的独立归档无需锁定构建目录。
    if artifact is None:
        with build_tree_lock(project):
            yield
        return
    from firmware_payload import image_directory, package_state

    args = project, artifact['target'], artifact['build_type']
    if artifact_path != image_directory(*args) / 'manifest.json':
        yield
        return
    with build_tree_lock(project), file_lock(package_state(*args).with_name('.publish.lock')):
        if read_json(artifact_path).get('artifact_id') != artifact['artifact_id']:
            raise ActionError('ARTIFACT_MISMATCH', 'Debug package changed. Select the current package again.')
        yield


def _sdk_packages(paths, cache):
    names = cache(paths.cmake, 'FLY_FIRMWARE_IMAGE_TARGETS') or ''
    return set(names.split(';')) - {''}


def _package_result(paths, receipt, target, build_type, cache):
    if not receipt.exists():
        if target in _sdk_packages(paths, cache):
            raise ActionError('ARTIFACT_INVALID', 'The SDK packager did not report an artifact for this build.')
        # Application-defined packaging targets may publish a manifest without
        # using the SDK packager. Verify the archive without claiming a new publish.
        return _load_current(paths, target, build_type), 'Current package verified', None, None
    value = read_json(receipt)
    required = {'artifact_id', 'reused'}
    if (not isinstance(value, dict) or set(value) - {'archive_path'} != required
            or type(value['reused']) is not bool):
        raise ActionError('ARTIFACT_INVALID', 'Invalid packaging result')
    identity = string(value['artifact_id'], 'artifact ID', pattern=HASH_PATTERN)
    archive = _load_current(paths, target, build_type)
    output_directory = archive.parent
    if read_json(archive).get('artifact_id') != identity:
        raise ActionError('ARTIFACT_INVALID', f'Package produced by this build is unavailable: {archive}')
    zip_path = None
    if 'archive_path' in value:
        zip_path = Path(string(value['archive_path'], 'archive path'))
        if (not zip_path.is_absolute() or zip_path.parent != output_directory or zip_path.suffix.casefold() != '.zip'
                or not zip_path.is_file() or zip_path.resolve() != zip_path):
            raise ActionError('ARTIFACT_INVALID', f'ZIP produced by this build is unavailable: {zip_path}')
    return archive, 'Package reused' if value['reused'] else 'Package published', zip_path, identity


def _select_export(dispatcher, args):
    if args.via:
        return dispatcher.select('export', args.via)
    if args.artifact is not None or args.no_export:
        return None
    providers = sorted(provider for name, provider in dispatcher.composition.actions if name == 'export')
    if not providers:
        return None
    try:
        return dispatcher.select('export')
    except ActionError as error:
        if error.code != 'AMBIGUOUS_PROVIDER':
            raise
        command = ['make-img']
        if args.target:
            command.append(args.target)
        if args.build_type:
            command.extend(('--build-type', args.build_type))
        try:
            choices = [build_command(*command, '--via', provider) for provider in providers]
            choices.append(build_command(*command, '--no-export'))
        except ValueError:
            raise error from None
        raise ActionError(error.code, 'Choose an export provider, or publish only the common package:\n  '
                          + '\n  '.join(choices), exit_code=error.exit_code) from error


def _verified_export_path(data):
    archive = Path(data['archive_path'])
    try:
        if not archive.is_file():
            raise FileNotFoundError(archive)
        digest = sha256()
        with archive.open('rb') as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(block)
    except OSError as error:
        raise ActionError('ARTIFACT_INVALID', f'Export archive is unavailable: {archive}') from error
    if digest.hexdigest() != data['sha256']:
        raise ActionError('ARTIFACT_MISMATCH', f'Export archive hash differs from the provider result: {archive}')
    return archive


def _report_export_failure(paths, manifest, disposition):
    states = {
        'Package published': 'The common package was published.',
        'Package reused': 'The common package was reused.',
        'Current package verified': 'The current common package was verified. New publication was not confirmed.',
        'Existing package verified': 'The existing manifest was verified. No new common package was published.',
    }
    print(f'Export did not complete. {states[disposition]} Manifest {app_path(paths.project, manifest)}',
          file=sys.stderr, flush=True)


def _build_elf(paths, build_type, dispatcher):
    try:
        elf, debug_file = read_build_outputs(dispatcher.composition, paths.cmake, build_type)
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise ActionError('SYMBOLS_UNAVAILABLE', f'{error} — run ./build.sh build {build_type} first.') from error
    if not elf.is_file():
        raise ActionError('SYMBOLS_UNAVAILABLE', f'{elf} does not exist. Build {build_type} first.')
    debug_file = debug_file if debug_file.is_file() else None
    verify_build_symbols(paths.project, build_type, elf, debug_file)
    return elf, debug_file


def execute(paths, args, *, cache, configure, build_target, started=None):
    command = 'log' if args.command == 'rttlog' else args.command
    target = string(args.target or 'default', 'target', pattern=KEY_PATTERN)
    build_type = string(args.build_type or cache(paths.cmake, 'CMAKE_BUILD_TYPE') or 'Release',
                        'build type', pattern=KEY_PATTERN)
    dispatcher = Dispatcher(paths.project, paths.sdk, build_dir=paths.cmake, build_type=build_type, tools=args.tool)
    name = 'export' if command == 'make-img' else command
    if command == 'capabilities':
        address = args.endpoint
        catalogue = dispatcher.capabilities(target, gdb_hint=cache(paths.cmake, 'CMAKE_GDB'), address=address)
        if args.json:
            print(json.dumps(catalogue, indent=2))
        else:
            print('Packages')
            for pack in catalogue['packages']:
                suffix = '' if pack['selected'] else ' (dependency)'
                print(f'  {pack["id"]}{suffix}  {pack["label"]}')
            print('Capabilities')
            for capability in catalogue['capabilities']:
                print(f'  {capability}')
            print('Actions')
            if not catalogue['actions']:
                print('  No provider actions selected.')
            dispatcher.print_actions(catalogue['actions'], target, address)
        return
    if args.list:
        if command == 'make-img':
            with build_tree_lock(paths.project):
                configure(paths, build_type, query=True)
                images = sorted(_sdk_packages(paths, cache), key=lambda item: (item != 'default', item))
                print('Firmware images')
                if not images:
                    print('  No firmware images registered.')
                for image in images:
                    parts = cache(paths.cmake, f'FLY_FIRMWARE_IMAGE_PARTITIONS_{image}') or ''
                    print(f'  {image}  {parts.replace(";", " + ")}')
            if not args.target and images:
                target = images[0]
            if target not in images:
                target = None
            print('Export tools')
        dispatcher.list(name, target, gdb_hint=cache(paths.cmake, 'CMAKE_GDB'),
                        address=getattr(args, 'endpoint', None))
        return
    if command == 'debug' and args.ide_stop:
        binding = string(args.ide_stop, 'binding ID', pattern=ID_PATTERN)
        dispatcher.stop_ide(paths.images / '.sessions' / binding)
        return
    if command == 'debug' and args.ide_binding:
        _execute_binding(paths, dispatcher, args.ide_binding)
        return

    action = _select_export(dispatcher, args) if command == 'make-img' else dispatcher.select(name, args.via)
    profile = None
    artifact_path = args.artifact
    pack_guided = command == 'make-img' and enabled()
    if started is None:
        started = monotonic()
    output = None
    package_zip = None
    published_id = None
    disposition = 'Existing package verified'
    if command == 'make-img' and artifact_path is None:
        if action:
            try:
                dispatcher.require_tools(action, target, 'artifact')
            except (OSError, ValueError, KeyboardInterrupt):
                print('Export prerequisites failed. No new common package was published.',
                      file=sys.stderr, flush=True)
                raise
        with build_tree_lock(paths.project), TemporaryDirectory(prefix='fly-package-result-') as scratch:
            receipt = Path(scratch) / 'receipt.json'
            output = BuildOutput() if pack_guided else None
            inspect_targets = request_package_targets(paths.cmake)
            # 只有未查询过目标的旧目录才能回退到缓存。已有回复一旦过期，即使包名未变也要重读规则。
            known = _sdk_packages(paths, cache)
            if inspect_targets:
                known = configured_package_targets(paths.project, paths.cmake, build_type, on_missing=known)
            force = known is None or target not in known
            try:
                configure(paths, build_type, force=force, guided=pack_guided)
            except (OSError, ValueError, CalledProcessError):
                emit('Configuration failed. No new package was published.')
                raise
            try:
                emit(f'Build · preparing inputs for {target}')
                build_target(paths, f'{target}_make_img', output=output, guided=pack_guided, receipt=receipt)
                artifact_path, disposition, package_zip, published_id = _package_result(paths, receipt, target, build_type, cache)
            except (OSError, ValueError, CalledProcessError) as error:
                if (pack_guided and inspect_targets and isinstance(error, CalledProcessError)
                        and error.cmd[:2] == ['cmake', '--build']):
                    targets = configured_package_targets(paths.project, paths.cmake, build_type)
                    if targets is not None and target not in targets:
                        # A matching target name is enough to accept an explicit
                        # request, but only SDK registration establishes a publisher.
                        package_choices(target, targets & _sdk_packages(paths, cache), args.build_type)
                        raise MissingPackageTarget(error.returncode, error.cmd) from error
                stage = output.stage if output else None
                detail = f' Last reported stage: {stage}.' if stage else ''
                emit(f'Packaging did not complete.{detail} An older package may still be current.')
                raise

    if command == 'debug':
        desired = 'artifact' if artifact_path else None
        if not desired and not args.profile and any(
                item['input'] == 'build' and 'pre_action' not in item for item in action['debug_profiles']):
            desired = 'build'
        profile = choose_profile(action, input_kind=desired, profile_id=args.profile, mode=args.mode,
                                 server=args.server, address=args.endpoint)
        kind = profile['input']
    else:
        kind = 'none' if action and action['inputs'] == ['none'] else 'artifact'
    if artifact_path and kind != 'artifact':
        raise ActionError('INVALID_REQUEST', 'Selected action does not accept --artifact', exit_code=2)
    if action and kind not in action['inputs']:
        raise ActionError('INVALID_REQUEST', f'{name} does not accept {kind}', exit_code=2)

    input_data = {'kind': kind}
    artifact = None
    if kind == 'artifact':
        artifact_path = Path(artifact_path or _load_current(paths, target, build_type)).resolve()
        artifact = dispatcher.artifact(
            artifact_path,
            target=target if command == 'make-img' and args.artifact is None else args.target,
            build_type=build_type if command == 'make-img' and args.artifact is None else args.build_type,
        )
        if published_id and artifact['artifact_id'] != published_id:
            raise ActionError('ARTIFACT_MISMATCH', 'Packaged output does not match its intended artifact ID')
        target, build_type = artifact['target'], artifact['build_type']
        # 历史归档可能与当前构建缓存不同，后续工具检查按归档配置执行。
        dispatcher.build_type = build_type
        input_data.update(manifest_path=str(artifact_path), artifact_id=artifact['artifact_id'])
    if pack_guided:
        if package_zip is None and args.artifact is None:
            from firmware_payload import find_payload_zip

            package_zip = find_payload_zip(artifact_path, artifact)
        artifact_summary(paths.project, artifact, artifact_path, disposition, started, output, zip_path=package_zip)
    artifact_result = {**input_data, 'target': target, 'build_type': build_type}
    if not action:
        if pack_guided and disposition != 'Current package verified':
            run_hints(dispatcher, target, input_data)
        print(json.dumps(artifact_result))
        return

    try:
        dispatcher.require_tools(action, target, kind, profile)
    except (OSError, ValueError, KeyboardInterrupt):
        if command == 'make-img':
            _report_export_failure(paths, artifact_path, disposition)
        raise
    options = {}
    if command == 'flash-run' and args.duration_ms is not None:
        options['duration_ms'] = args.duration_ms
    if command == 'debug':
        with _debug_lock(paths.project, artifact_path, artifact):
            if kind == 'artifact':
                partition, elf, debug_file = dispatcher.debug_paths(artifact_path, artifact, args.partition)
            else:
                if args.partition:
                    raise ActionError('INVALID_REQUEST', '--partition requires an archive', exit_code=2)
                partition = None
                elf, debug_file = _build_elf(paths, build_type, dispatcher)
                input_data.update(elf_path=str(elf), debug_file_path=str(debug_file) if debug_file else None)
            options = {'profile': profile['id'], 'mode': profile['mode'], 'server': profile['server'],
                       'client': 'cli', 'gdb_path': dispatcher.gdb(cache(paths.cmake, 'CMAKE_GDB')),
                       'partition': partition, 'endpoint': args.endpoint}
            request = dispatcher.request(action, 'execute', target=target, input_data=input_data,
                                         options=options, build_type=build_type)
            data = dispatcher.execute_debug(action, request, profile, elf, debug_file, artifact=artifact)
    else:
        try:
            request = dispatcher.request(action, 'execute', target=target, input_data=input_data,
                                         options=options, build_type=build_type)
            if command == 'make-img':
                # Preserve the default command's machine output while retaining
                # the explicit provider's existing output when --via was requested.
                data = dispatcher.invoke(action, request, capture=not args.via)
                export_path = _verified_export_path(data)
            elif name == 'flash-run':
                data = dispatcher.flash_run(action, request, artifact)
            else:
                data = dispatcher.invoke(action, request)
        except (OSError, ValueError, KeyboardInterrupt):
            if command == 'make-img':
                _report_export_failure(paths, artifact_path, disposition)
            raise
    if pack_guided:
        emit(f'Export ready · {action["provider"]} · {target} / {build_type}')
        archive_file('Export archive', export_path)
        if disposition != 'Current package verified':
            run_hints(dispatcher, target, input_data)
    elif name == 'flash-run':
        run_summary(dispatcher, action, target, data, artifact_path=artifact_path, artifact=artifact)
    if name != 'log':
        print(json.dumps(artifact_result if command == 'make-img' and not args.via else data))


def _execute_binding(paths, dispatcher, binding_id):
    binding_id = string(binding_id, 'binding ID', pattern=ID_PATTERN)
    directory = paths.images / '.sessions' / binding_id
    with file_lock(directory / 'owned.lock', blocking=False):
        print('FLY_GDB_STARTING', flush=True)
        try:
            binding = read_json(paths.project / '.vscode/fly-debug' / f'{binding_id}.json')
            action = dispatcher.select('debug', binding['provider'])
            options = binding['options']
            input_data = binding['input']
            profile = choose_profile(action, input_kind=input_data['kind'], profile_id=options['profile'],
                                     mode=options['mode'], server=options['server'], address=options['endpoint'])
            fragment = debug_fragment(paths.project, profile)
            if binding_key(binding, dispatcher.composition.board.data['board'], profile, fragment) != binding_id:
                raise ValueError('Stale IDE binding')
        except (OSError, KeyError, ValueError, TypeError) as error:
            raise ActionError('SESSION_MISMATCH', 'Debug configuration changed. Run ./build.sh vscode again.') from error
        dispatcher.require_tools(action, binding['target'], profile['input'], profile)
        artifact = None
        if profile['input'] == 'artifact':
            artifact_path = Path(input_data['manifest_path'])
            artifact = dispatcher.artifact(artifact_path, target=binding['target'], build_type=binding['build_type'])
            if artifact['artifact_id'] != input_data['artifact_id']:
                raise ActionError('ARTIFACT_MISMATCH', 'Bound debugging artifact has changed.')
            _, elf, debug_file = dispatcher.debug_paths(artifact_path, artifact, options['partition'])
        else:
            elf = Path(input_data['elf_path'])
            debug_file = Path(input_data['debug_file_path']) if input_data['debug_file_path'] else None
        resolved = [str(elf), str(debug_file) if debug_file else None]
        if resolved != binding['symbols'] or dispatcher.gdb(options['gdb_path']) != options['gdb_path']:
            raise ActionError('SESSION_MISMATCH', 'Debugger or symbol paths changed. Reconfigure VS Code.')
        request = dispatcher.request(action, 'execute', target=binding['target'], input_data=input_data,
                                     options=options, build_type=binding['build_type'])
        port = options['endpoint']['port']
        lock = _debug_lock(paths.project, artifact_path if artifact else None, artifact)
        with lock, file_lock(paths.images / '.sessions' / f'port-{port}.lock', blocking=False):
            if profile['input'] == 'build':
                verify_build_symbols(paths.project, binding['build_type'], elf, debug_file)
            dispatcher.execute_debug(action, request, profile, elf, debug_file, artifact=artifact,
                                     session_dir=directory)
