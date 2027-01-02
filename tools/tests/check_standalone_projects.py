#!/usr/bin/env python3
"""Validate FLY projects generated in temporary application workspaces."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

from arch_registry import discover as discover_architectures, resolve_board
from build import BuildPaths, get_cmake_cache_value, run_menuconfig
from firmware_payload import find_payload_zip
from project_new import project_name_from_path, select_interactively, write_menu
from template_packs import IncompatiblePacks, discover as discover_packs, from_registry, load_project


FRDM_BOARD = "frdm-mcxn947-core0"
FRDM_NANOSIG_SMOKES = ("baremetal-nanosig", "freertos-nanosig")
FRDM_SMOKES = ("baremetal", *FRDM_NANOSIG_SMOKES)
NANOSIG = "CONFIG_PACKAGE_NANOSIG"
BAREMETAL = "CONFIG_PACKAGE_SCHEDULER_NONE"
FREERTOS = "CONFIG_PACKAGE_SCHEDULER_FREERTOS"


def entrypoint(directory, name, *args):
    if os.name == "nt":
        return [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", "call",
                str(directory / f"{name}.bat"), *args]
    return [str(directory / f"{name}.sh"), *args]


def run(command, cwd, env=None, *, timeout=900):
    result = subprocess.run(command, cwd=cwd, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, timeout=timeout, env=env)
    if result.returncode:
        raise RuntimeError(f"{command} in {cwd} failed:\n{result.stdout[-6000:]}")
    return result.stdout


def configured_files(project):
    directory = project / "build/config"
    return {name: (directory / name).read_bytes() for name in (".config", ".config.cmake", "autoconf.h")}


def change_config(config, requests):
    lines = [line for line in config.splitlines()
             if not any(line.startswith(f"{symbol}=") or line == f"# {symbol} is not set"
                        for symbol in requests)]
    for symbol, value in requests.items():
        if value is not None:
            lines.append(f"# {symbol} is not set" if value == "n" else f"{symbol}={value}")
    return "\n".join(lines) + "\n"


def expect_config_rejection(project, command, owner, required, requested):
    result = subprocess.run(command, cwd=project, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, timeout=30)
    if not result.returncode or any(detail not in result.stdout for detail in (owner, required, requested)):
        raise RuntimeError(f"{project.name} did not reject the configuration {requested} in {command}:\n"
                           f"{result.stdout}")


def check_conflicting_import(project, owner, symbol, requests):
    previous = configured_files(project)
    candidate = project / "build/conflicting.config"
    candidate.write_text(change_config(previous[".config"].decode(), requests), encoding="utf-8")
    requested, value = next(iter(requests.items()))
    expect_config_rejection(project, entrypoint(project, "build", "loadconfig", str(candidate)),
                            owner, f"{symbol}=y", f"{requested}={value}")
    if configured_files(project) != previous:
        raise RuntimeError(f"{project.name} changed its active configuration after a rejected import")


def check_template_requirements(sdk, project, template):
    fixed_scheduler, incompatible_scheduler = ((FREERTOS, BAREMETAL) if template == "freertos-nanosig"
                                               else (BAREMETAL, FREERTOS))
    app = f"app/{template}"
    expected = {fixed_scheduler: (app,)}
    if template in FRDM_NANOSIG_SMOKES:
        expected[NANOSIG] = ("support/nanosig-app",)
    with patch.dict(os.environ, {"FLY_SDK_DIR": sdk.as_posix()}):
        kconf, _, requirements = BuildPaths(sdk, project).kconfig()
    for symbol, owners in expected.items():
        if requirements.get(symbol) != owners:
            raise RuntimeError(f"{project.name} did not record its required configuration {symbol}=y in {owners}")
        check_conflicting_import(project, owners[0], symbol, {symbol: "n"})
    check_conflicting_import(project, app, fixed_scheduler, {incompatible_scheduler: "y", fixed_scheduler: None})

    kconf.load_config(str(project / "build/config/.config"))
    member = kconf.syms[fixed_scheduler[len("CONFIG_"):]]
    if member.choice.selection is not member or any(other.visibility for other in member.choice.syms if other is not member):
        raise RuntimeError(f"{project.name} exposed an incompatible scheduler in menuconfig")
    nanosig = kconf.syms[NANOSIG[len("CONFIG_"):]]
    if template in FRDM_NANOSIG_SMOKES:
        if nanosig.str_value != "y" or 0 in nanosig.assignable:
            raise RuntimeError(f"{project.name} let menuconfig turn off its required nanosig library")
        if not kconf.syms["PACKAGE_NANOSIG_LOG_LEVEL_SYS"].visibility:
            raise RuntimeError(f"{project.name} hid the nanosig logging level in menuconfig")
    elif 0 not in nanosig.assignable:
        raise RuntimeError(f"{project.name} locked the optional nanosig library in menuconfig")
    print(f"{project.name}: menu constraints, required configuration and import rollback PASS", flush=True)


def check_fixture_menu_saves(sdk, project):
    previous = configured_files(project)
    symbol = "CONFIG_FIXTURE_REQUIRED"
    candidate = change_config(previous[".config"].decode(), {symbol: "n"})
    active = project / "build/config/.config"

    def save_in_menu(contents, *, explicit=False):
        def write_config(_):
            destination = active if explicit else Path(os.environ["KCONFIG_CONFIG"])
            destination.write_text(contents, encoding="utf-8")

        menu = SimpleNamespace(menuconfig=write_config)
        with patch.dict(os.environ, {"FLY_SDK_DIR": sdk.as_posix()}), patch.dict(sys.modules, {"menuconfig": menu}):
            run_menuconfig(BuildPaths(sdk, project))

    for explicit in (False, True):
        try:
            save_in_menu(candidate, explicit=explicit)
        except ValueError as error:
            if any(detail not in str(error) for detail in ("support/fixture-board-shared", f"{symbol}=y", f"{symbol}=n")):
                raise RuntimeError(f"menuconfig rejected the save for an unexpected reason: {error}") from error
        else:
            raise RuntimeError(f"menuconfig accepted a saved configuration with {symbol}=n")
        if configured_files(project) != previous:
            raise RuntimeError("menuconfig changed its active configuration after a rejected save")

    valid = change_config(previous[".config"].decode(), {"CONFIG_FIXTURE_NUMBER": "6200"})
    save_in_menu(valid, explicit=True)
    saved = configured_files(project)
    expected = {".config": b"CONFIG_FIXTURE_NUMBER=6200", ".config.cmake": b"set(CONFIG_FIXTURE_NUMBER 6200)",
                "autoconf.h": b"#define CONFIG_FIXTURE_NUMBER 6200"}
    if any(entry not in saved[name].splitlines() for name, entry in expected.items()):
        raise RuntimeError("menuconfig did not apply an explicit save to the active configuration")
    run(entrypoint(project, "build", "loadconfig", "defconfig"), project)
    if configured_files(project) != previous:
        raise RuntimeError("The fixture did not recover its original configuration after the menu save")


def check_native_config_rejection(project, build_type):
    previous = configured_files(project)
    active = project / "build/config/.config"
    cmake_dir = project / "build/cmake"
    invalid = change_config(previous[".config"].decode(), {NANOSIG: "n"})
    active.write_text(invalid, encoding="utf-8")
    try:
        for command in (["cmake", "--build", str(cmake_dir)], ["cmake", "-S", str(project), "-B", str(cmake_dir)]):
            expect_config_rejection(project, command, "support/nanosig-app", f"{NANOSIG}=y", f"{NANOSIG}=n")
        current = configured_files(project)
        if any(current[name] != previous[name] for name in (".config.cmake", "autoconf.h")):
            raise RuntimeError(f"{project.name} generated build files from an invalid configuration")
    finally:
        active.write_bytes(previous[".config"])
    run(entrypoint(project, "build", "build", build_type, "-j", "2"), project)
    print(f"{project.name}: direct CMake configuration rejection and recovery PASS", flush=True)


def commit(repo, message, *, allow_empty=False):
    run(["git", "add", "-A"], repo)
    command = ["git", "-c", "user.name=FLY test", "-c", "user.email=fly@example.invalid",
               "-c", "commit.gpgsign=false", "commit", "-qm", message]
    if allow_empty:
        command.append("--allow-empty")
    run(command, repo)
    return run(["git", "rev-parse", "HEAD"], repo).strip()


def template_manifest(sdk, template):
    manifest = sdk / "templates/apps" / template / "pack.json"
    return json.loads(manifest.read_text(encoding="utf-8"))


def generate(sdk, project, name, board, template, *pack_options):
    run(entrypoint(sdk, "fly", "new", name, "--board", board, "--template", template,
                   "--output", str(project), *pack_options), sdk)
    cmake = (project / "CMakeLists.txt").read_text(encoding="utf-8")
    manifest = json.loads((project / "fly.project.json").read_text(encoding="utf-8"))
    if (project / "tool").exists() or not (project / "tools/python/setup_fly.py").is_file():
        raise RuntimeError(f"{project.name} must install its SDK bootstrap under tools/ only")
    if manifest["schema_version"] != 1 or manifest["packs"][:2] != [f"board/{board}", f"app/{template}"]:
        raise RuntimeError(f"{project.name} selected the wrong board or APP pack")
    if any(tool in cmake for tool in ("FLY_JLINK_DEVICE", "add_jlink_image", "add_openocd_image", "RENODE")):
        raise RuntimeError(f"{project.name} coupled the application skeleton to a specific tool")
    app_index = cmake.find("add_subdirectory(app .app)")
    app_cmake = (project / "app/CMakeLists.txt").read_text(encoding="utf-8")
    if app_index < 0 or not all(step in app_cmake for step in (
            "add_executable(fly_app)", "target_link_libraries(fly_app PRIVATE fly::board fly::packages)",
            "fly_configure_application(fly_app)")):
        raise RuntimeError(f"{project.name} must declare and configure the application in app/")
    assembly = ("fly-packs.cmake", "FLY_PACK_SUPPORT_CMAKE", "FLY_PACK_LOG_SINKS", "FLY_PACK_TOOLS_CMAKE",
                "fly_configure_board(", "fly_link_package_libraries(", "fly_add_target_bin(",
                "app_configure_firmware(", "fly_add_firmware_payload(", "app_configure_actions(")
    if any(step in cmake for step in assembly) or (project / "tools/cmake/app-tools.cmake").exists():
        raise RuntimeError(f"{project.name} copied SDK assembly into the application")
    # 只校验当前组合应安装的文件，避免要求所有入口变体同时存在。
    load_project(project)

    misplaced_headers = sorted(header.name for header in (project / "app").glob("*.h"))
    if misplaced_headers:
        raise RuntimeError(f"{project.name} has headers directly under app/: {misplaced_headers}")
    board_dir = project / "board"
    board_include = board_dir / "include"
    misplaced_headers = sorted(
        header.relative_to(board_dir).as_posix()
        for header in board_dir.rglob("*.h")
        if header.is_file() and board_include not in header.parents
    )
    if misplaced_headers:
        raise RuntimeError(f"{project.name} has headers outside board/include/: {misplaced_headers}")


def check_frdm_layout(project, template):
    app = project / "app"
    include = app / "include"
    for relative_path in (
        "mid/firmware_info.c", "include/mid/firmware_info.h",
        "app.c", "app_runtime.c", "app_demo.c", "firmware_info.c", "runtime.c",
        "include/app.h", "include/app_runtime.h", "include/app_demo.h", "include/firmware_info.h",
        "include/runtime.h", "include/biz/heartbeat.h",
    ):
        if (app / relative_path).exists():
            raise RuntimeError(f"{project.name} unexpectedly contains app/{relative_path}")

    uses_nanosig = template in FRDM_NANOSIG_SMOKES
    for business_dir in (app / "biz", include / "biz"):
        relative_path = business_dir.relative_to(project).as_posix()
        if not business_dir.is_dir():
            raise RuntimeError(f"{project.name} is missing {relative_path}")
        if not uses_nanosig and set(business_dir.iterdir()) != {business_dir / ".gitkeep"}:
            raise RuntimeError(f"{project.name} should only contain .gitkeep in {relative_path}")
    if uses_nanosig:
        for relative_path in ("biz/heartbeat.c", "mid/nanosig_log.c"):
            if not (app / relative_path).is_file():
                raise RuntimeError(f"{project.name} is missing app/{relative_path}")


def check_sdk_pin_mismatch(command, project, env, *, expected, actual, source=None):
    result = subprocess.run(command, cwd=project, env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
    details = ["differs from fly.lock", expected, actual, "setup"]
    if source:
        details.append(source)
    if result.returncode == 0 or any(detail not in result.stdout for detail in details):
        raise RuntimeError(f"SDK pin mismatch did not report the revisions and recovery:\n{result.stdout}")


def check_sdk_setup(sdk, workspace):
    old_build = subprocess.run(entrypoint(sdk, "fly", "build"), cwd=sdk,
                               capture_output=True, text=True, timeout=30)
    if old_build.returncode == 0:
        raise RuntimeError("The SDK entry point still accepts root builds")

    origin = workspace / "SDK origin"
    origin.mkdir()
    run(["git", "init", "-q"], origin)
    (origin / "tools/python").mkdir(parents=True)
    (origin / ("fly.bat" if os.name == "nt" else "fly.sh")).touch()
    (origin / "cmake").mkdir()
    (origin / "cmake/fly-configure.cmake").touch()
    entry = origin / "tools/python/build.py"
    entry.write_text('import sys\nprint("sdk-one", *sys.argv[1:])\n', encoding="utf-8")
    pinned = commit(origin, "First SDK revision")
    entry.write_text('import sys\nprint("sdk-two", *sys.argv[1:])\n', encoding="utf-8")
    latest = commit(origin, "Second SDK revision")

    app = workspace / "original app"
    generate(sdk, app, "setup-check", FRDM_BOARD, "baremetal")
    if not run(["git", "ls-files", "--stage", "--", "build.sh"], app).startswith("100755 "):
        raise RuntimeError("New project's build.sh is missing the executable bit in Git")
    run(["git", "config", "core.filemode", "false"], app)
    (app / "build.sh").chmod(0o644)
    lock = app / "fly.lock"
    if not lock.is_file():
        raise RuntimeError("New project did not get a fly.lock")
    lock.write_text(json.dumps({"url": origin.as_uri(), "commit": pinned}), encoding="utf-8")
    commit(app, "Publish application scaffold")
    clone = workspace / "downloaded app"
    run(["git", "clone", "-q", "--", str(app), str(clone)], workspace)
    if (clone / "fly").exists() or (clone / "fly").is_symlink():
        raise RuntimeError("The application published its local FLY link")

    env = os.environ.copy()
    env.pop("FLY_ROOT", None)
    missing = subprocess.run(entrypoint(clone, "build", "build"), cwd=clone, env=env, text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
    if missing.returncode == 0 or "setup" not in missing.stdout or (clone / "fly").exists():
        raise RuntimeError(f"Build did not direct the user to SDK setup:\n{missing.stdout}")

    installed = clone / "fly"
    readme = clone / "README.md"
    with readme.open("ab") as output:
        output.write(b"\n## Maintainer's working notes\n")
    readme_before = readme.read_bytes()
    setup = entrypoint(clone, "build", "setup")
    build = entrypoint(clone, "build", "build")
    check_sdk_pin_mismatch(build, clone, dict(env, FLY_ROOT=str(origin)),
                           expected=pinned, actual=latest, source="FLY_ROOT")
    stored_path = clone / ".fly-root"
    stored_path.write_text(f"{origin}\n", encoding="utf-8")
    check_sdk_pin_mismatch(build, clone, env, expected=pinned, actual=latest, source=".fly-root")
    stored_path.unlink()
    if os.name != "nt":
        installed.symlink_to(origin, target_is_directory=True)
        check_sdk_pin_mismatch(build, clone, env, expected=pinned, actual=latest, source="fly")
        installed.unlink()
    run(["git", "clone", "-q", "--", str(origin), str(installed)], clone)
    check_sdk_pin_mismatch(build, clone, env, expected=pinned, actual=latest, source="fly")
    unmanaged = workspace / "unmanaged SDK"
    installed.rename(unmanaged)

    # The remote branch already points at latest, but setup and build follow fly.lock.
    run(setup, clone, env)
    if run(["git", "rev-parse", "HEAD"], installed).strip() != pinned:
        raise RuntimeError("Setup must install the locked SDK revision")
    if readme.read_bytes() != readme_before:
        raise RuntimeError("Installing the pinned SDK changed the application's README")
    run(setup, clone, env)
    output = run(build, clone, env)
    if "sdk-one --project-dir" not in output:
        raise RuntimeError(f"Build did not use the installed SDK:\n{output}")

    (clone / "fly.lock").write_text(json.dumps({"url": origin.as_uri(), "commit": latest}),
                                  encoding="utf-8")
    check_sdk_pin_mismatch(build, clone, env, expected=latest, actual=pinned)
    if run(["git", "rev-parse", "HEAD"], installed).strip() != pinned:
        raise RuntimeError("Build changed the installed SDK")
    run(setup, clone, env)
    output = run(build, clone, env)
    if "sdk-two --project-dir" not in output:
        raise RuntimeError(f"Build did not use the updated SDK revision:\n{output}")
    if readme.read_bytes() != readme_before:
        raise RuntimeError("Upgrading the pinned SDK changed the application's README")

    # A manual checkout can carry developer edits when its HEAD matches the lock.
    (unmanaged / "tools/python/build.py").write_text('import sys\nprint("sdk-local", *sys.argv[1:])\n',
                                                     encoding="utf-8")
    output = run(build, clone, dict(env, FLY_ROOT=str(unmanaged)))
    if "sdk-local --project-dir" not in output:
        raise RuntimeError(f"Build did not use the matching manual SDK checkout:\n{output}")
    print("SDK setup, local selection and pinned launcher validation: PASS", flush=True)


def check_native_sdk_pin(sdk, workspace):
    origin = workspace / "native SDK origin"
    origin.mkdir()
    run(["git", "init", "-q"], origin)
    (origin / ".gitignore").write_text("/.venv/\n", encoding="utf-8")
    for file in ("cmake/fly-configure.cmake", "tools/python/build.py"):
        destination = origin / file
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.touch()
    (origin / "cmake/fly-configure.cmake").write_text(
        'get_filename_component(sdk "${CMAKE_CURRENT_LIST_DIR}/.." REALPATH)\n'
        'set(FLY_RESOLVED_SDK_DIR "${sdk}" CACHE INTERNAL "Resolved fixture SDK")\n'
        'file(APPEND "${CMAKE_CURRENT_BINARY_DIR}/sdk-loaded" "SDK configured\\n")\n',
        encoding="utf-8",
    )
    installed_pin = commit(origin, "SDK for native configure")
    new_pin = commit(origin, "New SDK revision", allow_empty=True)

    app = workspace / "native app"
    generate(sdk, app, "native-pin-check", FRDM_BOARD, "baremetal")
    (app / "CMakeLists.txt").write_text('''cmake_minimum_required(VERSION 3.21)
include("${CMAKE_CURRENT_LIST_DIR}/tools/cmake/app-sdk.cmake")
include("${FLY_SDK_DIR}/cmake/fly-configure.cmake")
project(test_sdk_pin NONE)
add_custom_target(app_target)
app_add_sdk_check(app_target)
''', encoding="utf-8")
    local_sdk = app / "fly"
    if local_sdk.is_symlink():
        local_sdk.unlink()
    (app / ".fly-root").unlink(missing_ok=True)
    lock = app / "fly.lock"
    lock.write_text(json.dumps({"url": origin.as_uri(), "commit": installed_pin}), encoding="utf-8")
    env = os.environ.copy()
    env.pop("FLY_ROOT", None)
    env["FLY_AUTO_SETUP_PY"] = "0"
    run(entrypoint(app, "build", "setup"), app, env)
    command = ["cmake", "-S", str(app), f"-DPython3_EXECUTABLE:FILEPATH={sys.executable}"]

    env_a = dict(env, FLY_ROOT=str(local_sdk))
    env_b = dict(env, FLY_ROOT=str(origin))
    reused = app / "build/cmake"
    reconfigure = [*command, "-B", str(reused)]
    venv = local_sdk / ".venv"
    sdk_python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    use_sdk_python = [*reconfigure, f"-DPython3_EXECUTABLE:FILEPATH={sdk_python.as_posix()}"]
    build = ["cmake", "--build", str(reused), "--target", "app_target"]

    # Configure with the old scaffold, then apply the documented upgrade to the
    # same build directory after its cached SDK interpreter has disappeared.
    app_sdk = app / "tools/cmake/app-sdk.cmake"
    current_scaffold = app_sdk.read_bytes()
    shutil.copyfile(sdk / "tools/tests/fixtures/legacy_app_sdk.cmake", app_sdk)
    run([sys.executable, "-I", "-m", "venv", "--without-pip", str(venv)], app)
    run(use_sdk_python, app, env_a)
    run(build, app, env_a)
    shutil.rmtree(venv)
    app_sdk.write_bytes(current_scaffold)
    rules = app / "CMakeLists.txt"
    rules.write_text(rules.read_text(encoding="utf-8").replace(
        "app_add_sdk_check(app_target)", "app_add_sdk_check()\nadd_dependencies(app_target fly_check_sdk)"),
        encoding="utf-8")
    run(["cmake", "-S", str(app), "-B", str(reused)], app, env_a)
    run(build, app, env_a)
    print("Upgraded CMake scaffold recovers an existing build after SDK venv removal: PASS", flush=True)

    run([sys.executable, "-I", "-m", "venv", "--without-pip", str(venv)], app)
    run(use_sdk_python, app, env_a)
    cache = reused / "CMakeCache.txt"
    if f"Python3_EXECUTABLE:FILEPATH={sdk_python.as_posix()}" not in cache.read_text(encoding="utf-8"):
        raise RuntimeError("Native CMake did not cache the SDK interpreter")
    shutil.rmtree(venv)
    run(build, app, env_a)
    cache_a = cache.read_text(encoding="utf-8").splitlines()
    if any(line.startswith("Python3_EXECUTABLE:") and line.endswith(sdk_python.as_posix()) for line in cache_a):
        raise RuntimeError("Native CMake retained a deleted SDK interpreter")
    resolved = next((line for line in cache_a if line.startswith("FLY_RESOLVED_SDK_DIR:")), "")
    configured = reused / "sdk-loaded"
    marker_a = configured.read_bytes()
    if (not resolved or Path(resolved.partition("=")[2]).resolve() != local_sdk.resolve()
            or any(line.startswith("FLY_SDK_DIR:") for line in cache_a)):
        raise RuntimeError("Native CMake did not distinguish a resolved SDK from an explicit override")
    check_sdk_pin_mismatch(build, app, env_b, expected=installed_pin, actual=new_pin)
    check_sdk_pin_mismatch(reconfigure, app, env_b, expected=installed_pin, actual=new_pin)
    cache_after = cache.read_text(encoding="utf-8").splitlines()
    if (resolved not in cache_after or configured.read_bytes() != marker_a
            or any(line.startswith("FLY_SDK_DIR:") for line in cache_after)):
        raise RuntimeError("A rejected FLY_ROOT change altered the existing native configure state")

    check_sdk_pin_mismatch([*command, "-B", str(app / "build/explicit-cmake"), f"-DFLY_SDK_DIR:PATH={origin}"],
                           app, env_a, expected=installed_pin, actual=new_pin)
    lock.write_text(json.dumps({"url": origin.as_uri(), "commit": new_pin}), encoding="utf-8")
    check_sdk_pin_mismatch([*command, "-B", str(app / "build/managed-cmake")], app, env,
                           expected=new_pin, actual=installed_pin)
    if any((app / "build" / directory / "sdk-loaded").exists()
           for directory in ("explicit-cmake", "managed-cmake")):
        raise RuntimeError("Direct CMake loaded the SDK before validating its pin")
    print("Native CMake validates explicit, managed and reselected SDK pins: PASS", flush=True)


def check_image_links(sdk, workspace):
    images = workspace / "image output"
    images.mkdir()
    inner = images / "target CURRENT"
    outer = images / "CURRENT"
    helper = [sys.executable, "-B", str(sdk / "tools/python/image_directory_link.py")]
    for version in ("first", "second"):
        package = images / f"package {version}"
        package.mkdir()
        (package / "APP.bin").write_text(version, encoding="utf-8")
        run(helper + [str(inner), str(package)], workspace)
        run(helper + [str(outer), str(inner)], workspace)
        if (outer / "APP.bin").read_text(encoding="utf-8") != version:
            raise RuntimeError(f"CURRENT did not publish the {version} package")
    print("Firmware directory aliases: PASS", flush=True)


def current_package(project, build_type, target="default"):
    package = project / "image" / build_type
    if target != "default":
        package /= target
    manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
    if (manifest["target"], manifest["build_type"]) != (target, build_type):
        raise RuntimeError("The package directory does not match its firmware manifest")
    return package, manifest


def check_partition(package, archive, part, raw):
    binary = (package / part["bin"]["path"]).read_bytes()
    if not binary or archive.read(part["bin"]["path"]) != binary:
        raise RuntimeError(f"The archive does not contain the published {part['name']} bytes")
    if (binary != raw or len(binary) > part["capacity"] or part["bin"]["size"] != len(binary)
            or part["bin"]["sha256"] != sha256(binary).hexdigest()):
        raise RuntimeError(f"{part['name']} no longer matches the build output, digest, or capacity")


def published_zip(package, manifest):
    archive = find_payload_zip(package / "manifest.json", manifest)
    if archive is None:
        raise RuntimeError(f"Published firmware ZIP missing or invalid for {package}")
    return archive


def check_image(project, name, version, revision, build_type):
    package, manifest = current_package(project, build_type)
    if (project / "build/image").exists() or manifest["firmware_name"] != name:
        raise RuntimeError("Packaging did not use the application's image directory and firmware name")
    if any(package.glob("*_jlink.zip")):
        raise RuntimeError("Default packaging unexpectedly created a tool-specific export")
    if manifest["source"]["git_commit"] != revision:
        raise RuntimeError(f"Image did not use application HEAD {revision}")
    app, = manifest["partitions"]
    if app["name"] != "APP" or app["version"] != f"v{version}" or not app["symbols"]:
        raise RuntimeError("Application partition version or ELF is missing")
    with ZipFile(published_zip(package, manifest)) as archive:
        check_partition(package, archive, app, (project / "build/cmake/fly_app.bin").read_bytes())
        for item in app["symbols"].values():
            if item and archive.read(item["path"]) != (package / item["path"]).read_bytes():
                raise RuntimeError("The archive does not contain the published symbols")


def check_bundle_image(project, build_type):
    boot = bytes(range(176))
    (project / "boot fixture.bin").write_bytes(boot)
    cmake = project / "CMakeLists.txt"
    cmake.write_text(cmake.read_text(encoding="utf-8") + '''
set(boot_bin "${CMAKE_CURRENT_BINARY_DIR}/generated boot.bin")
set(TEST_BOOT_CAPACITY 176 CACHE STRING "Test bootloader partition capacity")
add_custom_command(OUTPUT "${boot_bin}"
    COMMAND "${CMAKE_COMMAND}" -E copy "${CMAKE_CURRENT_SOURCE_DIR}/boot fixture.bin" "${boot_bin}"
    DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/boot fixture.bin"
    VERBATIM
)
add_custom_target(test_bootloader DEPENDS "${boot_bin}")
fly_add_firmware_image(bundle
    IMAGE_NAME "${FLY_FIRMWARE_NAME}"
    CHIP "${FLY_BOARD_CHIP}"
    FIRMWARE_LIST
        "APP:0.2.7:${FLY_FLASH_ADDRESS}:0x100000:fly_app.bin"
        "BOOT:1.2.3:0x00100000:${TEST_BOOT_CAPACITY}:${boot_bin}"
    SYMBOLS APP fly_app
    DEPENDS fly_app test_bootloader
)
''', encoding="utf-8")
    command = entrypoint(project, "build", "make-img", "bundle", "--no-export")
    run(command, project)
    package, manifest = current_package(project, build_type, "bundle")
    app, boot_part = manifest["partitions"]
    if (app["name"], app["address"], boot_part["name"], boot_part["address"], boot_part["symbols"]) != (
            "APP", "0x0", "BOOT", "0x100000", None):
        raise RuntimeError("The two partitions did not retain their starting addresses and symbol ownership")
    with ZipFile(published_zip(package, manifest)) as archive:
        check_partition(package, archive, app, (project / "build/cmake/fly_app.bin").read_bytes())
        check_partition(package, archive, boot_part, boot)
    if boot_part["bin"]["size"] != 176:
        raise RuntimeError("BOOT did not fill its exact capacity")
    run(["cmake", "-S", str(project), "-B", str(project / "build/cmake"), "-DTEST_BOOT_CAPACITY=175"], project)
    failed = subprocess.run(command, cwd=project, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
    if failed.returncode == 0 or "exceeds capacity 175 bytes" not in failed.stdout:
        raise RuntimeError(f"The BOOT capacity failure was not reported correctly:\n{failed.stdout}")
    if current_package(project, build_type, "bundle") != (package, manifest):
        raise RuntimeError("Capacity failure changed the previous complete package")
    print("Application-root APP and BOOT package and capacity checks: PASS", flush=True)


def check_image_after_distclean(project, build_type):
    package, manifest = current_package(project, build_type)
    firmware = (package / "APP.bin").read_bytes()
    run(entrypoint(project, "build", "distclean"), project)
    if (project / "build").exists():
        raise RuntimeError("distclean did not remove the application build directory")
    if current_package(project, build_type) != (package, manifest) or (package / "APP.bin").read_bytes() != firmware:
        raise RuntimeError("distclean changed the current firmware package")
    with ZipFile(published_zip(package, manifest)) as archive:
        if archive.read("APP.bin") != firmware:
            raise RuntimeError("The archive did not retain the current firmware binary")
    print("Published firmware and symbols after distclean: PASS", flush=True)


def check_vscode(project):
    vscode = project / ".vscode"
    settings = json.loads((vscode / "settings.json").read_text(encoding="utf-8"))
    if settings["cmake.sourceDirectory"] != "${workspaceFolder}":
        raise RuntimeError("CMake Tools must configure the application entry point")
    if (settings["cmake.buildDirectory"] != "${workspaceFolder}/build/cmake"
            or "FLY_SDK_DIR" in settings["cmake.configureSettings"]):
        raise RuntimeError("CMake Tools must use the application build directory without forcing an SDK override")

    database_dir = project / "build/cmake"
    expected_database_arg = f"--compile-commands-dir={database_dir.resolve().as_posix()}"
    gcc = settings["cmake.configureSettings"]["CMAKE_C_COMPILER"]
    clangd_args = settings["clangd.arguments"]
    drivers = next(arg[len("--query-driver="):].split(",") for arg in clangd_args
                   if arg.startswith("--query-driver="))
    if expected_database_arg not in clangd_args or gcc not in drivers:
        raise RuntimeError("clangd must use the application's database and CMake's cross-compiler")
    kits = json.loads((vscode / "cmake-kits.json").read_text(encoding="utf-8"))
    if not any(kit["name"] == "FLY" and kit["compilers"]["C"] == gcc for kit in kits):
        raise RuntimeError("The FLY kit must use the compiler selected by CMake")
    run(["git", "check-ignore", "--", ".vscode/settings.json"], project)
    run(["git", "check-ignore", "--", ".vscode/cmake-kits.json"], project)


def check_build_outputs(sdk, project, *, host=False, target="fly_app"):
    cmake_dir = project / "build/cmake"
    cache = (cmake_dir / "CMakeCache.txt").read_text(encoding="utf-8")
    cache_paths = {}
    for line in cache.splitlines():
        if line.startswith(("CMAKE_HOME_DIRECTORY:", "FLY_RESOLVED_SDK_DIR:")):
            key, _, value = line.partition("=")
            cache_paths[key.split(":", 1)[0]] = Path(value).resolve()
    if cache_paths.get("CMAKE_HOME_DIRECTORY") != project.resolve():
        raise RuntimeError(f"{project.name} did not configure from its own CMakeLists.txt")
    if cache_paths.get("FLY_RESOLVED_SDK_DIR") != sdk.resolve():
        raise RuntimeError(f"{project.name} did not use the current SDK checkout")

    executable_name = f"{target}.exe" if host and os.name == "nt" else target
    outputs = [
        project / "build/config/.config",
        project / "build/config/.config.cmake",
        project / "build/config/autoconf.h",
        cmake_dir / "compile_commands.json",
        cmake_dir / executable_name,
    ]
    if not host:
        outputs.append(cmake_dir / f"{target}.bin")
    for path in outputs:
        if not path.is_file() or not path.stat().st_size:
            raise RuntimeError(f"{project.name} did not produce {path.relative_to(project)}")
    return cache


def check_no_firmware_trailer(project):
    binary = (project / "build/cmake/fly_app.bin").read_bytes()
    config = (project / "build/config/.config").read_text(encoding="utf-8")
    if "CONFIG_FACTORY_DATA_SUPPORTED" in config or b"Firmware info unavailable" in binary or b"CRC32 0x" in binary:
        raise RuntimeError(f"{project.name} still includes private trailer support")


def check_frdm_board_api(project, template, *, rtt):
    """核对最终 ELF 的板级接口、日志后端和裸机时基归属。"""
    directory = project / "build/cmake"
    nm = get_cmake_cache_value(directory, "CMAKE_NM")
    if not nm:
        raise RuntimeError(f"{project.name} has no CMake symbol tool")
    output = run([nm, "--defined-only", "--extern-only", str(directory / "fly_app")], project)
    symbols = {name: kind for _, kind, name in map(str.split, output.splitlines())}
    required = {"board_init", "board_idle", "board_log_write_str"}
    # 空后端和字符串入口同属 log.c，Release 构建可能内联空后端。
    if rtt:
        required.add("board_log_write")
    commands = json.loads((directory / "compile_commands.json").read_text(encoding="utf-8"))
    # LTO 可能将普通函数内联，最终 ELF 仍须保留向量表引用的中断和 RTT 控制块。
    lto = any("-flto" in item.get("command", "") for item in commands)
    missing = required.difference(symbols)
    if missing and not lto:
        raise RuntimeError(f"{project.name} missing board symbols: {sorted(missing)}")
    if ("_SEGGER_RTT" in symbols) != rtt:
        raise RuntimeError(f"{project.name} expected RTT linked={rtt}")
    # 普通裸机可保留启动文件的弱处理函数，两个 nanosig 模板都需要实际的节拍中断。
    if template in FRDM_NANOSIG_SMOKES and symbols.get("SysTick_Handler") != "T":
        raise RuntimeError(f"{project.name} requires a strong SysTick_Handler")
    timebase = {"board_time_init", "board_time_now_us"}
    uses_timebase = template == "baremetal-nanosig"
    linked = timebase.intersection(symbols)
    if (linked and not uses_timebase) or (uses_timebase and not lto and linked != timebase):
        raise RuntimeError(f"{project.name} unexpected timebase symbols: {sorted(linked)}")

    # 普通裸机也编译时基库，只有调用接口时才链接进固件。
    sources = [(Path(item["directory"]) / item["file"]).resolve() for item in commands]
    for name, expected in (("app/main.c", 1), ("board/reset.c", 1),
                           ("board/time.c", int(template != "freertos-nanosig"))):
        if sources.count((project / name).resolve()) != expected:
            raise RuntimeError(f"{project.name} expected {expected} compile commands for {name}")


def check_frdm_log_switch(project, build_type):
    """在同一构建目录关掉 RTT 再恢复，检查空实现和 RTT 切换后的链接结果。"""
    disabled = project / "build/no-rtt.config"
    config = (project / "defconfig").read_text(encoding="utf-8")
    disabled.write_text(change_config(config, {"CONFIG_PACKAGE_SEGGER_RTT": "n"}), encoding="utf-8")
    for candidate, enabled in ((disabled, False), ("defconfig", True)):
        run(entrypoint(project, "build", "loadconfig", str(candidate)), project)
        run(entrypoint(project, "build", "build", build_type, "-j", "2"), project)
        check_frdm_board_api(project, "baremetal", rtt=enabled)
    print("FRDM board log RTT -> fallback -> RTT: PASS", flush=True)


def check_frdm_project(sdk, workspace, template, build_type):
    project = workspace / template
    name = f"test-{template}"
    tools = ["tool/jlink"]
    if template == "baremetal":
        tools.append("tool/renode")
    options = [argument for tool in tools for argument in ("--pack", tool)]
    generate(sdk, project, name, FRDM_BOARD, template, *options)
    selected = json.loads((project / "fly.project.json").read_text(encoding="utf-8"))["packs"]
    if selected[2:] != tools or not all((project / "tools/packs" / tool / "pack.json").is_file() for tool in tools):
        raise RuntimeError("New applications must install one manifest per selected tool")
    asset_names = {path.name for path in (sdk / "templates/tools/jlink/assets").rglob("*") if path.is_file()}
    if not asset_names:
        raise RuntimeError("The SDK J-Link tool pack is missing its bundled assets")
    copied_assets = sorted(path.relative_to(project).as_posix()
                           for path in project.rglob("*") if path.is_file() and path.name in asset_names)
    if copied_assets:
        raise RuntimeError(f"{project.name} copied SDK J-Link binaries: {copied_assets}")
    check_frdm_layout(project, template)
    git_root = run(["git", "rev-parse", "--show-toplevel"], project).strip()
    if Path(git_root).resolve() != project.resolve():
        raise RuntimeError(f"{project} was not initialized as its own Git repository")

    tasks = json.loads((project / ".vscode/tasks.json").read_text(encoding="utf-8"))["tasks"]
    task_commands = {task["label"]: task["args"] for task in tasks}
    base_tasks = {
        "FLY: Setup": ["setup"], "FLY: Configure": ["vscode"], "FLY: Build": ["build"],
        "FLY: Make image": ["make-img"],
    }
    providers = [tool.split("/")[1] for tool in tools]
    if (any(task_commands.get(name) != args for name, args in base_tasks.items())
            or any(["flash-run", "--via", provider] not in task_commands.values() for provider in providers)):
        raise RuntimeError("New applications must include portable tasks and their discovered flash-run tasks")
    listing = run(entrypoint(project, "build", "flash-run", "--list"), project)
    if any(f"flash-run default --via {provider}" not in listing for provider in providers):
        raise RuntimeError(f"flash-run did not list the selected tool providers:\n{listing}")
    if ("(default)" in listing) != (len(providers) == 1):
        raise RuntimeError(f"flash-run did not select a default only for a single tool provider:\n{listing}")
    if template == "baremetal":
        for removed in ("flash", "run"):
            rejected = subprocess.run(entrypoint(project, "build", removed, "--list"), cwd=project,
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=30)
            if rejected.returncode != 2 or "invalid choice" not in rejected.stdout:
                raise RuntimeError(f"The retired {removed} CLI command was accepted:\n{rejected.stdout}")
    settings = json.loads((project / ".vscode/settings.json").read_text(encoding="utf-8"))
    if (settings["cmake.configureOnOpen"] is not False
            or settings["cmake.sourceDirectory"] != "${workspaceFolder}"
            or settings["cmake.buildDirectory"] != "${workspaceFolder}/build/cmake"):
        raise RuntimeError("New workspaces must configure from the application CMake entry point")
    if ((project / "setup_fly.py").exists()
            or not (project / "tools/python/setup_fly.py").is_file()):
        raise RuntimeError("New applications must store the SDK installer under tools/python")
    revision = commit(project, "Generated application")
    run(["git", "ls-files", "--error-unmatch", ".vscode/tasks.json"], project)
    if template == "baremetal":
        run(["cmake", "-S", str(project), "-B", str(project / "build/cmake"),
             f"-DCMAKE_BUILD_TYPE={build_type}", "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON"], project)
        if not (project / "build/config/autoconf.h").is_file():
            raise RuntimeError("Direct application configuration did not prepare the Kconfig header")
        run(entrypoint(project, "build", "vscode", build_type), project)
        if (project / "build/cmake/fly_app").exists():
            raise RuntimeError("The vscode command must prepare the workspace without compiling")
        check_vscode(project)
        settings_path = project / ".vscode/settings.json"
        previous = settings_path.read_text(encoding="utf-8")
        settings = json.loads(previous)
        settings["cmake.configureSettings"]["FLY_SDK_DIR"] = sdk.as_posix()
        settings_path.write_text(json.dumps(settings), encoding="utf-8")
        run(entrypoint(project, "build", "vscode", build_type), project)
        preserved = json.loads(settings_path.read_text(encoding="utf-8"))["cmake.configureSettings"]
        if preserved.get("FLY_SDK_DIR") != sdk.as_posix():
            raise RuntimeError("Refreshing VS Code discarded an explicit user SDK override")
        settings_path.write_text(previous, encoding="utf-8")
    run(entrypoint(project, "build", "build", build_type, "-j", "2"), project)
    check_build_outputs(sdk, project)
    build = project / "build/cmake"
    for artifact in ("package_build/all_package_info.txt", "compile_commands.json"):
        drivers = "nxp-mcux-freertos-drivers" in (build / artifact).read_text(encoding="utf-8")
        if drivers != (template == "freertos-nanosig"):
            raise RuntimeError(f"{template}: unexpected NXP FreeRTOS drivers in {artifact}")
    check_frdm_board_api(project, template, rtt=True)
    if template == "baremetal":
        check_frdm_log_switch(project, build_type)
    if template == "baremetal-nanosig":
        check_native_config_rejection(project, build_type)
    check_no_firmware_trailer(project)
    for expected_log in template_manifest(sdk, template)["app"]["expected_log"]:
        binary = (project / "build/cmake/fly_app.bin").read_bytes()
        message = expected_log.encode("utf-8")
        if all(message + ending not in binary for ending in (b"\0", b"\n\0")):
            raise RuntimeError(f"{project.name} did not link the expected log {expected_log!r}")
    # This matrix verifies the common package and works with an LFS-pointer checkout.
    package_command = entrypoint(project, "build", "make-img", "--no-export")
    run(package_command, project)

    for directory in ("build/", "image/"):
        run(["git", "check-ignore", "--", directory], project)
    check_vscode(project)
    check_image(project, name, "0.1.0", revision, build_type)
    if template == "baremetal":
        revision = commit(project, "Change application revision", allow_empty=True)
        run(package_command, project)
        check_image(project, name, "0.1.0", revision, build_type)
        cmake = project / "app/CMakeLists.txt"
        cmake.write_text(cmake.read_text(encoding="utf-8").replace(
            'VERSION "0.1.0"', 'VERSION "0.2.7"',
        ), encoding="utf-8")
        run(package_command, project)
        check_image(project, name, "0.2.7", revision, build_type)

        check_bundle_image(project, build_type)
        check_image_after_distclean(project, build_type)
    print(f"{template}: build and common firmware package PASS", flush=True)


def check_generated_config(sdk, workspace, board, template):
    name = f"{board['id']}-{template}"
    project = workspace / name
    generate(sdk, project, project_name_from_path(project), board["id"], template)
    if template in FRDM_SMOKES:
        entries = []
        for folder in ("app", "board"):
            for path in (project / folder).rglob("*.c"):
                source = path.read_text(encoding="utf-8")
                if re.search(r"^\s*int\s+main\s*\([^)]*\)\s*\{", source, re.M):
                    entries.append(path.relative_to(project).as_posix())
                if folder == "app" and "board_boot_confirm(" in source:
                    raise RuntimeError(f"{name} generated trial confirmation in {path} without BOOT")
        if entries != ["app/main.c"]:
            raise RuntimeError(f"{name} expected a single entry at app/main.c, got {entries}")
    selected = json.loads((project / "fly.project.json").read_text(encoding="utf-8"))
    if selected["packs"] != [f"board/{board['id']}", f"app/{template}"]:
        raise RuntimeError(f"{name} got tool packs without selecting them")
    tasks = json.loads((project / ".vscode/tasks.json").read_text(encoding="utf-8"))["tasks"]
    if any(task["args"][:1] == ["flash-run"] for task in tasks):
        raise RuntimeError(f"{name} advertised a flash-run task without a provider")
    output = run(entrypoint(project, "build", "loadconfig", "defconfig"), project)
    if any("warning:" in line.lower() for line in output.splitlines()):
        raise RuntimeError(f"{name} generated Kconfig warnings:\n{output}")

    config = (project / "build/config/.config").read_text(encoding="utf-8").splitlines()
    architecture = board["architecture"]
    expected = (project / "defconfig").read_text(encoding="utf-8").splitlines() + [
        f"{architecture.config}=y", f'CONFIG_ARCH="{architecture.id}"',
        f'CONFIG_ARCH_PROFILE="{architecture.profile}"', f'CONFIG_ARCH_CORE="{architecture.cpu}"',
        f'CONFIG_ARCH_ISA="{architecture.isa}"', f'CONFIG_ARCH_TOOLCHAIN="{architecture.toolchain}"',
    ]
    for assignment in expected:
        if assignment not in config:
            raise RuntimeError(f"{name} is missing Kconfig line {assignment!r}")
    if board["id"] == FRDM_BOARD and template in FRDM_SMOKES:
        check_template_requirements(sdk, project, template)
    print(f"{name}: Kconfig PASS", flush=True)


def check_registered_template(sdk, workspace, *, build_type=None):
    fixture = workspace / "SDK with an added template"
    fixture.mkdir()
    for launcher in ("fly.sh", "fly.bat"):
        shutil.copy2(sdk / launcher, fixture / launcher)
    for directory in ("templates", "tools/python", "cmake"):
        shutil.copytree(sdk / directory, fixture / directory, ignore=shutil.ignore_patterns("__pycache__"))
    arch_dir = fixture / "arch/experimental/fixture"
    arch_dir.mkdir(parents=True)
    for name in ("CMakeLists.txt", "Kconfig"):
        shutil.copy2(sdk / "arch" / name, fixture / "arch" / name)
    for native in discover_architectures(sdk / "arch").values():
        source = sdk / "arch" / native.relative_path
        target = fixture / "arch" / native.relative_path
        target.mkdir(parents=True)
        for name in ("arch.json", "Kconfig", "CMakeLists.txt", "gcc-config.cmake"):
            if (source / name).is_file():
                shutil.copy2(source / name, target / name)
    # This architecture is present solely through its own manifest.
    declaration = {"schema_version": 1, "id": "fixture-arch", "config": "CONFIG_ARCH_FIXTURE",
                   "isa": "riscv", "toolchain": "gcc-riscv-none-embed", "cpu": "fixture-core",
                   "march": "rv32imac", "abi": "ilp32"}
    toolchain_config = "# Fixture architecture has no additional flags\n"
    if build_type:
        native = next(arch for arch in discover_architectures(sdk / "arch").values()
                      if arch.host_system == platform.system())
        declaration = json.loads((native.directory / "arch.json").read_text(encoding="utf-8"))
        declaration.update(id="fixture-arch", config="CONFIG_ARCH_FIXTURE")
    (arch_dir / "arch.json").write_text(json.dumps(declaration), encoding="utf-8")
    (arch_dir / "gcc-config.cmake").write_text(toolchain_config, encoding="utf-8")
    (arch_dir / "CMakeLists.txt").write_text("add_library(fixture_arch INTERFACE)\n", encoding="utf-8")
    (arch_dir / "Kconfig").write_text("config ARCH_FIXTURE_CAPABILITY\n    bool\n    default y\n", encoding="utf-8")
    (fixture / "packages").mkdir()
    (fixture / "packages/Kconfig").write_text('''config FIXTURE_NUMBER
    int "Fixture number"

config FIXTURE_REQUIRED
    bool "Fixture feature" if "$(FLY_REQUIRED_CONFIG_FIXTURE_REQUIRED)" != "y"
    default y if "$(FLY_REQUIRED_CONFIG_FIXTURE_REQUIRED)" = "y"
''', encoding="utf-8")
    (fixture / "packages/CMakeLists.txt").write_text('include("${FLY_TOP_DIR}/cmake/package.cmake")\n',
                                                   encoding="utf-8")
    def pack(kind, name, files, *, source_dir=None, **metadata):
        if source_dir is None:
            root = {"app": "apps", "board": "boards", "tool": "tools"}[kind]
            source_dir = f"{root}/{name}"
        source = fixture / "templates" / source_dir
        source.mkdir(parents=True)
        for filename, (destination, content) in files.items():
            path = source / filename
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        manifest = {
            "schema_version": 1, "id": f"{kind}/{name}", "kind": kind, "label": name,
            "files": [{"source": filename, "destination": destination}
                      for filename, (destination, _) in files.items()], **metadata,
        }
        path = source / "pack.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        return path, manifest

    support_path, support = pack("support", "fixture-board-shared", {
        "init.c": ("board/init.c", "/* shared init */\n"),
        "include/fixture.h": ("board/include/fixture.h", "/* shared header */\n"),
    }, source_dir="boards/shared/custom/family", config_requires=["CONFIG_FIXTURE_REQUIRED"])
    board_path, board = pack("board", "fixture-board", {
        "board.cmake": ("board/board.cmake",
                        ("set(FLY_BOARD_HOST TRUE)\n" if build_type else "") +
                        "function(fly_configure_board target)\n"
                        "    if(NOT CONFIG_ARCH_FIXTURE_CAPABILITY OR NOT TARGET fixture_arch)\n"
                        '        message(FATAL_ERROR "The discovered architecture was not loaded")\n'
                        "    endif()\n"
                        "    target_link_libraries(${target} INTERFACE fixture_arch)\n"
                        "endfunction()\n"),
    }, cmake="board/board.cmake", dependencies=["support/fixture-board-shared"], board={
        "target_kind": "host" if build_type else "mcu", "chip": None if build_type else "Fixture",
        "core": {"id": "native" if build_type else "core0", "architecture": "fixture-core"},
        "arch": "fixture-arch", "toolchain": "fixture-gcc", "clock_hz": 6100,
        "memories": [] if build_type else [{"id": "flash", "kind": "flash", "address": 0, "size": 256}],
    })
    fixture_arch = resolve_board(discover_architectures(fixture / "arch"), board["id"], board["board"])
    if in_build_matrix(fixture_arch, "arm") or in_build_matrix(fixture_arch, "host") != bool(build_type):
        raise RuntimeError("Build matrix picked the wrong fixture architecture")
    pack("app", "fixture-template", {
        "main.c": ("app/main.c", "int main(void) { return 0; }\n"),
        "biz/fixture.c": ("app/biz/fixture.c", "/* fixture business */\n"),
    }, app={
        "expected_log": ["fixture says hello"],
        "config_defaults": ["CONFIG_FIXTURE_NUMBER=@FIXTURE_NUMBER@"],
        "board_bindings": {"FIXTURE_NUMBER": {"field": "clock_hz", "type": "positive_integer"}},
    })
    flash_id, companion_id = "tool/fixture-flash", "tool/fixture-with-companion"
    flash_handler = f"tools/packs/{flash_id}/fixture.py"
    pack("tool", "fixture-flash", {"fixture.py": (flash_handler, "# fixture\n")},
         provides=["test/fixture-transport"],
         actions=[{"name": "flash-run", "provider": "fixture-flash", "help": "Fixture flash-run",
                   "handler": flash_handler, "inputs": ["artifact"]}])
    handler = f"tools/packs/{companion_id}/fixture.py"
    pack("tool", "fixture-with-companion", {"fixture.py": (handler, "# fixture\n")},
         source_dir="experiment/nested/companion",
         requires=["test/fixture-transport"], actions=[
             {"name": "flash-run", "provider": "fixture-with-companion", "help": "Fixture alternative flash-run",
              "handler": handler, "inputs": ["artifact"]},
             {"name": "log", "provider": "fixture-with-companion", "help": "Fixture log",
              "handler": handler, "inputs": ["none"]},
         ])
    pack("tool", "fixture-impossible", {}, requires=["test/no-provider"])
    pack("board", "fixture-unavailable", {}, board=board["board"], requires=["test/no-provider"])
    catalogue = run(entrypoint(fixture, "fly", "packs", "--board", "fixture-board",
                               "--template", "fixture-template"), fixture)
    if any(name not in catalogue for name in (flash_id, "test/fixture-transport", companion_id)):
        raise RuntimeError(f"The catalogue did not discover the compatible packs and capabilities:\n{catalogue}")
    if "tool/fixture-impossible" in catalogue:
        raise RuntimeError("The catalogue advertised an impossible tool")
    from kconfiglib import Kconfig

    menu = workspace / "discovery-menu.Kconfig"
    registry = discover_packs(fixture / "templates")
    scaffold = fixture / "templates/scaffold"
    symbols, defaults = write_menu(menu, registry, scaffold)
    fixture_provider = next(symbol for symbol, action_provider in defaults.items()
                            if action_provider == ("flash-run", "fixture-flash"))
    default_path = workspace.resolve() / "suggested $(projects)" / "fixture-app"
    with patch.dict(os.environ, {"FLY_NEW_INITIAL_PATH": str(default_path)}):
        kconf = Kconfig(str(menu))
    kconf.syms[symbols["board/fixture-board"]].set_value(2)
    kconf.syms[symbols["app/fixture-template"]].set_value(2)
    for pack_id, visible in ((flash_id, True), (companion_id, True),
                             ("tool/fixture-impossible", False), ("board/fixture-unavailable", False)):
        if bool(kconf.syms[symbols[pack_id]].visibility) != visible:
            raise RuntimeError(f"The generation menu advertised incorrect availability for {pack_id}")
    default_provider = kconf.syms[fixture_provider]
    flash_choice = default_provider.choice
    if flash_choice.visibility:
        raise RuntimeError("The menu showed a default choice with zero selected providers")
    flash_pack = kconf.syms[symbols[flash_id]]
    companion_pack = kconf.syms[symbols[companion_id]]
    if flash_pack.nodes[0].parent is not companion_pack.nodes[0].parent:
        raise RuntimeError("The generation menu put the tools in separate groups")
    flash_pack.set_value(2)
    if flash_choice.visibility:
        raise RuntimeError("The menu showed a default choice with one selected provider")
    companion_pack.set_value(2)
    if not flash_choice.visibility or flash_choice.selection.nodes[0].prompt[0] != "Automatic":
        raise RuntimeError("The menu did not show an Automatic default with two selected providers")
    for symbol, (action, _) in defaults.items():
        if action == "log" and kconf.syms[symbol].choice.visibility:
            raise RuntimeError("The menu showed a default choice for an unrelated single-provider action")
    saved_versions = []
    custom_path = Path("custom projects") / "fixture-revised"
    expected_path = (Path.cwd() / custom_path).parent.resolve() / custom_path.name

    def save_menu(config):
        saved = Path(os.environ["KCONFIG_CONFIG"])
        if saved_versions:
            config.load_config(str(saved))
            config.syms[symbols[flash_id]].set_value(2)
            config.syms[fixture_provider].set_value(2)
        else:
            project_path = config.syms["NEW_PATH"]
            if project_path.nodes[0].prompt[0] != "Project path" or project_path.str_value != str(default_path):
                raise RuntimeError("The menu did not show the supplied project path as its default")
            project_path.set_value(str(custom_path))
            config.syms[symbols["board/fixture-board"]].set_value(2)
            config.syms[symbols["app/fixture-template"]].set_value(2)
            config.syms[symbols[companion_id]].set_value(2)
        config.write_config(str(saved))
        saved_versions.append(saved)

    diagnostic = StringIO()
    mock_menu = SimpleNamespace(menuconfig=save_menu)
    with patch.dict(sys.modules, {"menuconfig": mock_menu}), patch("builtins.input", return_value=""):
        with redirect_stderr(diagnostic):
            selection = select_interactively(registry, scaffold, default_path=default_path)
    expected_packs = {"board/fixture-board", "app/fixture-template", flash_id, companion_id}
    if (len(saved_versions) != 2 or saved_versions[0] != saved_versions[1]
            or "test/fixture-transport" not in diagnostic.getvalue()
            or selection is None or selection[0] != expected_path or set(selection[1]) != expected_packs
            or selection[2] != {"flash-run": "fixture-flash"}):
        raise RuntimeError("The menu did not preserve an incomplete selection while letting the user fix it")

    def save_with_one_provider(config):
        for pack_id in expected_packs:
            config.syms[symbols[pack_id]].set_value(2)
        config.syms[fixture_provider].set_value(2)
        config.syms[symbols[companion_id]].set_value(0)
        config.write_config(os.environ["KCONFIG_CONFIG"])

    with patch.dict(sys.modules, {"menuconfig": SimpleNamespace(menuconfig=save_with_one_provider)}):
        selection = select_interactively(registry, scaffold, default_path=default_path)
    if selection is None or selection[2]:
        raise RuntimeError("The menu persisted an explicit default after its choice was hidden")
    if selection[0] != default_path:
        raise RuntimeError("The menu did not preserve the suggested destination when accepting it unchanged")
    project = workspace / "fixture-app"
    generate(fixture, project, "fixture-app", "fixture-board", "fixture-template", "--pack", flash_id,
             "--default", "flash-run=fixture-flash")
    if (project / "board/init.c").read_text(encoding="utf-8") != "/* shared init */\n":
        raise RuntimeError("The board file dependency was not copied")
    config = (project / "defconfig").read_text(encoding="utf-8").splitlines()
    if config != ["CONFIG_FIXTURE_NUMBER=6100", "CONFIG_FIXTURE_REQUIRED=y"]:
        raise RuntimeError("The generator did not render the pack's board binding and required configuration")
    selected = json.loads((project / "fly.project.json").read_text(encoding="utf-8"))
    if selected["defaults"] != {"flash-run": "fixture-flash"} or flash_id not in selected["packs"]:
        raise RuntimeError("The arbitrary tool pack and default were not recorded")
    catalogue = json.loads(run(entrypoint(project, "build", "capabilities", "--json"), project))
    if ("test/fixture-transport" not in catalogue["capabilities"]
            or ("flash-run", "fixture-flash") not in {(item["name"], item["provider"]) for item in catalogue["actions"]}):
        raise RuntimeError("The project capability report did not discover the arbitrary pack")
    tasks = json.loads((project / ".vscode/tasks.json").read_text(encoding="utf-8"))["tasks"]
    if not any(task["args"] == ["flash-run", "--via", "fixture-flash"] for task in tasks):
        raise RuntimeError("VS Code did not discover the installed anonymous provider")
    readme = (project / "README.md").read_text(encoding="utf-8")
    if ("fixture says hello" in readme) != bool(build_type):
        raise RuntimeError("The generated README did not match the fixture's actual logging support")
    if "(docs/tools.md)" not in readme:
        raise RuntimeError("The generated README did not link to tool operations")
    guide = (project / "docs/tools.md").read_text(encoding="utf-8")
    if "`flash-run --via fixture-flash`" not in guide or "Fixture flash-run" not in guide:
        raise RuntimeError("The generated tool guide did not describe the run-only fixture action")
    run(entrypoint(project, "build", "loadconfig", "defconfig"), project)
    config_path = project / "build/config/.config"
    config = config_path.read_text(encoding="utf-8")
    if not all(line in config for line in (
            'CONFIG_ARCH="fixture-arch"', "CONFIG_ARCH_FIXTURE=y", "CONFIG_ARCH_FIXTURE_CAPABILITY=y",
            "CONFIG_FIXTURE_REQUIRED=y")):
        raise RuntimeError(f"The discovered architecture was not activated:\n{config}")
    check_conflicting_import(project, "support/fixture-board-shared", "CONFIG_FIXTURE_REQUIRED",
                             {"CONFIG_FIXTURE_REQUIRED": "n"})
    check_fixture_menu_saves(fixture, project)
    if build_type:
        run(entrypoint(project, "build", "build", build_type), project)
        app_cmake = project / "app/CMakeLists.txt"
        app_cmake.write_text(app_cmake.read_text(encoding="utf-8").replace("fly_app", "app"),
                             encoding="utf-8")
    moved_arch = fixture / "arch/relocated/fixture"
    moved_arch.parent.mkdir()
    arch_dir.rename(moved_arch)
    run(entrypoint(project, "build", "loadconfig", str(config_path)), project)
    config_cmake = (project / "build/config/.config.cmake").read_text(encoding="utf-8")
    if config_path.read_text(encoding="utf-8") != config or 'FLY_ARCH_RELATIVE_DIR "relocated/fixture"' not in config_cmake:
        raise RuntimeError("Moving an architecture directory changed its saved configuration or failed to update CMake")
    if build_type:
        run(entrypoint(project, "build", "build", build_type), project)
        check_build_outputs(fixture, project, host=True, target="app")
        print("New architecture and board discovered, configured and built: PASS", flush=True)

    rejected = workspace / "invalid-board-app"
    command = entrypoint(fixture, "fly", "new", rejected.name, "--board", "fixture-board",
                         "--template", "fixture-template", "--output", str(rejected))
    def reject(path, updates, diagnostic):
        path.write_text(json.dumps(updates), encoding="utf-8")
        result = subprocess.run(command, cwd=fixture, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, timeout=30)
        if result.returncode == 0 or rejected.exists() or diagnostic not in result.stdout:
            raise RuntimeError(f"Invalid pack did not report {diagnostic!r} cleanly:\n{result.stdout}")
    reject(board_path, {**board, "board": {**board["board"], "arch": "unknown-architecture"}}, "unknown-architecture")
    reject(board_path, {**board, "board": {**board["board"], "arch_profile": "missing-profile"}}, "missing-profile")
    board_path.write_text(json.dumps(board), encoding="utf-8")
    wrong_config = project / "wrong.config"
    wrong_config.write_text("CONFIG_ARCH_MCXN947=y\n", encoding="utf-8")
    result = subprocess.run(entrypoint(project, "build", "loadconfig", "wrong.config"), cwd=project,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=30)
    if result.returncode == 0 or "CONFIG_ARCH_MCXN947" not in result.stdout:
        raise RuntimeError(f"Incompatible architecture configuration was accepted:\n{result.stdout}")
    reject(board_path, {**board, "dependencies": ["support/absent"]}, "Unknown pack")
    board_path.write_text(json.dumps(board), encoding="utf-8")
    reject(support_path, {**support, "config_requires": ["FIXTURE_REQUIRED"]},
           "config_requires contains an invalid value")
    reject(support_path, {**support, "config_defaults": ["# CONFIG_FIXTURE_REQUIRED is not set"]},
           "conflicts with the default")
    reject(support_path, {**support, "dependencies": ["board/fixture-board"]}, "Dependency cycle")
    reject(support_path, {**support, "files": [{"source": "../outside", "destination": "board/init.c"}]},
           "Invalid file source")
    reject(support_path, {**support, "files": [{"source": "init.c", "destination": "CMakeLists.txt"}]},
           "Destination would overwrite")
    support_path.write_text(json.dumps(support), encoding="utf-8")
    duplicate_path = fixture / "templates" / "duplicate" / "pack.json"
    duplicate_path.parent.mkdir()
    reject(duplicate_path, support, "Duplicate pack ID")
    reject(duplicate_path, {**support, "id": "support/con"}, "Pack ID must use a portable path")
    print("Arbitrary pack registration, shared files, board binding and configuration requirements: PASS", flush=True)


def check_gd32f10x_variants(project):
    cmake_dir = project / "build/cmake"
    commands = json.loads((cmake_dir / "compile_commands.json").read_text(encoding="utf-8"))
    startup_commands = {Path(entry["file"]).name: entry["command"] for entry in commands}
    variants = ("md", "hd", "xd", "cl")
    for variant in variants:
        startup = f"startup_gd32f10x_{variant}.S"
        if f"-DGD32F10X_{variant.upper()}" not in startup_commands.get(startup, ""):
            raise RuntimeError(f"{startup} does not build with its matching GD32F10x device macro")
    run(["cmake", "--build", str(cmake_dir), "--parallel", "2", "--target",
         *(f"arch-gd32f10x-{variant}" for variant in variants)], project)
    print("GD32F10x MD, HD, XD and CL device targets: PASS", flush=True)


def check_h750_build(project, build_type, cache):
    config_path = project / "build/config/.config"
    config = config_path.read_text(encoding="utf-8")
    required = {'CONFIG_ARCH_CORE="cortex-m7"', 'CONFIG_ARCH_PROFILE="cm7"',
                'CONFIG_ARCH_FPU="fpv5-d16"', 'CONFIG_ARCH_FLOAT_ABI="hard"'}
    if not required.issubset(config.splitlines()):
        raise RuntimeError("H750 did not select the Cortex-M7 hard-float profile")
    cmake_dir = project / "build/cmake"
    commands = json.loads((cmake_dir / "compile_commands.json").read_text(encoding="utf-8"))
    flags = ("-mcpu=cortex-m7", "-mfpu=fpv5-d16", "-mfloat-abi=hard")
    if not commands or any(not all(flag in command["command"] for flag in flags)
                           or "-mcpu=cortex-m4" in command["command"] for command in commands):
        raise RuntimeError("H750 compile commands differ from the selected CPU profile")
    readelf = next((line.split("=", 1)[1] for line in cache.splitlines()
                    if line.startswith("CMAKE_READELF:")), "")
    if not Path(readelf).is_file():
        raise RuntimeError("CMake did not resolve readelf for the selected H750 toolchain")
    attributes = run([readelf, "-A", str(cmake_dir / "fly_app")], project)
    if "Tag_FP_arch: FPv5/FP-D16" not in attributes or "Tag_ABI_VFP_args: VFP registers" not in attributes:
        raise RuntimeError(f"H750 ELF does not declare FPv5-D16 with the hard-float calling convention:\n{attributes}")
    run(entrypoint(project, "build", "make-img"), project)
    package, manifest = current_package(project, build_type)
    app, = manifest["partitions"]
    with ZipFile(published_zip(package, manifest)) as archive:
        check_partition(package, archive, app, (cmake_dir / "fly_app.bin").read_bytes())
    print("STM32H750 M7 compiler flags, ELF attributes and package: PASS", flush=True)


def use_archive_free_startup(project):
    with (project / "Kconfig").open("a", encoding="utf-8") as config:
        config.write("\nconfig ARCH_VENDOR_ARCHIVE_STARTUP_ONLY\n    bool\n    default y\n")


def check_gd32e535_drivers(project, build_type):
    board_source = project / "board/board.c"
    source = board_source.read_text(encoding="utf-8")
    device_header = '#include "gd32e53x_device.h"'
    enable_irq = "    __enable_irq();"
    if device_header not in source or enable_irq not in source:
        raise RuntimeError("Update the GD32E535 GPIO integration test for the generated board source")
    source = source.replace(
        device_header, device_header + '\n#include <gd32e53x_gpio.h>\n#include <gd32e53x_rcu.h>',
    ).replace(
        enable_irq,
        "    rcu_periph_clock_enable(RCU_GPIOA);\n"
        "    gpio_mode_set(GPIOA, GPIO_MODE_INPUT, GPIO_PUPD_NONE, GPIO_PIN_0);\n"
        + enable_irq,
    )
    board_source.write_text(source, encoding="utf-8")
    with (project / "app/CMakeLists.txt").open("a", encoding="utf-8") as cmake:
        cmake.write('''
get_property(firmware TARGET arch-gd32e53x PROPERTY FLY_VENDOR_SOURCE_DIR)
set(drivers "${firmware}/Firmware/GD32E53x_standard_peripheral")
target_sources(fly_app PRIVATE
    "${drivers}/Source/gd32e53x_gpio.c"
    "${drivers}/Source/gd32e53x_rcu.c"
)
''')
    run(entrypoint(project, "build", "build", build_type, "-j", "2"), project)
    print("GD32E535 official GPIO and RCU compile and link: PASS", flush=True)


def check_host_project(sdk, project, template, build_type):
    failures = []

    def check(stage, action, *arguments):
        label = f"{project.name}: {stage}"
        try:
            action(*arguments)
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            print(f"{label} FAIL\n{error}", flush=True)
            failures.append(label)
            return False
        print(f"{label} PASS", flush=True)
        return True

    def check_help(directory, launcher):
        help_text = run(entrypoint(directory, launcher, "doctor", "--help"), directory, timeout=30)
        if "prerequisites offline" not in help_text:
            raise RuntimeError(f"Unexpected {launcher} doctor help:\n{help_text}")

    def diagnose():
        diagnosis = run(entrypoint(project, "build", "doctor"), project, timeout=30)
        if "[OK] Target toolchain:" not in diagnosis or "Build prerequisites met" not in diagnosis:
            raise RuntimeError(f"{project.name} did not verify its native toolchain:\n{diagnosis}")
        # Keep the CMake path, version, and launch time even when diagnosis succeeds.
        print(diagnosis.rstrip(), flush=True)

    def build():
        run(entrypoint(project, "build", "build", build_type, "-j", "2"), project)
        check_build_outputs(sdk, project, host=True)

    def startup(expected_log):
        executable = project / "build/cmake" / ("fly_app.exe" if os.name == "nt" else "fly_app")
        output = run([str(executable)], project, timeout=15)
        lines = output.splitlines()
        if any(message not in lines for message in expected_log):
            raise RuntimeError(f"{project.name} did not emit its expected startup log {expected_log!r}:\n{output}")

    def edit_entry():
        main = project / "app/main.c"
        marker = "edited app/main.c"
        # macOS 自带的 Make 只比较整秒时间戳，同一秒内修改源码可能跳过重编。
        if sys.platform == "darwin":
            time.sleep(1)
        main.write_text(main.read_text(encoding="utf-8").replace("boot ok", marker), encoding="utf-8")
        build()
        startup([marker])

    for directory, launcher in ((sdk, "fly"), (project, "build")):
        check(f"{launcher} doctor help", check_help, directory, launcher)
    check("native doctor", diagnose)
    if check(f"{build_type} compile and link", build):
        check("native executable startup", startup, template_manifest(sdk, template)["app"]["expected_log"])
        if template == "baremetal":
            check("incremental app/main.c edit", edit_entry)
    else:
        print(f"{project.name}: native executable startup SKIP (build failed)", flush=True)
    return failures


def build_matrix_app(project, board, template, build_type):
    def build(config):
        run(entrypoint(project, "build", "build", config, "-j", "2"), project)

    # 仅此组合允许出现真实的 FLASH 超限。记录原结果，再显式验证尺寸优化构建。
    try:
        build(build_type)
        return build_type
    except RuntimeError as error:
        if (board, template) != ("stm32f103x6", "freertos-nanosig") or build_type not in ("Debug", "Release"):
            raise
        output = str(error)
        # APP 在子目录链接，Make 传给 ld 的输出路径为 ../fly_app，Ninja 使用 fly_app。
        diagnostics = re.findall(r"\bld(?:\.bfd)?: (?:\.\./(?=fly_app[ :]))?(.*)", output)
        # GNU ld 还可能报告溢出导致的 .heap_stack 地址调整和 newlib 警告。
        expected = (r"fly_app section `[^']+' will not fit in region `FLASH'|"
                    r"fly_app: section \.heap_stack lma 0x[\da-f]+ adjusted to 0x[\da-f]+|"
                    r"fly_app: section `\.heap_stack' can't be allocated in segment \d+|"
                    r".*libc_nano\.a\([^)]+\): (?:in function `[^']+':|note: .*)|warning: .*")
        remaining = [line for line in diagnostics if not re.fullmatch(expected, line)]
        if len(remaining) != 1 or re.search(r"undefined reference|(?<!collect2:) error:", output):
            raise
        overflow = re.fullmatch(r"region `FLASH' overflowed by ([1-9][0-9]*) bytes?", remaining[0])
        if not overflow:
            raise
        print(f"{project.name}: {build_type} FLASH overflow by {overflow[1]} bytes; testing MinSizeRel separately",
              flush=True)
    build("MinSizeRel")
    return "MinSizeRel"


def check_board_build(sdk, workspace, board, template, build_type, *, startup_only_licensed=False):
    name = f"{board['id']}-{template}"
    project = workspace / name
    generate(sdk, project, project_name_from_path(project), board["id"], template)
    if board["target_kind"] == "host":
        print(f"{name}: project generation PASS", flush=True)
        return check_host_project(sdk, project, template, build_type)
    if startup_only_licensed:
        use_archive_free_startup(project)
    build_type = build_matrix_app(project, board["id"], template, build_type)
    cache = check_build_outputs(sdk, project)
    if board["id"] == "gd32f103rc" and template == "baremetal":
        check_gd32f10x_variants(project)
    if board["id"] == "gd32e535vet6" and template == "baremetal" and not startup_only_licensed:
        check_gd32e535_drivers(project, build_type)
    if board["id"] == "stm32h750vb":
        check_h750_build(project, build_type, cache)
    print(f"{name}: {build_type} compile and link PASS", flush=True)
    return []


def check_nanosig_rollback(sdk, project, build_type, options, original_artifact_id):
    app_source = project / "app"
    fixture = sdk / "tools/tests/fixtures/nanosig_rollback.c"
    shutil.copyfile(fixture, app_source / fixture.name)
    cmake = app_source / "CMakeLists.txt"
    original = cmake.read_text(encoding="utf-8")
    cmake.write_text(original + f'\ntarget_sources(fly_app PRIVATE {fixture.name})\n',
                     encoding="utf-8")

    run(entrypoint(project, "build", "build", build_type, "-j", "2"), project)
    run(entrypoint(project, "build", "make-img"), project)
    _, manifest = current_package(project, build_type)
    if manifest["artifact_id"] == original_artifact_id:
        raise RuntimeError(f"{project.name} reused its firmware package after adding a failing module")

    output = run(entrypoint(project, "build", "flash-run", "--via", "renode",
                            "--duration-ms", "2200", *options), project)
    failure = "nanosig application failed"
    events = [line for line in output.splitlines() if line.startswith("lifecycle:") or line.endswith(" failed")]
    expected = [
        "lifecycle: driver init",
        "lifecycle: middle init",
        "lifecycle: business init failed",
        "lifecycle: middle deinit",
        "lifecycle: driver deinit",
        failure,
    ]
    if events != expected or "heartbeat" in output:
        raise RuntimeError(f"{project.name} did not roll back initialized modules in order:\n{output}")
    print(f"{project.name}: Renode module initialization failure and rollback PASS", flush=True)

    # 保留磁盘上的源码，只撤销清单注册，验证增量构建移除模块和它的注册记录。
    cmake.write_text(original, encoding="utf-8")
    run(entrypoint(project, "build", "build", build_type, "-j", "2"), project)
    build = project / "build/cmake"
    commands = json.loads((build / "compile_commands.json").read_text(encoding="utf-8"))
    if (any(Path(item["file"]).name == fixture.name for item in commands)
            or b"lifecycle:" in (build / "fly_app.bin").read_bytes()):
        raise RuntimeError(f"{project.name} retained {fixture.name} after removing its registration")
    print(f"{project.name}: incremental module removal PASS", flush=True)


def check_renode_project(sdk, workspace, board, template, build_type, renode, *, startup_only_licensed=False):
    name = (f"{board}-extended-name-boundary" if board == FRDM_BOARD and template == "baremetal"
            else project_name_from_path(Path(board)))
    project = workspace / f"{board}-{template}"
    generate(sdk, project, name, board, template, "--pack", "tool/renode")
    if startup_only_licensed:
        use_archive_free_startup(project)
    if board == "stm32f103x6" and template == "baremetal":
        # 读到首个 SysTick 后才允许输出 boot ok，防止只验证到声明或弱中断入口。
        main = project / "app/main.c"
        source = main.read_text(encoding="utf-8")
        init = "    board_init();"
        if source.count(init) != 1:
            raise RuntimeError("Missing unique board_init() in baremetal main")
        probe = init + """
    if (!board_time_init()) return 1;
    while (board_time_now_us() < 1000u) { }
