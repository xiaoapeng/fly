"""Discover named firmware packaging targets from the configured CMake build."""

from pathlib import Path

from action_protocol import KEY_PATTERN, read_json


CLIENT = 'client-fly-package-targets'
SUFFIX = '_make_img'


def request(build_dir):
    query = build_dir / '.cmake/api/v1/query' / CLIENT
    try:
        query.mkdir(parents=True, exist_ok=True)
        for name in ('codemodel-v2', 'cmakeFiles-v1'):
            with (query / name).open('a'):
                pass
    except OSError:
        return False
    return True


def configured_package_targets(project, build_dir, build_type, *, on_missing=None):
    """Return names inferred from target spelling, without assuming they publish."""
    reply = build_dir / '.cmake/api/v1/reply'
    index = max(reply.glob('index-*.json'), default=None)
    if index is None:
        return on_missing
    try:
        replies = read_json(index)['reply']
        if CLIENT not in replies:
            return on_missing
        responses = replies[CLIENT]
        model = read_json(reply / responses['codemodel-v2']['jsonFile'])
        inputs = read_json(reply / responses['cmakeFiles-v1']['jsonFile'])
        for document in (model, inputs):
            roots = document['paths']
            if Path(roots['source']).resolve() != project or Path(roots['build']).resolve() != build_dir:
                return None

        # File API replies describe the last successful generation. A native
        # build can fail on a missing target before it reruns CMake, especially
        # with Make. Include nested rules and generated configuration inputs.
        generated_at = index.stat().st_mtime_ns
        if any((project / entry['path']).stat().st_mtime_ns > generated_at for entry in inputs['inputs']):
            return None
        configurations = [entry for entry in model['configurations'] if entry['name'] == build_type]
        if len(configurations) != 1:
            return None
        targets = (target['name'] for target in configurations[0]['targets'])
        names = (target[:-len(SUFFIX)] for target in targets if target.endswith(SUFFIX))
        return frozenset(name for name in names if KEY_PATTERN.fullmatch(name))
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError):
        return None
