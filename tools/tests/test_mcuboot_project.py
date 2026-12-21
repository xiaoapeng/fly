"""Exercise menu, template ownership, opt-in tooling and generated key lifecycle."""

from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

SDK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SDK / "tools/python"))
from build import BuildPaths, refresh_config, run_loadconfig
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "packages/mcuboot"))
from mcuboot_layouts import layout_profile
from project_new import project_inputs, write_menu
from template_packs import Pack, discover, from_registry, load_project

BOOT = "support/mcuboot"
SHELL = "support/mcuboot-shell"
BOARD = "frdm-mcxn947-core0"
LOCAL = SDK / ".venv" / ("Scripts/imgtool.exe" if os.name == "nt" else "bin/imgtool")
IMGTOOL = os.environ.get("FLY_MCUBOOT_IMGTOOL") or shutil.which("imgtool") or (str(LOCAL) if LOCAL.is_file() else None)


class ProjectTests(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory(prefix="fly mcuboot ")
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve()
        self.env = dict(os.environ, FLY_AUTO_SETUP_PY="0", FLY_MCUBOOT_IMGTOOL=str(self.root / "missing"))
        self.env.pop("FLY_MCUBOOT_SIGNING_KEY", None)

    def create(self, name, *args, template="freertos-nanosig", board=BOARD, success=True):
        command = [sys.executable, "-B", str(SDK / "tools/python/project_new.py"), "new", name,
                   "--board", board, "--template", template, "--output", str(self.root / name), *args]
        result = subprocess.run(command, cwd=self.root, env=self.env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=30)
        text = result.stdout.decode("utf-8", errors="replace")
        self.assertNotIn("-----BEGIN", text)
        self.assertNotIn("Traceback", text)
        self.assertEqual(result.returncode, 0 if success else 1, text)
        return text

    def test_menu_uses_the_same_board_and_template_filter(self):
        import kconfiglib
        menu = self.root / "Kconfig"
        registry = discover(SDK / "templates")
        names, _ = write_menu(menu, registry, SDK / "templates/scaffold")
        with patch.dict(os.environ, FLY_NEW_INITIAL_PATH=str(self.root / "example")):
            config = kconfiglib.Kconfig(str(menu))
        boot = config.syms[names[BOOT]]
        config.syms[names["board/" + BOARD]].set_value(2)
        for template in ("baremetal", "baremetal-nanosig", "freertos-nanosig"):
            config.syms[names["app/" + template]].set_value(2)
            self.assertEqual(boot.visibility, 2)
            self.assertEqual(boot.tri_value, 0)
            boot.set_value(2)
            self.assertEqual(config.syms[names["tool/jlink"]].visibility, 2)
            config.syms[names["tool/jlink"]].set_value(2)
            renode = config.syms[names["tool/renode"]]
            self.assertEqual(renode.visibility, 2)
            renode.set_value(2)
            selected = [pack for pack, symbol in names.items() if config.syms[symbol].tri_value == 2]
            composition = from_registry(registry, selected, {})
            self.assertEqual({pack.id for pack in composition.packs if pack.kind == "tool"},
                             {"tool/jlink", "tool/renode"})
            renode.set_value(0)
            boot.set_value(0)

    def test_menu_explains_automatic_packs_and_restores_manual_choices(self):
        import kconfiglib

        menu = self.root / "Kconfig"
        registry = discover(SDK / "templates")
        names, _ = write_menu(menu, registry, SDK / "templates/scaffold")
        with patch.dict(os.environ, FLY_NEW_INITIAL_PATH=str(self.root / "example")):
            config = kconfiglib.Kconfig(str(menu))

        def comments():
            return [node.prompt[0] for node in config.node_iter()
                    if node.item == kconfiglib.COMMENT and kconfiglib.expr_value(node.prompt[1])]

        symbols = {key: config.syms[name] for key, name in names.items()}
        symbols["board/" + BOARD].set_value(2)
        symbols["app/baremetal-nanosig"].set_value(2)
        boot, shell, probe = (symbols[key] for key in (BOOT, SHELL, "tool/jlink"))
        renode = symbols["tool/renode"]
        renode.set_value(2)
        for initial in (0, 2):
            boot.set_value(initial)
            probe.set_value(initial)
            shell.set_value(2)
            self.assertEqual((boot.visibility, probe.visibility), (0, 0))
            messages = comments()
            self.assertEqual(len(messages), 2)
            self.assertTrue(all("required by" in line for line in messages))
            self.assertEqual((renode.visibility, renode.tri_value), (2, 2))
            selected = [key for key, sym in symbols.items() if sym.tri_value]
            self.assertNotIn(BOOT, selected)
            self.assertNotIn("tool/jlink", selected)
            resolved = from_registry(registry, selected, {})
            self.assertTrue({BOOT, SHELL, "tool/jlink", "tool/renode"} <= {pack.id for pack in resolved.packs})
            shell.set_value(0)
            self.assertEqual((boot.tri_value, probe.tri_value), (initial, initial))
            self.assertEqual(comments(), [])
            self.assertEqual(renode.tri_value, 2)

    def check_sources(self, project, *, boot=False, shell=False):
        cmake = (project / "app/CMakeLists.txt").read_text(encoding="utf-8")
        for path in ("main.c", "biz/heartbeat.c", "mid/nanosig_log.c"):
            self.assertEqual(cmake.count(path), 1)
        self.assertEqual(cmake.count("biz/boot_confirm.c"), int(boot))
        self.assertEqual(cmake.count("mid/console.c"), int(shell))
        for path in ("app/configure.cmake", "app/nanosig.cmake", "mcuboot/console.cmake"):
            self.assertFalse((project / path).exists(), path)

    def test_plain_project_and_unsupported_combinations_need_no_imgtool(self):
        self.create("plain", "--pack", "tool/jlink")
        self.assertEqual(json.loads((self.root / "plain/partitions.json").read_text()), {"storage": []})
        self.assertFalse((self.root / "plain/mcuboot").exists())
        self.assertFalse((self.root / "plain/app/biz/boot_confirm.c").exists())
        self.assertNotIn("boot_confirm.c", (self.root / "plain/README.md").read_text())
        self.check_sources(self.root / "plain")
        cmake = self.root / "plain/app/CMakeLists.txt"
        lines = cmake.read_text(encoding="utf-8").splitlines(keepends=True)
        cmake.write_text("".join(line for line in lines if "heartbeat.c" not in line), encoding="utf-8")
        (self.root / "plain/app/biz/heartbeat.c").unlink()
        load_project(self.root / "plain")
        for header in ("boot.h", "update.h", "fw_types.h"):
            self.assertFalse((self.root / "plain/board/include/board" / header).exists(), header)
        self.assertFalse((self.root / "plain/.fly-dev-keys").exists())
        self.assertNotIn("MCUboot", (self.root / "plain/README.md").read_text(encoding="utf-8"))
        for option in (("--mcuboot",), ("--pack", BOOT)):
            self.assertRegex(self.create("bad", *option, success=False, board="nucleo-f767zi"),
                             "Incompatible with board/nucleo-f767zi|needs board/mcuboot")
            self.assertIn("pip install imgtool==2.5.0", self.create("bad", *option, success=False))
        self.assertFalse((self.root / "bad").exists())

    @unittest.skipUnless(IMGTOOL, "requires imgtool 2.5.0")
    def test_renode_only_includes_probe_for_shell(self):
        self.env["FLY_MCUBOOT_IMGTOOL"] = IMGTOOL
        for name, options, tools in (("sim", ["--mcuboot"], {"tool/renode"}),
                                     ("demo", ["--pack", SHELL], {"tool/renode", "tool/jlink"})):
            with self.subTest(name=name):
                self.create(name, *options, "--pack", "tool/renode")
                self.assertEqual(json.loads((self.root / name / "partitions.json").read_text()),
                                 {"boot": "64K", "slot": "auto", "storage": []})
                packs = load_project(self.root / name).packs
                self.assertIn(BOOT, {pack.id for pack in packs})
                self.assertEqual({pack.id for pack in packs if pack.kind == "tool"}, tools)

    @unittest.skipUnless(IMGTOOL, "requires imgtool 2.5.0")
    def test_baremetal_can_package_without_probe_log_or_event_loop(self):
        self.env["FLY_MCUBOOT_IMGTOOL"] = IMGTOOL
        self.create("standalone", "--mcuboot", "--no-tools", template="baremetal")
        project = self.root / "standalone"
        self.assertFalse(any(p.kind == "tool" for p in load_project(project).packs))
        self.assertNotIn("CONFIG_PACKAGE_SEGGER_RTT=y", (project / "defconfig").read_text())
        self.assertFalse((project / "app/biz/boot_confirm.c").exists())
        self.assertFalse((project / "tools/jlink-boot.md").exists())
        guide = (project / "boot/README.md").read_text()
        for command in ("flash-run", "./build.sh log", "--via jlink"):
            self.assertNotIn(command, guide)
        self.assertIn("board_boot_confirm()", (project / "app/main.c").read_text())
        self.assertIn("app/nanosig", self.create("bad", "--pack", SHELL, template="baremetal", success=False))

    def test_manifest_accepts_unrelated_tools_and_only_overrides_freertos_heap(self):
        registry = discover(SDK / "templates")
        other_tool = "tool/fixture"
        registry[other_tool] = Pack(self.root / "pack.json", {"id": other_tool, "kind": "tool", "files": []})
        board, freertos = f"board/{BOARD}", "app/freertos-nanosig"
        composition = from_registry(registry, [board, freertos, BOOT, other_tool], {})
        self.assertEqual([pack.id for pack in composition.packs if pack.kind == "tool"], [other_tool])

        heap = "CONFIG_PACKAGE_FREERTOS_TOTAL_HEAP_SIZE"
        for selection, expected in (([board, freertos], 4352), ([board, freertos, BOOT], 16384),
                                    ([board, "app/baremetal-nanosig", BOOT], None)):
            with self.subTest(selection=selection):
                composition = from_registry(registry, selection, {})
                _, config = project_inputs(SDK / "templates/scaffold", composition)
                values = [line for line in config.splitlines() if line.startswith(heap)]
                self.assertEqual(values, [] if expected is None else [f"{heap}={expected}"])

    @unittest.skipUnless(IMGTOOL, "requires imgtool 2.5.0")
    def test_existing_configuration_keeps_user_heap_and_rejects_disabling_mandatory_options(self):
        self.env["FLY_MCUBOOT_IMGTOOL"] = IMGTOOL
        self.create("configured", "--mcuboot")
        paths = BuildPaths(SDK, self.root / "configured")
        files = (paths.config, paths.generated / "autoconf.h", paths.generated / ".config.cmake")
        defconfig = paths.project / "defconfig"
        defaults = defconfig.read_text(encoding="utf-8")
        heap = "CONFIG_PACKAGE_FREERTOS_TOTAL_HEAP_SIZE"
        candidate = self.root / "candidate.config"

        def check_heap(value):
            for path, entry in zip(files, (f"{heap}={value}", f"#define {heap} {value}", f"set({heap} {value})")):
                self.assertIn(entry, path.read_text(encoding="utf-8").splitlines())

        with patch.dict(os.environ, {"FLY_SDK_DIR": SDK.as_posix()}):
            refresh_config(paths)
            check_heap(16384)
            candidate.write_text(defaults.replace(f"{heap}=16384", f"{heap}=24576"), encoding="utf-8")
            run_loadconfig(paths, candidate)
            defconfig.write_text(defaults.replace(f"{heap}=16384", f"{heap}=28672"), encoding="utf-8")
            refresh_config(paths)
            check_heap(24576)
            run_loadconfig(paths, defconfig)
            check_heap(28672)
            previous = [path.read_bytes() for path in files]
            symbol = "CONFIG_BOARD_BOOT"
            candidate.write_text(defaults.replace(f"{symbol}=y\n", "") + f"\n# {symbol} is not set\n",
                                 encoding="utf-8")
            with self.assertRaisesRegex(ValueError, f"requires {symbol}=y"):
                run_loadconfig(paths, candidate)
            self.assertEqual([path.read_bytes() for path in files], previous)

    @unittest.skipUnless(IMGTOOL, "requires imgtool 2.5.0")
    def test_shell_demo_installs_console_and_sender_only_when_selected(self):
        self.env["FLY_MCUBOOT_IMGTOOL"] = IMGTOOL
        for template in ("baremetal-nanosig", "freertos-nanosig"):
            with self.subTest(template=template):
                self.create(template, "--pack", SHELL, template=template)
                demo = self.root / template
                self.assertTrue({BOOT, SHELL, "tool/jlink"} <= {pack.id for pack in load_project(demo).packs})
                self.check_sources(demo, boot=True, shell=True)
                for path in ("fw_send.py", "app/mid/console.c", "app/biz/boot_confirm.c"):
                    self.assertTrue((demo / path).is_file(), path)
                self.assertIn("(boot/shell.md)", (demo / "README.md").read_text(encoding="utf-8"))
                self.assertIn("run python3 fw_send.py", (demo / "boot/shell.md").read_text(encoding="utf-8"))
                self.assertFalse((demo / "mcuboot.py").exists())

    @unittest.skipUnless(IMGTOOL, "requires imgtool 2.5.0")
    def test_authenticated_layout_and_exact_signed_capacity(self):
        self.env["FLY_MCUBOOT_IMGTOOL"] = IMGTOOL
        self.create("mcx", "--mcuboot")
        project = self.root / "mcx"
        private = project / ".fly-dev-keys/private.pem"
        public = project / "boot/public.pem"
        verify = runpy.run_path(str(SDK / "packages/mcuboot/mcuboot_image.py"))["verify_image"]
        layout = "fly:frdm-mcxn947-core0:offset"
        profile = layout_profile(layout)
        self.assertIsNotNone(profile)
        info = dict(header_size=0x400, slot_size=0xf0000, align=16, version="1.0.0+0",
                    public_key=public.read_text(), boot_size=8, boot_sha256="0" * 64,
                    trailer_size=0x2000, layout=layout)
        raw = self.root / "payload.bin"
        signed = self.root / "app.signed.bin"

        def sign(profile):
            subprocess.run([IMGTOOL, "sign", "-k", private, "--version", "1.0.0+0", "--pad-header",
                            "--header-size", "1024", "--align", "16", "--slot-size", "983040",
                            "--custom-tlv", "0xa0", profile, raw, signed], check=True, capture_output=True)
            return signed.read_bytes()

        with patch.dict(os.environ, FLY_MCUBOOT_IMGTOOL=IMGTOOL):
            raw.write_bytes(bytes(256))
            geometry = f"v1|{layout}|1024|983040|16|8192"
            other = sign(geometry.replace("frdm-mcxn947-core0", "other-board"))
            subprocess.run([IMGTOOL, "verify", "-k", public, signed], check=True, capture_output=True)
            with self.assertRaisesRegex(ValueError, "protected layout TLV"):
                verify(other, info, profile)
            with self.assertRaisesRegex(ValueError, "protected layout TLV"):
                verify(sign(layout), info, profile)
            # DER ECDSA signatures vary by a few bytes. Adjust the raw payload
            # until both complete signed files hit their exact test boundary.
            for wanted in (0xee000, 0xee001):
                size = wanted - 1024 - (8 + len(geometry)) - 80 - 71
                for _ in range(64):
                    raw.write_bytes(bytes(size))
                    data = sign(geometry)
                    if len(data) == wanted:
                        break
                    size += wanted - len(data)
                self.assertEqual(len(data), wanted)
                subprocess.run([IMGTOOL, "verify", "-k", public, signed], check=True, capture_output=True)
                if wanted == 0xee000:
                    self.assertEqual(verify(data, info, profile), raw.read_bytes())
                else:
                    with self.assertRaisesRegex(ValueError, "exceeds slot capacity"):
                        verify(data, info, profile)

    @unittest.skipUnless(IMGTOOL, "requires imgtool 2.5.0")
    def test_keys_and_examples_are_created_once_and_existing_trust_is_reusable(self):
        self.env["FLY_MCUBOOT_IMGTOOL"] = IMGTOOL
        self.assertIn("Back up", self.create("first", "--mcuboot"))
        first = self.root / "first"
        self.check_sources(first, boot=True)
        self.assertEqual({p.id for p in load_project(first).packs if p.kind == "tool"}, {"tool/jlink"})
        self.assertIn(BOOT, json.loads((first / "fly.project.json").read_text())["packs"])
        for path in ("mcuboot.py", "fw_send.py", "app/mid/console.c", "mcuboot/console.cmake", "app/biz/update.c"):
            self.assertFalse((first / path).exists(), path)
        for path in ("boot/CMakeLists.txt", "boot/main.c", "app/Kconfig", "board/include/board/boot.h",
                     "board/include/board/update.h", "board/include/board/fw_types.h",
                     "app/biz/boot_confirm.c", "boot/public.pem"):
            self.assertTrue((first / path).is_file(), path)
        overview = (first / "README.md").read_text(encoding="utf-8")
        root = (first / "CMakeLists.txt").read_text(encoding="utf-8")
        app = (first / "app/CMakeLists.txt").read_text(encoding="utf-8")
        boot = (first / "boot/CMakeLists.txt").read_text(encoding="utf-8")
        self.assertIn('fly_target_partition(fly_app APP VERSION "1.0.0+0")', app)
        self.assertIn('fly_target_partition(fly_boot BOOT VERSION "1.0.0")', boot)
        self.assertIn("add_executable(fly_boot main.c)", boot)
        self.assertIn("fly::mcuboot-app", app)
        self.assertNotIn("APP_TARGET", boot)
        self.assertNotIn("fly_app", boot)
        self.assertIn("board_boot_run();", (first / "boot/main.c").read_text(encoding="utf-8"))
        declarations = ["add_subdirectory(app .app)", "add_subdirectory(boot)",
                        "fly_add_mcuboot_image(app_signed", "fly_add_firmware_image(default TARGETS fly_boot app_signed)",
                        "fly_add_firmware_image(app-only TARGETS app_signed)"]
        positions = [root.index(item) for item in declarations]
        self.assertEqual(positions, sorted(positions))
        self.assertNotIn("app_configure_firmware", root)
        self.assertFalse((first / "mcuboot").exists())
        guide = (first / "boot/README.md").read_text(encoding="utf-8")
        self.assertLess(overview.index("先备份板上数据"), overview.index("./build.sh make-img"))
        for path in ("boot/README.md", "board/include/board/boot.h", "board/include/board/update.h"):
            self.assertIn(f"({path})", overview)
        self.assertIn("(app/biz/boot_confirm.c)", overview)
        self.assertIn("CONFIG_BOARD_UPDATE", overview)
        self.assertFalse((first / "boot/shell.md").exists())
        for text in (overview, guide):
            self.assertNotIn("mcuboot.py", text)
            self.assertNotIn("fw_send.py", text)
            self.assertNotIn("./build.sh export", text)
        self.assertIn("(tools/jlink-boot.md)", overview)
        jlink = (first / "tools/jlink-boot.md").read_text(encoding="utf-8")
        for command in ("./build.sh make-img --via jlink --artifact",
                        "./log.sh --partition BOOT", "./log.sh --partition APP"):
            self.assertIn(command, jlink)
            self.assertNotIn(command, overview)
        private = first / ".fly-dev-keys/private.pem"
        digest = sha256(private.read_bytes()).digest()
        self.create("first", "--mcuboot", success=False)
        self.env["FLY_MCUBOOT_SIGNING_KEY"] = str(private)
        self.create("other", "--pack", BOOT, template="baremetal-nanosig")
        self.assertEqual((first / "boot/public.pem").read_text(), (self.root / "other/boot/public.pem").read_text())
        self.assertFalse((self.root / "other/.fly-dev-keys").exists())
        self.assertEqual(sha256(private.read_bytes()).digest(), digest)
        self.env["FLY_MCUBOOT_SIGNING_KEY"] = str(self.root / "missing.pem")
        self.assertIn("Restore", self.create("missing", "--mcuboot", success=False))
        self.assertFalse((self.root / "missing").exists())


if __name__ == "__main__":
    unittest.main()
