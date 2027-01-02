"""Regression tests for template composition and project generation."""

from argparse import ArgumentParser, Namespace
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

SDK = Path(__file__).resolve().parents[2]
SCAFFOLD = SDK / "templates/scaffold"
sys.path.insert(0, str(SDK / "tools/python"))
sys.path.insert(0, str(SDK / "tools/tests"))

import check_standalone_projects as standalone
from project_new import add_parser, creation_guidance, list_packs, project_inputs, run, write_menu
from template_packs import AvailablePacks, IncompatiblePacks, Pack, discover, from_registry, load_project, read_pack


class TemplateCompositionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="fly template packs ")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.registry = {}
        self.selection = ["board/fixture", "app/fixture"]
        self.board = {
            "target_kind": "host", "chip": None,
            "core": {"id": "native", "architecture": "fixture"},
            "arch": "x64-linux", "toolchain": "fixture", "clock_hz": None, "memories": [],
        }
        self.app = {"config_defaults": [], "expected_log": []}
        self.make_pack("board/fixture", board=self.board)
        self.make_pack("app/fixture", app=self.app)

    def make_pack(self, pack_id, destinations=(), **metadata):
        kind, name = pack_id.split("/")
        path = self.root / "packs" / pack_id / "pack.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        files = []
        for index, destination in enumerate(destinations):
            source = f"file-{index}.txt"
            (path.parent / source).write_text(f"{pack_id} {destination}\n", encoding="utf-8")
            files.append({"source": source, "destination": destination})
        path.write_text(json.dumps({
            "schema_version": 1, "id": pack_id, "kind": kind, "label": name, "files": files, **metadata,
        }), encoding="utf-8")
        self.registry[pack_id] = read_pack(path)

    def test_optional_file_is_resolved_per_combination_without_mutating_registry(self):
        self.make_pack("app/fixture", ["app/confirm.c"], app=self.app)
        self.make_pack("tool/fixture", provides=["fixture/confirmation"])
        app = self.registry["app/fixture"]
        app.data["files"][0]["if_provided"] = "fixture/confirmation"
        for extra in ([], ["tool/fixture"], []):
            composition = from_registry(self.registry, self.selection + extra, {})
            self.assertEqual(bool(composition.app.data["files"]), bool(extra))
            self.assertEqual(len(app.data["files"]), 1)

    def test_firmware_requires_one_mcu_provider_and_local_release(self):
        spec = {"app_link": "fly::custom", "app_version": "2.3.4", "release": "custom.cmake"}
        for key, value in (("app_link", "fly::x y"), ("app_version", "1.2"), ("release", "../file")):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "firmware"):
                self.make_pack("support/custom", firmware={**spec, key: value})
        self.make_pack("support/custom", firmware=spec, selectable=True)
        with self.assertRaisesRegex(ValueError, "MCU board"):
            from_registry(self.registry, self.selection + ["support/custom"], {})

        registry = discover(SDK / "templates")
        registry["support/custom"] = self.registry["support/custom"]
        selection = ["board/frdm-mcxn947-core0", "app/baremetal", "support/custom"]
        with self.assertRaisesRegex(ValueError, "Conflicting firmware"):
            from_registry(registry, selection + ["support/mcuboot"], {})
        project = from_registry(registry, selection, {})
        with self.assertRaisesRegex(ValueError, "Missing firmware.release"):
            project_inputs(SCAFFOLD, project)

        script = registry["support/custom"].path.parent / "custom.cmake"
        script.write_text("# custom release\n", encoding="utf-8")
        output = self.root / "custom"
        args = Namespace(name="custom", board="frdm-mcxn947-core0", template="baremetal",
                         pack=["support/custom"], no_tools=True, default=[], output=output)
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(run(SDK, registry, args), 0)
        self.assertIn("# custom release", (output / "CMakeLists.txt").read_text(encoding="utf-8"))
        app = (output / "app/CMakeLists.txt").read_text(encoding="utf-8")
        self.assertIn('APP VERSION "2.3.4"', app)
        self.assertIn("fly::custom", app)
        self.assertNotIn("mcuboot", app)

    def test_app_source_only_accepts_additional_application_paths(self):
        self.make_pack("support/fixture", ["app/biz/sensor.c"])
        pack = self.registry["support/fixture"]
        for dest, role in (("board/driver.c", "required"), ("app/main.c", "example"),
                           ("app/biz/a;b.c", "required"), ("app/biz/sensor.c", "unknown")):
            with self.subTest(dest=dest, role=role):
                pack.data["files"][0].update(destination=dest, app_source=role)
                pack.path.write_text(json.dumps(pack.data), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "app_source"):
                    read_pack(pack.path)

    def test_entry_variants_are_exclusive_and_reselected_for_each_project(self):
        registry = discover(SDK / "templates")
        mcu = "board/frdm-mcxn947-core0"
        for board, extras, expected in (
            (mcu, [], "app/main.c"),
            (mcu, ["support/mcuboot"], "app/boot_main.c"),
            ("board/host-linux-x64", [], "app/host_main.c"),
            (mcu, [], "app/main.c"),
        ):
            with self.subTest(board=board, extras=extras):
                selection = [board, "app/baremetal", *extras]
                project = from_registry(registry, selection, {})
                entries = [item["source"] for item in project.app.data["files"]
                           if item["destination"] == "app/main.c"]
                self.assertEqual(entries, [expected])

    def test_shared_dependency_is_resolved_once_in_stable_order(self):
        shared, feature, tool = "support/shared", "support/feature", "tool/fixture"
        symbol = "CONFIG_FIXTURE_REQUIRED"
        self.make_pack(shared, ["app/shared.c"], config_requires=[symbol])
        self.make_pack(feature, dependencies=[shared], config_requires=[symbol])
        self.make_pack("app/fixture", app=self.app, dependencies=[feature, shared])
        self.make_pack(tool, dependencies=[shared])
        selection = [*self.selection, tool]

        original = from_registry(self.registry, selection, {})
        reordered = from_registry(self.registry, selection[::-1], {})
        order = [pack.id for pack in original.packs]

        self.assertEqual(order, [pack.id for pack in reordered.packs])
        self.assertEqual(order.count(shared), 1)
        self.assertLess(order.index(shared), order.index(feature))
        self.assertLess(order.index(feature), order.index("app/fixture"))
        self.assertLess(order.index(shared), order.index(tool))
        self.assertEqual(original.config_requirements, {symbol: (shared, feature)})
        copies, defconfig = project_inputs(SCAFFOLD, original)
        self.assertEqual(list(copies), ["app/shared.c"])
        self.assertEqual(defconfig.splitlines(), [f"{symbol}=y"])
        self.assertEqual(project_inputs(SCAFFOLD, reordered), (copies, defconfig))

    def test_cmake_file_must_belong_to_a_direct_dependency(self):
        shared, intermediate = "support/shared", "support/intermediate"
        cmake = "app/shared.cmake"
        self.make_pack(shared, [cmake])
        self.make_pack(intermediate, dependencies=[shared])
        self.make_pack("app/fixture", app=self.app, cmake=cmake, dependencies=[intermediate])

        with self.assertRaisesRegex(ValueError, "must belong to this pack or an explicit dependency"):
            from_registry(self.registry, self.selection, {})

        self.make_pack("app/fixture", app=self.app, cmake=cmake, dependencies=[intermediate, shared])
        composition = from_registry(self.registry, self.selection, {})
        copies, _ = project_inputs(SCAFFOLD, composition)
        self.assertEqual(copies[cmake].parent, self.registry[shared].path.parent)

    def test_cmake_dependency_cannot_run_in_a_later_stage(self):
        tool = "tool/fixture"
        self.make_pack(tool, ["tools/fixture.cmake"], cmake="tools/fixture.cmake")
        self.make_pack("app/fixture", ["app/fixture.cmake"],
                       app=self.app, cmake="app/fixture.cmake", dependencies=[tool])

        with self.assertRaisesRegex(ValueError, f"CMake entry of app/fixture depends on later stage {tool}"):
            from_registry(self.registry, self.selection, {})

    def test_conflicting_support_defaults_are_rejected(self):
        first, second = "support/first", "support/second"
        self.make_pack(first, config_defaults=["CONFIG_FIXTURE=y"])
        self.make_pack(second, config_defaults=["CONFIG_FIXTURE=y"])
        self.make_pack("app/fixture", app=self.app, dependencies=[first, second])
        composition = from_registry(self.registry, self.selection, {})
        _, defconfig = project_inputs(SCAFFOLD, composition)
        self.assertEqual(defconfig.splitlines(), ["CONFIG_FIXTURE=y"])

        self.make_pack(second, config_defaults=["# CONFIG_FIXTURE is not set"])
        composition = from_registry(self.registry, self.selection, {})
        with self.assertRaisesRegex(ValueError, "Conflicting support defaults for CONFIG_FIXTURE"):
            project_inputs(SCAFFOLD, composition)

    def test_support_overrides_only_explicit_defaults_and_still_validates_requirements(self):
        feature, other = "support/feature", "support/other"
        app = {**self.app, "config_defaults": ["CONFIG_FIXTURE=4", "CONFIG_REQUIRED=y"]}
        self.make_pack("app/fixture", app=app, config_requires=["CONFIG_REQUIRED"])
        self.make_pack(feature, selectable=True,
                       config_default_overrides=["CONFIG_FIXTURE=8", "CONFIG_ABSENT=8"])
        self.make_pack(other, selectable=True, config_default_overrides=["CONFIG_FIXTURE=16"])

        composition = from_registry(self.registry, [*self.selection, feature], {})
        _, defconfig = project_inputs(SCAFFOLD, composition)
        self.assertEqual(defconfig.splitlines(), ["CONFIG_FIXTURE=8", "CONFIG_REQUIRED=y"])

        composition = from_registry(self.registry, [*self.selection, feature, other], {})
        with self.assertRaisesRegex(ValueError, "Conflicting support default overrides for CONFIG_FIXTURE"):
            project_inputs(SCAFFOLD, composition)

        self.make_pack(other, selectable=True, config_default_overrides=["# CONFIG_REQUIRED is not set"])
        composition = from_registry(self.registry, [*self.selection, other], {})
        with self.assertRaisesRegex(ValueError, "Required CONFIG_REQUIRED=y conflicts with the default"):
            project_inputs(SCAFFOLD, composition)

    def test_selectable_support_and_its_tool_dependency_use_the_shared_pack_rules(self):
        import kconfiglib

        feature, transport, other, hidden = "support/feature", "tool/transport", "tool/other", "support/hidden"
        self.make_pack(transport)
        self.make_pack(other)
        self.make_pack(hidden)
        self.make_pack(feature, ["app/feature.c"], selectable=True, dependencies=[transport, hidden],
                       conflicts=[other])
        parser = ArgumentParser()
        add_parser(parser.add_subparsers(dest="command", required=True), self.registry)
        output = self.root / "generated"
        args = parser.parse_args(["new", "fixture", "--board", "fixture", "--template", "fixture",
                                  "--pack", feature, "--output", str(output)])

        menu = self.root / "menu.Kconfig"
        names, _ = write_menu(menu, self.registry, SCAFFOLD)
        with patch.dict("os.environ", FLY_NEW_INITIAL_PATH=str(output)):
            config = kconfiglib.Kconfig(str(menu))
        self.assertNotIn(hidden, names)
        config.syms[names[feature]].set_value(2)
        self.assertEqual(config.syms[names[transport]].visibility, 0)
        self.assertEqual(config.syms[names[other]].visibility, 0)
        comments = [node.prompt[0] for node in config.node_iter()
                    if node.item == kconfiglib.COMMENT and kconfiglib.expr_value(node.prompt[1])]
        self.assertCountEqual(comments, ["transport (required by feature)", "other (unavailable with feature)"])
        selected = [pack for pack, symbol in names.items() if config.syms[symbol].tri_value == 2]
        self.assertEqual(selected, [*self.selection, feature])

        with redirect_stdout(StringIO()) as catalogue:
            self.assertEqual(list_packs(self.registry, args, SCAFFOLD), 0)
        self.assertIn(f"{feature} —", catalogue.getvalue())
        self.assertIn(f"{transport} —", catalogue.getvalue())

        with redirect_stdout(StringIO()), redirect_stderr(StringIO()) as errors:
            args.no_tools = True
            self.assertEqual(run(SDK, self.registry, args), 1)
            self.assertIn(transport, errors.getvalue())
            self.assertFalse(output.exists())
            args.no_tools = False
            self.assertEqual(run(SDK, self.registry, args), 0)
        self.assertTrue((output / "app/feature.c").is_file())
        composition = load_project(output)
        self.assertCountEqual([pack.id for pack in composition.packs], [*selected, transport, hidden])
        self.assertIn("Selected tools: transport", creation_guidance(output, composition))
        self.assertIn("**所选工具** · transport", (output / "README.md").read_text(encoding="utf-8"))

    def test_file_destination_collisions_leave_no_project(self):
        collisions = (
            ("app/shared.c", "app/Shared.c", "File destination conflict"),
            ("app/Fixture-Assets", "app/fixture-assets/log.c", "Destination would overwrite"),
            ("app/fixture-assets/log.c", "app/fixture-assets", "Destination would overwrite"),
        )
        for index, (first, second, diagnostic) in enumerate(collisions):
            with self.subTest(first=first, second=second):
                self.make_pack("app/fixture", [first], app=self.app)
                self.make_pack("tool/fixture", [second])
                output = self.root / f"projects-{index}" / "fixture"
                args = Namespace(name="fixture", board="fixture", template="fixture", pack=["tool/fixture"],
                                 no_tools=False, default=[], output=output)
                errors = StringIO()
                with redirect_stderr(errors):
                    self.assertEqual(run(SDK, self.registry, args), 1)
                self.assertIn(diagnostic, errors.getvalue())
                self.assertIn(second, errors.getvalue())
                self.assertFalse(output.parent.exists())

    def test_scaffold_python_cache_stays_in_sdk(self):
        sdk = self.root / "sdk"
        scripts = sdk / "templates/scaffold/tools/python"
        shutil.copytree(SCAFFOLD, sdk / "templates/scaffold")
        (scripts / "__pycache__").mkdir(exist_ok=True)
        (scripts / "__pycache__/local.pyc").touch()
        (scripts / "stale.pyc").touch()
        output = self.root / "fixture"
        args = Namespace(name="fixture", board="fixture", template="fixture", pack=None,
                         no_tools=True, default=[], output=output)
        with patch("project_new.for_board", return_value=Namespace(host_system="Linux")), \
                redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(run(sdk, self.registry, args), 0)
        self.assertTrue((output / "tools/python/setup_fly.py").is_file())
        self.assertFalse((output / "tools/python/__pycache__").exists())
        self.assertFalse((output / "tools/python/stale.pyc").exists())
        self.assertTrue((scripts / "__pycache__/local.pyc").exists())

    def test_failed_copy_cleans_partial_project_and_a_retry_can_generate(self):
        first, second = "app/shared.c", "app/mid/log.c"
        self.make_pack("app/fixture", [first, second], app=self.app)
        output = self.root / "fixture"
        args = Namespace(name="fixture", board="fixture", template="fixture", pack=None,
                         no_tools=True, default=[], output=output)
        copy_file = shutil.copy2

        def fail_second_copy(source, destination, **kwargs):
            if destination == output / second:
                self.assertTrue((output / first).is_file())
                raise OSError("injected pack copy failure")
            return copy_file(source, destination, **kwargs)

        errors = StringIO()
        with patch("project_new.shutil.copy2", side_effect=fail_second_copy), redirect_stderr(errors):
            self.assertEqual(run(SDK, self.registry, args), 1)
        self.assertIn("injected pack copy failure", errors.getvalue())
        self.assertFalse(output.exists())

        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(run(SDK, self.registry, args), 0)
        self.assertEqual(load_project(output).app.id, "app/fixture")
        self.assertTrue((output / second).is_file())

        sentinel = output / "local-notes.txt"
        sentinel.write_text("local changes\n", encoding="utf-8")
        errors = StringIO()
        with redirect_stderr(errors):
            self.assertEqual(run(SDK, self.registry, args), 1)
        self.assertIn("a path already exists", errors.getvalue())
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "local changes\n")


class MatrixCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.registry = discover(SDK / "templates")

    def replace_pack(self, pack_id, **changes):
        original = self.registry[pack_id]
        self.registry[pack_id] = Pack(original.path, {**original.data, **changes})

    def test_board_api_has_one_owner_per_mcu_project(self):
        """所有兼容的 MCU 组合共享板级接口，宿主工程不引入 MCU 实现。"""
        api = {"board/include/board/board.h", "board/include/board/log.h", "board/log.c", "board/reset.c"}
        timebase = {"board/include/board/time.h", "board/time.c", "board/timebase.cmake"}
        destinations = api | timebase
        boards = [pack for pack in self.registry.values() if pack.kind == "board"]
        apps = [pack for pack in self.registry.values() if pack.kind == "app"]
        for board in boards:
            for app in apps:
                with self.subTest(board=board.id, app=app.id):
                    try:
                        composition = from_registry(self.registry, [board.id, app.id], {})
                    except IncompatiblePacks:
                        continue
                    owners = [(item["destination"], pack.id) for pack in composition.packs
                              for item in pack.data["files"] if item["destination"] in destinations]
                    if board.data["board"]["target_kind"] == "host":
                        self.assertFalse({"support/board-api", "support/cortex-m-timebase"}
                                         & {pack.id for pack in composition.packs})
                        self.assertFalse(owners)
                    else:
                        expected = [(path, "support/board-api") for path in api]
                        if "board/timebase" in board.data.get("provides", []):
                            expected.extend((path, "support/cortex-m-timebase") for path in timebase)
                        self.assertCountEqual(owners, expected)

    def test_stm32_board_api_files_survive_generation(self):
        """生成后重读清单，确认板级接口与时基文件已安装。"""
        with tempfile.TemporaryDirectory(prefix="fly board api ") as directory:
            project = Path(directory).resolve() / "app"
            args = Namespace(name="app", board="stm32f407g-disc1", template="baremetal",
                             pack=None, no_tools=True, default=[], output=project)
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()) as errors:
                self.assertEqual(run(SDK, self.registry, args), 0, errors.getvalue())
            installed = {pack.id: pack for pack in load_project(project).packs}
            for pack_id in ("support/board-api", "support/cortex-m-timebase"):
                for item in installed[pack_id].data["files"]:
                    source = self.registry[pack_id].path.parent / item["source"]
                    self.assertEqual((project / item["destination"]).read_bytes(), source.read_bytes())

            (project / "board/log.c").unlink()
            with self.assertRaisesRegex(ValueError, "Installed file is missing: board/log.c"):
                load_project(project)

    def test_matrix_only_accepts_isolated_flash_overflow_for_small_freertos_app(self):
        board, template = "stm32f103x6", "freertos-nanosig"
        overflow = ("ld: ../fly_app section `.text' will not fit in region `FLASH'\n"
                    "ld: ../fly_app: section .heap_stack lma 0x800a3b8 adjusted to 0x800b8a4\n"
                    "ld: ../fly_app: section `.heap_stack' can't be allocated in segment 2\n"
                    "ld: region `FLASH' overflowed by 4728 bytes")
        project = Path("fixture")
        with patch.object(standalone, "run", side_effect=[RuntimeError(overflow), ""]) as run_build, \
                redirect_stdout(StringIO()) as output:
            result = standalone.build_matrix_app(project, board, template, "Release")
            self.assertEqual(result, "MinSizeRel")
            self.assertIn("Release FLASH overflow by 4728 bytes", output.getvalue())
            self.assertIn("Release", run_build.call_args_list[0].args[0])
            self.assertIn("MinSizeRel", run_build.call_args_list[1].args[0])
        for target, app, diagnostic in (
            ("other", template, overflow), (board, "baremetal-nanosig", overflow),
            (board, template, overflow + "\nundefined reference to foo"),
            (board, template, overflow.replace("FLASH", "RAM")),
            (board, template, overflow + "\n/usr/bin/ld: boot table assertion failed"),
            (board, template, overflow + "\nld.bfd: section .text LMA overlaps section .isr_vector LMA"),
        ):
            with patch.object(standalone, "run", side_effect=RuntimeError(diagnostic)) as run_build:
                with self.subTest(diagnostic=diagnostic), self.assertRaises(RuntimeError):
                    standalone.build_matrix_app(project, target, app, "Debug")
                run_build.assert_called_once()

    def test_matrix_fails_for_invalid_compositions(self):
        board = self.registry["board/hc32f460petb"]
        workspace = SDK / "unused-test-workspace"
        conflict = {"source": "fixture.c", "destination": "app/main.c"}
        cases = (
            ({"dependencies": ["support/missing"]}, "Unknown pack 'support/missing'"),
            ({"dependencies": [board.id]}, "Dependency cycle"),
            ({"board": {**board.data["board"], "clock_hz": None}}, "needs positive_integer field 'clock_hz'"),
            ({"files": [*board.data["files"], conflict]}, "File destination conflict: app/main.c"),
        )
        for changes, diagnostic in cases:
            with self.subTest(diagnostic=diagnostic):
                self.registry[board.id] = Pack(board.path, {**board.data, **changes})
                with patch.object(standalone, "discover_packs", return_value=self.registry), \
                        patch.object(standalone, "check_generated_config") as check, \
                        patch.object(standalone, "check_registered_template"):
                    with self.assertRaisesRegex(ValueError, diagnostic):
                        standalone.check_matrix(SDK, workspace, "config", "Debug")
                check.assert_not_called()

    def test_matrix_rejects_an_unknown_required_capability(self):
        for compatibility in ({}, {"boards": ["board/discontinued-evk"]}):
            with self.subTest(compatibility=compatibility):
                self.replace_pack("app/freertos-nanosig", requires=["board/freetos-clock"],
                                  compatibility=compatibility)
                with patch.object(standalone, "discover_packs", return_value=self.registry), \
                        patch.object(standalone, "check_generated_config") as check, \
                        patch.object(standalone, "check_registered_template"), redirect_stdout(StringIO()):
                    with self.assertRaisesRegex(ValueError, r"app/freertos-nanosig:.*board/freetos-clock"):
                        standalone.check_matrix(SDK, SDK / "unused-test-workspace", "config", "Debug")
                check.assert_not_called()

    def test_matrix_rejects_a_board_with_no_compatible_templates(self):
        board = "hc32f460petb"
        self.replace_pack(f"board/{board}", requires=["cpu/arm64"])
        output = StringIO()
        with patch.object(standalone, "discover_packs", return_value=self.registry), \
                patch.object(standalone, "check_generated_config") as check, \
                patch.object(standalone, "check_registered_template"), redirect_stdout(output):
            with self.assertRaisesRegex(RuntimeError, f"{board}: no compatible APP templates"):
                standalone.check_matrix(SDK, SDK / "unused-test-workspace", "config", "Debug")
        check.assert_not_called()
        self.assertIn(f"board/{board} needs cpu/arm64", output.getvalue())

    def test_matrix_reports_explicit_incompatibilities(self):
        self.replace_pack("app/baremetal-nanosig", compatibility={"boards": ["board/frdm-mcxn947-core0"]})
        output = StringIO()
        with patch.object(standalone, "discover_packs", return_value=self.registry), \
                patch.object(standalone, "check_generated_config") as check, \
                patch.object(standalone, "check_registered_template"), redirect_stdout(output):
            standalone.check_matrix(SDK, SDK / "unused-test-workspace", "config", "Debug")
        host = "host-macos-arm64"
        host_templates = [call.args[3] for call in check.call_args_list if call.args[2]["id"] == host]
        self.assertEqual(host_templates, ["baremetal"])
        self.assertIn(f"{host}-freertos-nanosig: SKIP (Missing capabilities:", output.getvalue())
        self.assertIn("Incompatible with board/hc32f460petb", output.getvalue())
        self.assertIn(f"{host}: 1 checked, 2 skipped", output.getvalue())

    def test_renode_model_support_is_still_required(self):
        unsupported = ["board/host-macos-arm64", "app/baremetal", "tool/renode"]
        with self.assertRaisesRegex(IncompatiblePacks, "Expected exactly one verified model"):
            from_registry(self.registry, unsupported, {})
        catalogue = AvailablePacks(self.registry)
        self.assertFalse(catalogue.is_available(*unsupported))
        self.assertTrue(catalogue.is_available("board/frdm-mcxn947-core0", "app/freertos-nanosig", "tool/renode"))


