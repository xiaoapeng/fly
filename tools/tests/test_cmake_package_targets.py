"""Package guidance uses CMake's own target graph, including application targets."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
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

from build import get_cmake_cache_value
from build_actions import MissingPackageTarget, execute
from cmake_package_targets import configured_package_targets, request
from firmware_payload import PACKAGE_RECEIPT, load_artifact


SDK = Path(__file__).resolve().parents[2]
GENERATORS = [(name, tool) for name, tool in (('Unix Makefiles', 'make'), ('Ninja', 'ninja'))
              if shutil.which(tool)]


@unittest.skipUnless(shutil.which('cmake'), 'CMake is required')
class PackageTargetsTests(unittest.TestCase):
    def test_target_metadata_accepts_zero_address_and_reports_missing_fields(self):
        with TemporaryDirectory(prefix='fly target metadata ') as tmp:
            project = Path(tmp)
            (project / 'CMakeLists.txt').write_text(f"""
cmake_minimum_required(VERSION 3.21)
project(fixture NONE)
include("{SDK.as_posix()}/cmake/firmware-image.cmake")
set(CMAKE_OBJCOPY objcopy)
set(FLY_BOARD_CHIP test)
set(FLY_FIRMWARE_NAME fixture)
add_custom_target(signed_app)
set_target_properties(signed_app PROPERTIES
    FLY_FIRMWARE_PARTITION APP FLY_FIRMWARE_ADDRESS 0
    FLY_FIRMWARE_VERSION 1.2.3+4 FLY_FIRMWARE_CAPACITY 4096
    FLY_FIRMWARE_BIN_FILE signed.bin FLY_FIRMWARE_IMAGES_TARGET signed_app
    FLY_FIRMWARE_ELF_FILE app.elf FLY_FIRMWARE_DEBUG_FILE app.debug
    FLY_FIRMWARE_IMAGE_FORMAT mcuboot FLY_FIRMWARE_IMAGE_METADATA app.json)
if(OMIT)
    set_property(TARGET signed_app PROPERTY FLY_FIRMWARE_${{OMIT}})
endif()
fly_add_firmware_image(default TARGETS signed_app)
""", encoding='utf-8')
            command = ['cmake', '-S', str(project), '-B', str(project / 'out')]
            self.configure(command)
            for field in ('PARTITION', 'ADDRESS', 'VERSION', 'CAPACITY', 'IMAGE_METADATA'):
                with self.subTest(field=field):
                    result = subprocess.run([*command, f'-DOMIT={field}'], capture_output=True, text=True, timeout=30)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(f'FLY_FIRMWARE_{field}', result.stderr)

    def test_files_include_source_and_generated_attachments(self):
        if not GENERATORS:
            self.skipTest('Make or Ninja is required')
        for generator, _ in GENERATORS:
            with self.subTest(generator=generator), TemporaryDirectory(prefix='fly files ') as tmp:
                project = Path(tmp).resolve()
                build = project / 'build'
                (project / 'app.bin').write_bytes(b'firmware')
                (project / 'release notes.txt').write_bytes(b'notes')
                (project / 'CMakeLists.txt').write_text(f"""
cmake_minimum_required(VERSION 3.21)
project(fixture NONE)
set(Python3_EXECUTABLE "{Path(sys.executable).as_posix()}")
include("{SDK.as_posix()}/cmake/firmware-image.cmake")
set(ota "${{CMAKE_BINARY_DIR}}/$<CONFIG>/firmware.ota")
add_custom_command(OUTPUT "${{ota}}"
    COMMAND "${{CMAKE_COMMAND}}" -E copy "${{CMAKE_SOURCE_DIR}}/app.bin" "${{ota}}"
    DEPENDS app.bin VERBATIM)
fly_add_firmware_image(default IMAGE_NAME fixture CHIP test
    FIRMWARE_LIST "APP:1.0.0:0:4096:${{CMAKE_SOURCE_DIR}}/app.bin"
    FILES "release notes.txt" "${{ota}}")
