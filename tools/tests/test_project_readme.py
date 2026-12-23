"""Standalone generation and creation guidance regressions."""

from argparse import Namespace
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path, PureWindowsPath
import re
from shlex import quote
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.parse import unquote

SDK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SDK / "tools/python"))

import project_new
from template_packs import discover, from_registry, read_pack


FRDM = "board/frdm-mcxn947-core0"
RENODE = "tool/renode"
JLINK = "tool/jlink"
LOCK = {"url": "https://example.invalid/sdk.git", "commit": "0" * 40}


class Terminal(StringIO):
    def isatty(self):
        return True


class ProjectReadmeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = discover(SDK / "templates")

    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix="fly readme tests ")
        self.addCleanup(workspace.cleanup)
        self.workspace = Path(workspace.name).resolve()

    def generate(self, board=FRDM, app="baremetal", tools=(), defaults=None, lock=None, name="sample"):
        selection = [board, f"app/{app}", *tools]
        defaults = defaults or {}
        composition = from_registry(self.registry, selection, defaults)
        copies, config = project_new.project_inputs(SDK / "templates/scaffold", composition)
        destination = Path(tempfile.mkdtemp(dir=self.workspace)) / name
        with patch.object(project_new, "sdk_lock", return_value=LOCK if lock is None else lock):
            project_new.generate(SDK, destination, name, composition, selection, defaults, copies, config)
        readme = (destination / "README.md").read_text(encoding="utf-8")
        self.assertTrue(readme.startswith(f"# {name}\n"))
        self.assertIn("创建时配置", readme)
        self.assertNotIn(str(SDK), readme)
        self.assertNotIn(str(destination), readme)
        self.assertNotRegex(readme, r"@[A-Z_]+@|\{source\}")
        guide = destination / "docs/tools.md"
        self.assertEqual(guide.is_file(), bool(composition.actions))
        self.assertEqual("(docs/tools.md)" in readme, guide.is_file())
        self.overview = readme
        rules = destination / "AGENTS.md"
        instructions = rules.read_text(encoding="utf-8")
        self.assertNotRegex(instructions, r"@[A-Z_]+@")
        self.assertIn(composition.app.label, instructions)
        self.assertIn(composition.board.label, instructions)
        self.assertIn("(docs/c-style.md)", instructions)
        for path in ("docs/nanosig.md", "boot/README.md", "docs/tools.md", "boot/shell.md", "tools/jlink-boot.md"):
            self.assertEqual(f"({path})" in instructions, (destination / path).is_file(), path)
        if app == "baremetal" and not tools:
            for word in ("nanosig", "freertos", "mcuboot", "renode", "j-link"):
                self.assertNotIn(word, instructions.lower())
        self.assertEqual((destination / "docs/nanosig.md").is_file(),
                         any(pack.id == "support/nanosig-app" for pack in composition.packs))
        for file in [destination / "README.md", rules, *(destination / "docs").glob("*.md")]:
            content = file.read_text(encoding="utf-8")
            for path in re.findall(r"\]\((?!https?://)([^)]+)\)", content):
                target, _, anchor = unquote(path).partition("#")
                linked = file.parent / target if target else file
                self.assertTrue(linked.exists(), path)
                if anchor:
                    headings = re.findall(r"^#+ (.+)$", linked.read_text(encoding="utf-8"), re.M)
                    self.assertIn(anchor, {h.lower().replace(" ", "-") for h in headings})
        self.assertLess(readme.index("## 编译与"), readme.index("## 常用修改入口"))
        self.assertLess(readme.index("## 常用修改入口"), readme.index("## 克隆与恢复"))
        return readme + (guide.read_text(encoding="utf-8") if guide.exists() else "")

    def test_full_guide_keeps_release_and_editing_in_overview(self):
        # README 渲染不依赖私钥，生成测试无需安装 imgtool。
        with patch.dict(sys.modules, keygen=Mock()):
            self.generate(app="freertos-nanosig", tools=("support/mcuboot-shell", JLINK, RENODE))
        self.assertIn(len(self.overview.splitlines()), range(100, 131))
        for item in ("./build.sh components", "build.bat make-img --list", "boot/CMakeLists.txt",
                     "APP.signed.bin", "BOOT.bin", "manifest.json", "symbols/", "*_firmware.zip",
                     "YYYYMMDD-HHMMSS", "created_at", "make-img app-only --no-export"):
            self.assertIn(item, self.overview)
        self.assertNotIn("debug --via", self.overview)

    def test_firmware_without_tools_is_only_built_and_packaged(self):
        readme = self.generate()
        self.assertIn("./build.sh partitions", readme)
        self.assertIn("application-workflow.md#配置应用存储分区", readme)
        self.assertNotIn("调整固件布局请参见", readme)
        for expected in ("./build.sh make-img", "build.bat make-img", "APP.bin", "未选择运行工具", "app/main.c"):
            self.assertIn(expected, readme)
        for expected in ("board/include/board/board.h", "board/include/board/log.h", 'target_sources(fly_app'):
            self.assertIn(expected, readme)
        for excluded in ("flash-run", "Renode", "J-Link", "debug --", "SEGGER RTT", "board/time.h", "board/boot.h"):
            self.assertNotIn(excluded, readme)

    def test_renode_documentation_is_independent_of_program_availability(self):
        path = os.environ.get("PATH", "")
        bin_dir = self.workspace / "pretend tools"
        bin_dir.mkdir()
        renode = bin_dir / ("renode.exe" if os.name == "nt" else "renode")
        renode.touch(mode=0o755)
        with patch.dict(os.environ, PATH=str(bin_dir) + os.pathsep + path):
            available = self.generate(app="baremetal-nanosig", tools=(RENODE,))
        with patch.dict(os.environ, PATH=path):
            self.assertEqual(available, self.generate(app="baremetal-nanosig", tools=(RENODE,)))
        for expected in (
            "安装 Renode 1.17.0", "自动选择唯一工具", "--duration-ms 6000", "image/logs/renode/",
            "heartbeat_period_us", "500000u", "app/biz/heartbeat.c", "log --via renode", "System (SYS)",
        ):
            self.assertIn(expected, available)
        self.assertNotIn("启用固件日志和对应的读取工具后，应看到 `heartbeat`。", available)
        self.assertIn("board/include/board/time.h", available)
        self.assertLess(available.index("./build.sh make-img"), available.index("heartbeat_period_us"))
        self.assertLess(available.index("heartbeat_period_us"), available.index("## 常用修改入口"))
        self.assertNotIn("boot ok", available)
        for excluded in ("J-Link", "connected board", "离线 ZIP", "tools available"):
            self.assertNotIn(excluded, available)

    def test_jlink_operations_distinguish_live_log_attach_and_write(self):
        readme = self.generate(tools=(JLINK,))
        for expected in (
            "将固件写入实板", "boot ok", "flash-run --via jlink",
            "log --via jlink", "实时 RTT", "debug --via jlink --profile attach",
            "flash-and-attach", "离线 ZIP", "make-img --via jlink",
        ):
            self.assertIn(expected, readme)
        for excluded in ("仿真", "--duration-ms", "回放", "heartbeat.c"):
            self.assertNotIn(excluded, readme)
        self.assertLess(readme.index("flash-run --via jlink"), readme.index("log --via jlink"))
        self.assertLess(readme.index("log --via jlink"), readme.index("boot ok"))

    def test_jlink_export_uses_sole_or_explicit_default_provider(self):
        for tools, defaults in (((JLINK,), {}), ((RENODE, JLINK), {}), ((RENODE, JLINK), {"export": "jlink"})):
            with self.subTest(tools=tools, defaults=defaults):
                readme = self.generate(tools=tools, defaults=defaults)
                self.assertIn("发布通用固件包。", readme)
                self.assertIn("`make-img` 同时通过 `jlink` 导出离线包。", readme)
                self.assertIn("`make-img --no-export`", readme)
                self.assertNotIn("- `make-img` —", readme)

    def test_shared_log_description_and_action_defaults_are_independent(self):
        for defaults in ({}, {"log": "renode"}, {"flash-run": "jlink"}):
            with self.subTest(defaults=defaults):
                readme = self.generate(app="baremetal-nanosig", tools=(RENODE, JLINK), defaults=defaults)
                for action in ("log", "flash-run"):
                    state = f"指定默认工具 `{defaults[action]}`" if action in defaults else "无默认工具"
                    self.assertIn(f"`{action}` — {state}", readme)
                self.assertEqual(readme.count("CONFIG_PACKAGE_SEGGER_RTT=y"), 1)
                self.assertIn("./build.sh flash-run --via jlink\n", readme)
                self.assertIn("./build.sh flash-run --via renode --duration-ms 6000", readme)
                self.assertNotRegex(readme, r"build(?:\.sh|\.bat) flash-run\s*\n")

    def test_freertos_has_task_and_heartbeat_source(self):
        readme = self.generate(app="freertos-nanosig", tools=(RENODE,))
        self.assertIn("FreeRTOS 任务 `run_app`", readme)
        self.assertIn("app/biz/heartbeat.c", readme)
        self.assertNotIn("裸机主循环", readme)
        self.assertNotIn("board/time.h", readme)

    def test_resource_guidance_matches_the_selected_scheduler(self):
        for app in ("baremetal", "baremetal-nanosig", "freertos-nanosig"):
            with self.subTest(app=app):
                readme = self.generate(app=app)
                self.assertEqual("config.queue_byte_capacity" in readme, app != "baremetal")
                for setting in ("FLY_APP_STACK_WORDS", "StackType_t", "xTaskCreate",
                                "Total heap size (bytes)", "FreeRTOS broker task stack (bytes)"):
                    self.assertEqual(setting in readme, app == "freertos-nanosig", setting)

    def test_all_host_targets_use_native_launchers_and_entry_source(self):
        for board in ("host-linux-x64", "host-macos-arm64", "host-windows-x64"):
            with self.subTest(board=board):
                readme = self.generate(board=f"board/{board}")
                self.assertIn("(app/main.c)", readme)
                self.assertNotIn("board/app_main.c", readme)
                self.assertIn("向终端输出日志", readme)
                self.assertIn("终端应输出 `boot ok`", readme)
                if "windows" in board:
                    self.assertIn(r"build.bat build && build\cmake\fly_app.exe", readme)
                    self.assertNotIn("./build.sh", readme)
                else:
                    self.assertIn("./build.sh build && ./build/cmake/fly_app", readme)
                    self.assertNotIn("build.bat", readme)
                for excluded in ("make-img", "flash-run", "CRC", "arm-none-eabi", "board/include/", "app/biz/"):
                    self.assertNotIn(excluded, readme)

    def extension_pack(self, **fields):
        pack = self.workspace / "pack.json"
        (pack.parent / "fixture.py").touch()
        pack.write_text(json.dumps({
            "schema_version": 1, "id": "tool/fixture", "kind": "tool", "label": "Fixture runner",
            "files": [{"source": "fixture.py", "destination": "tools/fixture.py"}],
            "actions": [{
                "name": "flash-run", "provider": "fixture", "handler": "tools/fixture.py",
                "inputs": ["artifact"], "help": "Run with the fixture adapter.",
            }],
            **fields,
        }), encoding="utf-8")
        return {"tool/fixture": read_pack(pack)}

    def test_extension_needs_only_declared_flash_run_action(self):
        with patch.dict(self.registry, self.extension_pack()):
            readme = self.generate(tools=("tool/fixture",))
        for expected in ("Fixture runner", "Run with the fixture adapter.", "flash-run --list", "--via fixture"):
            self.assertIn(expected, readme)
        for excluded in ("debug --", "Ctrl+C", "回放", "离线 ZIP", "RTT"):
            self.assertNotIn(excluded, readme)

    def test_pack_controls_file_guidance_and_preflight_order(self):
        item = {"source": "fixture.py", "destination": "tools/fixture.py",
                "readme": "Edit the adapter.", "before_build": "Prepare the fixture."}
        with patch.dict(self.registry, self.extension_pack(files=[item])):
            readme = self.generate(tools=("tool/fixture",))
        self.assertLess(readme.index("Prepare the fixture."), readme.index("./build.sh make-img"))
        self.assertIn("[`tools/fixture.py`](tools/fixture.py) — Edit the adapter.", readme)
        for key in ("before_build", "readme"):
            for value in (False, " ", "first\nsecond"):
                with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, f"Invalid file {key}"):
                    self.extension_pack(files=[{**item, key: value}])

    def test_extension_examples_fall_back_only_for_shells_that_cannot_quote_them(self):
        paths = ("images/100%/manifest.json", "images/current!/manifest.json", "images/a folder/manifest.json")
        readme_fields = {
            "name": "Fixture runner",
            "prerequisites": "Install the fixture adapter.",
            "examples": [{
                "action": "flash-run", "provider": "fixture", "description": f"Run example {index}.",
                "args": ["--artifact", path],
            } for index, path in enumerate(paths)],
        }
        with patch.dict(self.registry, self.extension_pack(readme=readme_fields)):
            readme = self.generate(tools=("tool/fixture",))
        for index, path in enumerate(paths):
            self.assertIn(f"Run example {index}.", readme)
            self.assertIn(f"./build.sh flash-run --via fixture --artifact {quote(path)}\n", readme)
        self.assertNotIn("build.bat flash-run --via fixture --artifact images/100%", readme)
        self.assertNotIn("build.bat flash-run --via fixture --artifact images/current!", readme)
        self.assertIn(f'build.bat flash-run --via fixture --artifact "{paths[2]}"', readme)
        self.assertEqual(readme.count("用 `build.bat flash-run --list` 查询该动作。"), 2)
        self.assertEqual(readme.count("Run with the fixture adapter."), 1)

    def test_sdk_lock_instructions_include_local_install_and_recovery(self):
        readme = self.generate()
        self.assertIn("本机新建工程", readme)
        self.assertIn("./build.sh setup", readme)
        self.assertIn("无法获取指定提交", readme)
        for lock in ({"url": None, "commit": LOCK["commit"]}, {"url": LOCK["url"], "commit": None}):
            readme = self.generate(lock=lock)
            self.assertIn("缺少仓库地址或完整提交号", readme)
            self.assertIn("向维护者索取", readme)
            self.assertNotIn("./build.sh setup", readme)

    def assert_project_name(self, project, name, *, host=False):
        cmake = (project / "CMakeLists.txt").read_text(encoding="utf-8")
        self.assertIn(f'project("{name}" LANGUAGES', cmake)
        if host:
            self.assertNotIn("FLY_FIRMWARE_NAME", cmake)
            self.assertNotIn("FLY_APP_VERSION", cmake)
        else:
            self.assertIn('set(FLY_FIRMWARE_NAME "${PROJECT_NAME}")', cmake)
        self.assertTrue((project / "README.md").read_text(encoding="utf-8").startswith(f"# {name}\n"))

    def test_embedded_cli_preserves_long_names(self):
        destination = self.workspace / ("long output directory " + "b" * 33)
        args = Namespace(name="a" * 40, board="frdm-mcxn947-core0", template="baremetal", pack=None,
                         no_tools=True, default=[], output=destination)
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()) as errors:
            self.assertEqual(project_new.run(SDK, self.registry, args), 0, errors.getvalue())
        self.assert_project_name(destination, args.name)

    def test_native_cli_preserves_project_name_longer_than_32_bytes(self):
        destination = self.workspace / "host output"
        args = Namespace(name="long-native-application-name-for-tool-testing", board="host-macos-arm64",
                         template="baremetal", pack=None, no_tools=True, default=[], output=destination)
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()) as errors:
            self.assertEqual(project_new.run(SDK, self.registry, args), 0, errors.getvalue())
        self.assert_project_name(destination, args.name, host=True)

    def test_menu_preserves_long_names_on_all_boards(self):
        name = "a" * 40
        args = Namespace(name=None, board=None, template=None, pack=None, no_tools=False, default=[], output=None)
        for board in (FRDM, "board/host-macos-arm64"):
            with self.subTest(board=board):
                destination = self.workspace / board.split("/")[1] / name
                picked = destination, [board, "app/baremetal"], {}
                with patch.object(project_new, "prepare_python", return_value=None), \
                        patch.object(project_new, "select_interactively", return_value=picked), \
                        patch("builtins.input", return_value="y"), patch.object(sys, "stdin", Terminal()), \
                        redirect_stdout(Terminal()), redirect_stderr(Terminal()) as errors:
                    self.assertEqual(project_new.run(SDK, self.registry, args), 0, errors.getvalue())
                self.assert_project_name(destination, name, host=board != FRDM)


class CreationGuidanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = discover(SDK / "templates")

    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix="fly create guidance ")
        self.addCleanup(workspace.cleanup)
        self.workspace = Path(workspace.name).resolve()

    def test_windows_cross_drive_uses_cd_with_drive_switch_and_quotes(self):
        selection = ["board/host-windows-x64", "app/baremetal"]
        composition = from_registry(self.registry, selection, {})
        with patch.object(project_new.os, "name", "nt"):
            result = project_new.creation_guidance(PureWindowsPath(r"Z:\FLY apps\demo"), composition)
        self.assertIn(r'cd /d "Z:\FLY apps\demo" && build.bat build', result)

    def test_cli_guidance_only_follows_success_in_interactive_output(self):
        destination = self.workspace / "app folder"
        args = Namespace(name="demonstration", board="frdm-mcxn947-core0", template="baremetal",
                         pack=[], no_tools=False, default=[], output=destination)
        with patch.dict(os.environ, FLY_GUIDANCE="1"):
            with redirect_stdout(Terminal()), redirect_stderr(Terminal()) as stderr:
                self.assertEqual(project_new.run(SDK, self.registry, args), 0)
                self.assertIn("Next · package your firmware", stderr.getvalue())
                self.assertIn(str(destination), stderr.getvalue())
            with redirect_stdout(Terminal()), redirect_stderr(Terminal()) as stderr:
                self.assertEqual(project_new.run(SDK, self.registry, args), 1)
                self.assertNotIn("Next", stderr.getvalue())
            for stdout, stderr, policy in ((Terminal(), StringIO(), "1"), (StringIO(), Terminal(), "1"),
                                           (Terminal(), Terminal(), "0")):
                with self.subTest(policy=policy, stdout=type(stdout), stderr=type(stderr)):
                    args.output = self.workspace / f"quiet-{len(list(self.workspace.iterdir()))}"
                    with patch.dict(os.environ, FLY_GUIDANCE=policy):
                        with redirect_stdout(stdout), redirect_stderr(stderr):
                            self.assertEqual(project_new.run(SDK, self.registry, args), 0)
                    self.assertNotIn("Next", stderr.getvalue())

    def test_menu_confirmation_and_cancellation(self):
        selection = [FRDM, "app/baremetal", RENODE]
        destination = self.workspace / "menu output"
        args = Namespace(name=None, board=None, template=None, pack=None, no_tools=False, default=[], output=None)
        for response in ("n", "y"):
            with self.subTest(response=response), patch.dict(os.environ, FLY_GUIDANCE="1"):
                with patch.object(project_new, "prepare_python", return_value=None), \
                        patch.object(project_new, "select_interactively", return_value=(destination, selection, {})), \
                        patch("builtins.input", return_value=response), patch.object(sys, "stdin", Terminal()), \
                        redirect_stdout(Terminal()), redirect_stderr(Terminal()) as stderr:
                    self.assertEqual(project_new.run(SDK, self.registry, args), 0)
                    self.assertEqual("Next" in stderr.getvalue(), response == "y")
                    self.assertEqual(destination.is_dir(), response == "y")


if __name__ == "__main__":
    unittest.main()