class NanosigTemplateInstallationTests(unittest.TestCase):
    def test_shared_support_files_and_requirements_survive_generation(self):
        registry = discover(SDK / "templates")
        shared = registry["support/nanosig-app"]
        installed_files = ("app/biz/heartbeat.c", "app/mid/nanosig_log.c")
        board = "frdm-mcxn947-core0"

        with tempfile.TemporaryDirectory(prefix="fly nanosig templates ") as directory:
            for template, scheduler in (
                ("baremetal", "CONFIG_PACKAGE_SCHEDULER_NONE"),
                ("baremetal-nanosig", "CONFIG_PACKAGE_SCHEDULER_NONE"),
                ("freertos-nanosig", "CONFIG_PACKAGE_SCHEDULER_FREERTOS"),
            ):
                with self.subTest(template=template):
                    output = Path(directory) / template
                    args = Namespace(name=template, board=board, template=template, pack=None,
                                     no_tools=True, default=[], output=output)
                    diagnostics = StringIO()
                    with redirect_stdout(StringIO()), redirect_stderr(diagnostics):
                        status = run(SDK, registry, args)
                    self.assertEqual(status, 0, diagnostics.getvalue())

                    installed = load_project(output)
                    selection = json.loads((output / "fly.project.json").read_text(encoding="utf-8"))["packs"]
                    self.assertEqual(selection, [f"board/{board}", f"app/{template}"])
                    self.assertEqual(installed.config_requirements[scheduler], (f"app/{template}",))
                    config = (output / "defconfig").read_text(encoding="utf-8").splitlines()
                    self.assertIn(f"{scheduler}=y", config)
                    if template == "baremetal":
                        self.assertNotIn(shared.id, {pack.id for pack in installed.packs})
                        self.assertNotIn("CONFIG_PACKAGE_NANOSIG", installed.config_requirements)
                        for destination in installed_files:
                            self.assertFalse((output / destination).exists())
                        continue

                    self.assertEqual(installed.config_requirements["CONFIG_PACKAGE_NANOSIG"], (shared.id,))
                    self.assertIn("CONFIG_PACKAGE_NANOSIG=y", config)
                    sources = {item["destination"]: item["source"] for item in shared.data["files"]}
                    for destination in installed_files:
                        self.assertEqual((output / destination).read_bytes(),
                                         (shared.path.parent / sources[destination]).read_bytes())
                    (output / installed_files[-1]).unlink()
                    with self.assertRaisesRegex(ValueError, "Installed file is missing: app/mid/nanosig_log.c"):
                        load_project(output)


if __name__ == "__main__":
    unittest.main()