""", encoding='utf-8')
                self.configure(['cmake', '-S', str(project), '-B', str(build), '-G', generator,
                                '-DCMAKE_BUILD_TYPE=Debug'])
                self.configure(['cmake', '--build', str(build), '--target', 'default_make_img'])
                output = project / 'image/Debug'
                self.assertEqual((output / 'release notes.txt').read_bytes(), b'notes')
                self.assertEqual((output / 'firmware.ota').read_bytes(), b'firmware')

    def test_latest_configuration_includes_app_targets_and_nested_edits(self):
        if not GENERATORS:
            self.skipTest('Make or Ninja is required')
        for generator, _ in GENERATORS:
            with self.subTest(generator=generator), TemporaryDirectory(prefix='fly package targets ') as tmp:
                project = Path(tmp).resolve()
                build = project / 'out'
                rules = project / 'nested'
                rules.mkdir()
                (project / 'CMakeLists.txt').write_text(
                    'cmake_minimum_required(VERSION 3.21)\nproject(fixture NONE)\n'
                    'add_subdirectory(nested EXCLUDE_FROM_ALL)\n'
                    'add_custom_target(unrelated)\n',
                    encoding='utf-8',
                )
                declarations = rules / 'CMakeLists.txt'
                declarations.write_text('add_custom_target(app-release_make_img)\n'
                                        'add_custom_target(local_make_img)\n', encoding='utf-8')
                self.assertTrue(request(build))
                self.assertIsNone(configured_package_targets(project, build, 'Debug'))
                configure = ['cmake', '-S', str(project), '-B', str(build), '-G', generator,
                             '-DCMAKE_BUILD_TYPE=Debug']
                self.configure(configure)
                self.assertEqual(configured_package_targets(project, build, 'Debug'), {'app-release', 'local'})
                self.assertIsNone(configured_package_targets(project, build, 'Release'))

                declarations.write_text('add_custom_target(boot-release_make_img)\n', encoding='utf-8')
                self.assertIsNone(configured_package_targets(project, build, 'Debug', on_missing={'app-release'}))
                self.configure(configure)
                self.assertEqual(configured_package_targets(project, build, 'Debug'), {'boot-release'})

                # An unusable reply must never be mistaken for an empty graph.
                reply = max((build / '.cmake/api/v1/reply').glob('index-*.json'))
                reply.write_text('{}', encoding='utf-8')
                self.assertIsNone(configured_package_targets(project, build, 'Debug'))

    def test_available_commands_require_sdk_registration(self):
        if not GENERATORS:
            self.skipTest('Make or Ninja is required')
        for generator, _ in GENERATORS:
            with self.subTest(generator=generator), TemporaryDirectory(prefix='fly publisher choices ') as tmp:
                project = Path(tmp).resolve()
                build = project / 'build'
                paths = SimpleNamespace(project=project, cmake=build, sdk=SDK, images=project / 'image')
                (project / 'raw.bin').write_bytes(b'firmware')
                (project / 'CMakeLists.txt').write_text(f"""
cmake_minimum_required(VERSION 3.21)
project(fixture NONE)
set(Python3_EXECUTABLE "{Path(sys.executable).as_posix()}")
include("{SDK.as_posix()}/cmake/firmware-image.cmake")
include(publishers.cmake)
add_custom_target(asset-check_make_img COMMAND "${{CMAKE_COMMAND}}" -E touch "${{CMAKE_BINARY_DIR}}/asset-check-ran")
add_custom_target(custom_make_img
    COMMAND "${{Python3_EXECUTABLE}}" "{SDK.as_posix()}/tools/python/firmware_payload.py"
        --project-root "${{CMAKE_SOURCE_DIR}}" --target custom --build-type "$<CONFIG>"
        --chip test --firmware-name fixture
        --firmware-parts "APP:1.0.0:0x0:0x1000:${{CMAKE_SOURCE_DIR}}/raw.bin"
    VERBATIM)
""", encoding='utf-8')
                rules = project / 'publishers.cmake'
                rules.write_text(f"""
set(version "0.1.0")
if(DEFINED ENV{{FLY_TEST_VERSION}})
    set(version "$ENV{{FLY_TEST_VERSION}}")
