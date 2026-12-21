"""List configured firmware targets independently of export providers."""

import argparse
from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'python'))

from build import BuildPaths, get_cmake_cache_value, run_command
from build_actions import add_commands


SDK = Path(__file__).resolve().parents[2]


@unittest.skipUnless(shutil.which('cmake'), 'CMake is required')
class ImageListingTests(unittest.TestCase):
    def setUp(self):
        config = patch('build.refresh_config', return_value=SimpleNamespace(syms={}))
        config.start()
        self.addCleanup(config.stop)

    def test_current_targets_and_partitions_without_building(self):
        parser = argparse.ArgumentParser()
        add_commands(parser.add_subparsers(dest='command'))
        args = parser.parse_args(['make-img', '--list'])
        with TemporaryDirectory() as tmp, patch('build_actions.Dispatcher') as dispatcher:
            project = Path(tmp).resolve()
            paths = BuildPaths(SDK, project)
            rules = project / 'CMakeLists.txt'
            base = f"""
cmake_minimum_required(VERSION 3.21)
project(fixture NONE)
include("{SDK.as_posix()}/cmake/firmware-image.cmake")
set(FLY_BOARD_CHIP test)
set(FLY_FIRMWARE_NAME fixture)
"""
            def listing(declarations):
                rules.write_text(base + declarations, encoding='utf-8')
                with redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()):
                    run_command(paths, args, [])
                return output.getvalue()

            output = listing("""
fly_add_firmware_image(default FIRMWARE_LIST BOOT:1:0:4:boot.bin APP:1:4:8:app.bin)
fly_add_firmware_image(update FIRMWARE_LIST APP:1:4:8:app.bin)
""")
            self.assertFalse((paths.cmake / 'CMakeCache.txt').exists())
            self.assertRegex(output, r'default\s+BOOT \+ APP')
            self.assertRegex(output, r'update\s+APP')
            self.assertIn('Export tools', output)
            self.assertEqual(dispatcher.return_value.list.call_args.args, ('export', 'default'))
            output = listing('fly_add_firmware_image(factory FIRMWARE_LIST CORE:1:0:8:core.bin)')
            self.assertRegex(output, r'factory\s+CORE')
            self.assertNotIn('update', output)
            self.assertEqual(dispatcher.return_value.list.call_args.args, ('export', 'factory'))
            self.assertIn('No firmware images', listing(''))
            self.assertEqual(dispatcher.return_value.list.call_args.args, ('export', None))
            args.target = 'unknown'
            listing('fly_add_firmware_image(factory FIRMWARE_LIST CORE:1:0:8:core.bin)')
            self.assertEqual(dispatcher.return_value.list.call_args.args, ('export', None))

    def test_queries_preserve_current_configuration(self):
        parser = argparse.ArgumentParser()
        commands = parser.add_subparsers(dest='command')
        commands.add_parser('components')
        add_commands(commands)
        with TemporaryDirectory() as tmp, patch('build_actions.Dispatcher'):
            project = Path(tmp).resolve()
            paths = BuildPaths(SDK, project)
            (project / 'CMakeLists.txt').write_text(f'''
cmake_minimum_required(VERSION 3.21)
project(fixture NONE)
set(FLY_RESOLVED_SDK_DIR "{SDK.as_posix()}" CACHE INTERNAL "")
set(FLY_RELEASE_VERSION_ENV FLY_APP_VERSION CACHE INTERNAL "")
if(DEFINED ENV{{FLY_APP_VERSION}})
    set(FLY_APP_VERSION "$ENV{{FLY_APP_VERSION}}" CACHE STRING "" FORCE)
endif()
set(FLY_COMPONENTS "fly::${{EXTRA}}" CACHE INTERNAL "")
set(FLY_FIRMWARE_IMAGE_TARGETS "image-${{CMAKE_BUILD_TYPE}}" CACHE INTERNAL "")
''', encoding='utf-8')
            subprocess.run(['cmake', '-S', project, '-B', paths.cmake, '-DCMAKE_BUILD_TYPE=Release',
                            '-DFLY_APP_VERSION=2.3.4+5', '-DEXTRA=custom', '-DCMAKE_EXPORT_COMPILE_COMMANDS=OFF'], check=True, capture_output=True)
            def query(*args):
                with patch.dict(os.environ, FLY_APP_VERSION='7.0.0+0'):
                    with redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()):
                        run_command(paths, parser.parse_args(args), [])
                return output.getvalue()

            self.assertIn('fly::custom', query('components'))
            self.assertIn('image-Release', query('make-img', '--list'))
            self.assertIn('image-Debug', query('make-img', '--list', '--build-type', 'Debug'))
            self.assertEqual(get_cmake_cache_value(paths.cmake, 'CMAKE_BUILD_TYPE'), 'Release')
            self.assertEqual(get_cmake_cache_value(paths.cmake, 'FLY_APP_VERSION'), '2.3.4+5')
            self.assertEqual(get_cmake_cache_value(paths.cmake, 'CMAKE_EXPORT_COMPILE_COMMANDS'), 'OFF')
            cache = paths.cmake / 'CMakeCache.txt'
            original = cache.read_bytes()
            paths = BuildPaths(project / 'other-sdk', project)
            for command in (['components'], ['make-img', '--list']):
                with self.assertRaisesRegex(ValueError, 'SDK location changed'):
                    query(*command)
                self.assertEqual(cache.read_bytes(), original)