"""
        main.write_text('#include <board/time.h>\n' + source.replace(init, probe), encoding="utf-8")
    build_type = build_matrix_app(project, board, template, build_type)
    run(entrypoint(project, "build", "make-img"), project)
    package, manifest = current_package(project, build_type)
    app, = manifest["partitions"]
    with ZipFile(published_zip(package, manifest)) as archive:
        check_partition(package, archive, app, (project / "build/cmake/fly_app.bin").read_bytes())

    expected_log = template_manifest(sdk, template)["app"]["expected_log"]
    needs_heartbeat = "heartbeat" in expected_log
    duration = 4200 if needs_heartbeat else 3200
    options = ["--tool", f"renode={renode.resolve()}"] if renode else []
    output = run(entrypoint(project, "build", "flash-run", "--via", "renode",
                            "--duration-ms", str(duration), *options), project)
    logs = project / "image/logs/renode/default" / build_type / manifest["artifact_id"]
    record_path, = logs.glob("*/record.json")
    record = json.loads(record_path.read_text(encoding="utf-8"))
    rtt = record_path.with_name(record["rtt_log"]).read_text(encoding="utf-8")
    expected_app = {"name": app["name"], "address": app["address"], "sha256": app["bin"]["sha256"]}
    if (record["status"] != "ok" or record["virtual_ms"] != duration
            or record["partitions"] != [expected_app]
            or not all(marker in rtt and marker in output for marker in expected_log)):
        raise RuntimeError(f"{project.name} did not report a verified boot in Renode:\n{output}")
    if needs_heartbeat:
        times = [float(timestamp) for timestamp in
                 re.findall(r"^\[\s*(\d+\.\d+)\]\s+\[\s*SYS\]\s+heartbeat$", rtt, re.MULTILINE)]
        if not 3 <= len(times) <= 4 or any(abs(next_time - time - 1.0) > 0.02
                                          for time, next_time in zip(times, times[1:])):
            raise RuntimeError(f"{project.name} did not emit consecutive one-second heartbeats in {duration} ms:\n{rtt}")
    print(f"{project.name}: Renode boot and {app['bin']['sha256']} PASS", flush=True)
    if board == FRDM_BOARD and template in FRDM_NANOSIG_SMOKES:
        check_nanosig_rollback(sdk, project, build_type, options, manifest["artifact_id"])


def check_renode_matrix(sdk, workspace, build_type, renode, *, startup_only_licensed=False):
    registry = discover_packs(sdk / "templates")
    models = registry["tool/renode"].data["models"]
    cases = [(model["board"].split("/", 1)[1], app.split("/", 1)[1])
             for model in models for app in model["apps"]]
    if not cases:
        raise RuntimeError("No Renode board and APP combinations declared")
    errors = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(check_renode_project, sdk, workspace, board, app, build_type, renode,
                               startup_only_licensed=startup_only_licensed): (board, app)
                   for board, app in cases}
        for future, case in futures.items():
            try:
                future.result()
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
                errors.append(f"{' / '.join(case)}: {error}")
    if errors:
        raise RuntimeError("Renode checks failed:\n" + "\n".join(errors))


def check_frdm_templates(sdk, workspace, build_type):
    check_image_links(sdk, workspace)
    check_sdk_setup(sdk, workspace)
    check_native_sdk_pin(sdk, workspace)
    with ThreadPoolExecutor(max_workers=len(FRDM_SMOKES)) as pool:
        futures = [pool.submit(check_frdm_project, sdk, workspace, template, build_type) for template in FRDM_SMOKES]
        for future in futures:
            future.result()
    return {(FRDM_BOARD, template) for template in FRDM_SMOKES}


def in_build_matrix(architecture, matrix):
    if matrix == "arm":
        return architecture.isa == "arm"
    return architecture.host_system == platform.system()


def check_matrix(sdk, workspace, matrix, build_type, *, startup_only_licensed=False):
    registry = discover_packs(sdk / "templates")
    declared_capabilities = {capability for pack in registry.values() for capability in pack.data.get("provides", [])}
    for pack in registry.values():
        unknown = set(pack.data.get("requires", [])) - declared_capabilities
        if unknown:
            raise ValueError(f"{pack.id}: Unknown required capabilities: {', '.join(sorted(unknown))}")
    architectures = discover_architectures(sdk / "arch")
    apps = [pack for pack in registry.values() if pack.kind == "app"]
    boards = []
    for pack in (pack for pack in registry.values() if pack.kind == "board"):
        profiles = []
        skipped = {}
        for app in apps:
            template = app.id.split("/", 1)[1]
            try:
                from_registry(registry, [pack.id, app.id], {})
            except IncompatiblePacks as error:
                skipped[template] = str(error)
            except ValueError as error:
                raise ValueError(f"{pack.id} + {app.id}: {error}") from error
            else:
                profiles.append(template)
        board = pack.data["board"]
        architecture = resolve_board(architectures, pack.id, board)
        boards.append(dict(board, id=pack.id.split("/", 1)[1], templates=profiles, architecture=architecture,
                           skipped=skipped))
    if not boards:
        raise RuntimeError("No board manifests found")

    selected = boards if matrix == "config" else [
        board for board in boards if in_build_matrix(board["architecture"], matrix)
    ]
    if not selected:
        raise RuntimeError(f"No boards registered for the {matrix} matrix on {sys.platform}")
    for board in selected:
        for template, reason in board["skipped"].items():
            print(f"{board['id']}-{template}: SKIP ({reason})", flush=True)
        if not board["templates"]:
            raise RuntimeError(f"{board['id']}: no compatible APP templates for the {matrix} matrix")
    smoke_coverage = check_frdm_templates(sdk, workspace, build_type) if matrix == "arm" else set()
    failures = []
    for board in selected:
        for template in board["templates"]:
            if matrix == "config":
                check_generated_config(sdk, workspace, board, template)
            elif (board["id"], template) not in smoke_coverage:
                failures.extend(check_board_build(sdk, workspace, board, template, build_type,
                                                  startup_only_licensed=startup_only_licensed))
        print(f"{board['id']}: {len(board['templates'])} checked, {len(board['skipped'])} skipped", flush=True)
    if matrix in ("config", "host"):
        check_registered_template(sdk, workspace, build_type=build_type if matrix == "host" else None)
    if failures:
        raise RuntimeError("Standalone host checks failed:\n" + "\n".join(failures))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    partial = parser.add_mutually_exclusive_group()
    partial.add_argument("--image-links-only", action="store_true",
                         help="Check native package directory aliases without a toolchain.")
    partial.add_argument("--sdk-setup-only", action="store_true",
                         help="Check the generator and application launchers without a toolchain.")
    partial.add_argument("--matrix", choices=("config", "arm", "host", "renode"),
                         help="Check configs, build Cortex-M or native host applications, or boot in Renode.")
    parser.add_argument("--build-type", choices=("Debug", "Release", "MinSizeRel"), default="Debug")
    parser.add_argument("--renode", type=Path, help="Path to the Renode executable for the Renode matrix.")
    parser.add_argument("--startup-only-licensed", action="store_true",
                        help="Check startup and templates without licensed vendor archives in temporary projects.")
    args = parser.parse_args()
    if args.startup_only_licensed:
        if args.matrix not in ("arm", "renode"):
            parser.error("--startup-only-licensed requires --matrix arm or --matrix renode")
        print("Testing startup and templates without licensed vendor archives.", flush=True)
    sdk = Path(__file__).resolve().parents[2]
    sdk_outputs = [sdk / name for name in (".config", "auto-generate", "build", "image", ".vscode")]
    original = {path: path.stat().st_mtime_ns if path.exists() else None for path in sdk_outputs}
    with tempfile.TemporaryDirectory(prefix="fly standalone ") as directory:
        workspace = Path(directory)
        if args.image_links_only:
            check_image_links(sdk, workspace)
        elif args.sdk_setup_only:
            check_sdk_setup(sdk, workspace)
        elif args.matrix == "renode":
            check_renode_matrix(sdk, workspace, args.build_type, args.renode,
                                startup_only_licensed=args.startup_only_licensed)
        elif args.matrix:
            check_matrix(sdk, workspace, args.matrix, args.build_type,
                         startup_only_licensed=args.startup_only_licensed)
        else:
            check_frdm_templates(sdk, workspace, args.build_type)
    modified = [path.name for path, before in original.items()
                if (path.stat().st_mtime_ns if path.exists() else None) != before]
    if modified:
        raise RuntimeError(f"Standalone build modified SDK outputs: {', '.join(modified)}")


if __name__ == "__main__":
    main()
