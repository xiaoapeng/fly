"""Human-facing output for interactive FLY commands."""

import os
from pathlib import Path
import re
import shlex
import sys
from time import monotonic


_outer_directory = None
_application = None


def enter_application(project, outer_directory):
    global _application, _outer_directory
    _application, _outer_directory = project, outer_directory


def enabled():
    return (os.environ.get('FLY_GUIDANCE') != '0' and
            (_application is None or os.environ.get('_FLY_APPLICATION_LAUNCHER') == '1') and
            sys.stdout.isatty() and sys.stderr.isatty())


def emit(message):
    if enabled():
        print(message, file=sys.stderr, flush=True)


def command_line(args, windows=None):
    if windows is None:
        windows = os.name == 'nt'
    if not windows:
        return shlex.join(str(arg) for arg in args)
    # These commands are pasted into cmd.exe, so quote shell metacharacters too.
    parts = []
    for arg in map(str, args):
        if re.search(r'[%"!\r\n]', arg):
            raise ValueError('Cannot safely paste this path into Command Prompt.')
        parts.append(f'"{arg}"' if re.search(r'[\s&()<>^|]', arg) else arg)
    return ' '.join(parts)


def build_command(*args):
    launcher = 'build.bat' if os.name == 'nt' else './build.sh'
    if _application is not None and _outer_directory != _application:
        launcher = _application / launcher
    return command_line((launcher, *args))


def app_path(project, path):
    path = Path(path)
    if _outer_directory is not None and _outer_directory != project:
        return str(path)
    try:
        relative = path.relative_to(project)
    except ValueError:
        return str(path)
    value = str(relative)
    return f'.{os.sep}{value}' if value.startswith('-') else value


MEMORY_ROW = re.compile(r'^\s*([\w.\-]+):\s+(\d+(?:\.\d+)?\s+[KMG]?B)\s+'
                        r'(\d+(?:\.\d+)?\s+[KMG]?B)(?:\s+\d+(?:\.\d+)?%)?\s*$')


class BuildOutput:
    """Read reports from this build only. Original lines still go to the terminal."""

    def __init__(self):
        self.memory = []
        self.stage = None
        self._memory_table = False

    def read(self, line):
        if re.match(r'^\[\s*\d+(?:%|/\d+)\] Packaging ', line):
            self.stage = 'packaging'
        elif re.match(r'^\[\s*\d+(?:%|/\d+)\] Linking ', line):
            self.stage = 'linking'
        elif re.match(r'^\[\s*\d+(?:%|/\d+)\] Building ', line):
            self.stage = 'compiling'
        if line.lstrip().startswith(('Memory region ', 'Memory region:')):
            self._memory_table = True
        elif not line.strip():
            return
        elif self._memory_table:
            row = MEMORY_ROW.fullmatch(line)
            if row:
                self.memory.append(row.groups())
            else:
                self._memory_table = False

    def describe_memory(self):
        if self.memory:
            print('Link-time allocation from this build', file=sys.stderr)
            for region, used, capacity in self.memory:
                print(f'  {region}: {used} / {capacity}', file=sys.stderr)
            sys.stderr.flush()


def describe_failure(command, args, started, error):
    if not enabled() or getattr(error, 'exit_code', None) == 130:
        return
    if command == 'make_img':
        recovery = build_command('make_img', *args)
        emit(f'\nPackaging or export did not complete ({monotonic() - started:.1f}s). '
             f'Check the diagnostic above. To retry\n  {recovery}')
    elif command == 'build':
        emit(f'\nBuild did not complete ({monotonic() - started:.1f}s). '
             f'Check the diagnostic above. To retry\n  {build_command("build", *args)}')
