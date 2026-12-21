"""List configured firmware targets independently of export providers."""

import argparse
from contextlib import redirect_stdout
import io
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'python'))

from build import get_cmake_cache_value
from build_actions import add_commands, execute


SDK = Path(__file__).resolve().parents[2]


@unittest.skipUnless(shutil.which('cmake'), 'CMake is required')
class ImageListingTests(unittest.TestCase):
    def test_current_targets_and_partitions_without_building(self):
        parser = argparse.ArgumentParser()
        add_commands(parser.add_subparsers(dest='command'))
        args = parser.parse_args(['make-img', '--list'])
        with TemporaryDirectory() as tmp, patch('build_actions.Dispatcher') as dispatcher:
            project = Path(tmp).resolve()
            paths = SimpleNamespace(sdk=SDK, project=project, cmake=project / 'build/cmake')
            rules = project / 'CMakeLists.txt'
            base = f"""
cmake_minimum_required(VERSION 3.21)
project(fixture NONE)
include("{SDK.as_posix()}/cmake/firmware-image.cmake")
set(FLY_BOARD_CHIP test)
set(FLY_FIRMWARE_NAME fixture)
"""
            def configure(paths, build_type, *, query):
                self.assertTrue(query)
                subprocess.run(['cmake', '-S', project, '-B', paths.cmake, f'-DCMAKE_BUILD_TYPE={build_type}'],
                               check=True, stdout=subprocess.PIPE, timeout=30)

            def listing(declarations):
                rules.write_text(base + declarations, encoding='utf-8')
                with redirect_stdout(io.StringIO()) as output:
                    execute(paths, args, cache=get_cmake_cache_value, configure=configure,
                            build_target=Mock(side_effect=AssertionError('unexpected build')))
                return output.getvalue()

            output = listing("""
fly_add_firmware_image(default FIRMWARE_LIST BOOT:1:0:4:boot.bin APP:1:4:8:app.bin)
fly_add_firmware_image(update FIRMWARE_LIST APP:1:4:8:app.bin)
""")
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
