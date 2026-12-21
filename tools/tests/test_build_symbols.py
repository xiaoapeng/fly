"""Check configured build symbols without connecting a probe or downloading sources."""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


SDK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SDK / 'tools/python'))

from action_protocol import ActionError
from build import BuildPaths
from build_actions import _build_elf
from project_actions import Dispatcher, write_build_symbols, write_cmake, write_index


class BuildSymbolTests(unittest.TestCase):
    def test_reconfiguration_only_invalidates_symbols_for_active_inputs(self):
        with TemporaryDirectory(prefix='fly symbols ') as directory:
            app = Path(directory).resolve() / 'fixture'
            subprocess.run([sys.executable, '-B', str(SDK / 'tools/python/project_new.py'), 'new', 'fixture',
                            '--board', 'frdm-mcxn947-core0', '--template', 'baremetal', '--pack', 'tool/jlink',
                            '--output', str(app)], check=True, capture_output=True, timeout=30)
            paths = BuildPaths(SDK, app)
            paths.generated.mkdir(parents=True, exist_ok=True)
            paths.config.write_text('CONFIG_PACKAGE_SEGGER_RTT=y\n')
            cmake_config = paths.generated / '.config.cmake'
            cmake_config.write_text('set(CONFIG_PACKAGE_SEGGER_RTT y)\n')
            packs = paths.cmake / 'fly-packs.cmake'
            elf, debug = paths.cmake / 'custom.Release.elf', paths.cmake / 'my-app.v2.debug'
            dispatcher = Dispatcher(app, SDK, build_dir=paths.cmake, build_type='Release')

            def configure():
                write_cmake(app, packs)
                write_index(app, paths.cmake, 'Release', 'my-app.v2', elf)

            def reject():
                with self.assertRaises(ActionError) as raised:
                    _build_elf(paths, 'Release', dispatcher)
                self.assertEqual(raised.exception.code, 'SYMBOLS_UNAVAILABLE')

            configure()
            elf.write_bytes(b'ELF')
            debug.write_bytes(b'DWARF')
            write_build_symbols(app, 'Release', elf, debug)
            original = packs.read_bytes()
            with (app / 'defconfig').open('a', encoding='utf-8') as stream:
                stream.write('# comment only\n')
            configure()
            self.assertEqual(packs.read_bytes(), original)
            self.assertEqual(_build_elf(paths, 'Release', dispatcher), (elf, debug))

            for path in (elf, debug):
                saved = path.read_bytes()
                path.write_bytes(saved + b'replaced')
                reject()
                path.write_bytes(saved)

            paths.config.write_text('# CONFIG_PACKAGE_SEGGER_RTT is not set\n')
            reject()
            cmake_config.write_text('')
            configure()
            self.assertNotEqual(packs.read_bytes(), original)
            reject()


if __name__ == '__main__':
    unittest.main()
