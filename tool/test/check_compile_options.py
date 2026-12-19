"""Check effective C options in generated ARM projects without requiring a successful link."""

import json
from pathlib import Path
import shlex
from tempfile import TemporaryDirectory

from check_standalone_projects import FRDM_BOARD, generate, get_cmake_cache_value, run


SDK = Path(__file__).resolve().parents[2]
APP_WARNINGS = {"-Wall", "-Wextra", "-Wconversion", "-Wsign-conversion", "-Wno-psabi"}
APPLICATION = {"main.c", "heartbeat.c"}
SOURCES = APPLICATION | {"board.c", "nanosig.c", "tasks.c", "freertos_assert.c"}
DEFAULTS = {"Debug": "-O0 -g", "Release": "-O3 -g -DNDEBUG", "MinSizeRel": "-Os -g -DNDEBUG"}


def build_flags(args):
    return [flag for flag in args if flag.startswith("-O") or flag in ("-g", "-DNDEBUG")]


def check(project, config, override=None):
    build = project / "build/cmake"
    key = f"CMAKE_C_FLAGS_{config.upper()}"
    command = ["cmake", "-S", ".", "-B", build, f"-DCMAKE_BUILD_TYPE={config}", "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON"]
    if override:
        command.append(f"-D{key}={override}")
    run(command, project)
    flags = shlex.split(get_cmake_cache_value(build, "CMAKE_C_FLAGS"))
    flags += shlex.split(override or DEFAULTS[config])
    expected = build_flags(flags)
    checked = set()
    for entry in json.loads((build / "compile_commands.json").read_text(encoding="utf-8")):
        source = Path(entry["file"]).name
        if source not in SOURCES:
            continue
        args = shlex.split(entry["command"])
        options = build_flags(args)
        lto = any(flag.startswith("-flto") for flag in args) and "-fno-lto" not in args
        if lto != (config == "MinSizeRel"):
            raise RuntimeError(f"{project.name} {config} {source}: unexpected LTO state {lto}")
        warnings = APP_WARNINGS.intersection(args)
        if options != expected or warnings != (APP_WARNINGS if source in APPLICATION else set()):
            raise RuntimeError(f"{project.name} {config} {source}: expected build flags {expected} and "
                               f"application warnings only on application sources, got {options} and {sorted(warnings)}")
        checked.add(source)
    if checked != SOURCES:
        raise RuntimeError(f"{project.name} {config}: missing compile commands for {SOURCES - checked}")
    print(f"{project.name} {config} {override or 'defaults'}: compile options PASS", flush=True)


if __name__ == "__main__":
    with TemporaryDirectory(prefix="fly-options-") as root:
        for board in ("stm32f103x6", FRDM_BOARD):
            app = Path(root).resolve() / board
            generate(SDK, app, board, board, "freertos-nanosig")
            for build_type in ("Debug", "Release", "MinSizeRel"):
                check(app, build_type)
            check(app, "Debug", "-O1")
            check(app, "Release", "-O1 -g -DNDEBUG")