endif()
fly_add_firmware_image(app-release IMAGE_NAME fixture CHIP test
    FIRMWARE_LIST "APP:${{version}}:0x0:0x1000:{(project / 'raw.bin').as_posix()}")
""", encoding='utf-8')

                def configure(_, build_type, *, force, guided):
                    if force or not (build / 'CMakeCache.txt').exists():
                        self.configure(['cmake', '-S', str(project), '-B', str(build), '-G', generator,
                                        f'-DCMAKE_BUILD_TYPE={build_type}'])

                def build_target(_, target, *, receipt, **_options):
                    env = os.environ.copy()
                    if target != 'custom_make_img':
                        env[PACKAGE_RECEIPT] = str(receipt)
                    subprocess.run(['cmake', '--build', str(build), '--target', target], check=True, env=env,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=30)

                args = SimpleNamespace(command='make-img', target='typo', build_type='Debug',
                                       tool=[], list=False, via=None, artifact=None, no_export=False)
                callbacks = dict(cache=get_cmake_cache_value, configure=configure, build_target=build_target)
                with patch('build_actions.Dispatcher') as dispatcher, patch('build_actions.enabled', return_value=True), patch(
                        'build_reporting.enabled', return_value=True), patch('user_guidance.enabled', return_value=True):
                    dispatcher.return_value.composition.actions = {}
                    dispatcher.return_value.artifact.side_effect = load_artifact
                    # Existing CLI and direct CMake builds may have no File API reply.
                    with patch.dict(os.environ, {'FLY_TEST_VERSION': '2.1.3'}):
                        configure(paths, 'Debug', force=True, guided=False)
                    args.target = 'app-release'
                    with patch('build_actions.enabled', return_value=False), redirect_stderr(io.StringIO()), \
                            redirect_stdout(io.StringIO()) as out:
                        execute(paths, args, **callbacks)
                    manifest = Path(json.loads(out.getvalue())['manifest_path'])
                    self.assertEqual(json.loads(manifest.read_text())['partitions'][0]['version'], 'v2.1.3')

                    args.target = 'typo'
                    with redirect_stderr(io.StringIO()) as stderr, self.assertRaises(MissingPackageTarget) as failure:
                        execute(paths, args, **callbacks)
                    self.assertEqual(failure.exception.returncode, 1 if generator == 'Ninja' else 2)
                    self.assertIn('make-img app-release --build-type Debug', stderr.getvalue())
                    self.assertNotIn('asset-check', stderr.getvalue())
                    self.assertNotIn('custom', stderr.getvalue())
                    self.assertFalse((build / 'asset-check-ran').exists())

                    # A first non-interactive build must discover a new nested
                    # publisher even when Make has no rule for it yet.
                    rules.write_text(rules.read_text(encoding='utf-8').replace('app-release', 'added'),
                                     encoding='utf-8')
                    args.target = 'added'
                    with patch('build_actions.enabled', return_value=False), redirect_stderr(io.StringIO()), \
                            redirect_stdout(io.StringIO()) as stdout:
                        execute(paths, args, **callbacks)
                    self.assertEqual(json.loads(stdout.getvalue())['target'], 'added')
                    self.assertTrue((project / 'image/Debug/added/manifest.json').is_file())

                    # Explicitly invoking the unregistered publisher still uses
                    # its verified CURRENT archive when it supplies no receipt.
                    args.target = 'custom'
                    with redirect_stderr(io.StringIO()) as stderr, redirect_stdout(io.StringIO()) as stdout:
                        execute(paths, args, **callbacks)
                    self.assertIn('Current package verified', stderr.getvalue())
                    self.assertEqual(json.loads(stdout.getvalue())['target'], 'custom')

                    rules.write_text('# Applications can define only custom targets.\n', encoding='utf-8')
                    args.target = 'typo'
                    with redirect_stderr(io.StringIO()) as stderr, self.assertRaises(MissingPackageTarget):
                        execute(paths, args, **callbacks)
                    self.assertIn('No confirmed firmware packages', stderr.getvalue())
                    self.assertNotIn('make-img ', stderr.getvalue())
                    self.assertFalse((build / 'asset-check-ran').exists())

    def configure(self, command):
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout)


if __name__ == '__main__':
    unittest.main()
