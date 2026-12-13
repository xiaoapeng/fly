"""Package guidance uses CMake's own target graph, including application targets."""

from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'python'))

from cmake_package_targets import configured_packages, request


@unittest.skipUnless(shutil.which('cmake'), 'CMake is required')
class PackageTargetsTests(unittest.TestCase):
    def test_latest_configuration_includes_app_targets_and_nested_edits(self):
        generators = [(name, tool) for name, tool in (('Unix Makefiles', 'make'), ('Ninja', 'ninja'))
                      if shutil.which(tool)]
        if not generators:
            self.skipTest('Make or Ninja is required')
        for generator, _ in generators:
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
                self.assertIsNone(configured_packages(project, build, 'Debug'))
                configure = ['cmake', '-S', str(project), '-B', str(build), '-G', generator,
                             '-DCMAKE_BUILD_TYPE=Debug']
                self.configure(configure)
                self.assertEqual(configured_packages(project, build, 'Debug'), {'app-release', 'local'})
                self.assertIsNone(configured_packages(project, build, 'Release'))

                declarations.write_text('add_custom_target(boot-release_make_img)\n', encoding='utf-8')
                self.assertIsNone(configured_packages(project, build, 'Debug'))
                self.configure(configure)
                self.assertEqual(configured_packages(project, build, 'Debug'), {'boot-release'})

                # An unusable reply must never be mistaken for an empty graph.
                reply = max((build / '.cmake/api/v1/reply').glob('index-*.json'))
                reply.write_text('{}', encoding='utf-8')
                self.assertIsNone(configured_packages(project, build, 'Debug'))

    def configure(self, command):
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout)


if __name__ == '__main__':
    unittest.main()
