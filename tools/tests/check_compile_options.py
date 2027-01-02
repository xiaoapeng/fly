"""Check effective C options in generated ARM projects without requiring a successful link."""

import json
from pathlib import Path
import shlex
from tempfile import TemporaryDirectory

from check_standalone_projects import FRDM_BOARD, generate, get_cmake_cache_value, run


SDK = Path(__file__).resolve().parents[2]
PROJECT_WARNINGS = {"-Wall", "-Wextra", "-Wconversion", "-Wsign-conversion", "-Wno-psabi"}
PROJECT = {"main.c", "heartbeat.c", "board.c", "freertos_assert.c"}
SOURCES = PROJECT | {"nanosig.c", "tasks.c"}
DEFAULTS = {"Debug": "-O0 -g", "Release": "-O3 -g -DNDEBUG", "MinSizeRel": "-Os -g -DNDEBUG"}


def build_flags(args):
    return [flag for flag in args if flag.startswith("-O") or flag in ("-g", "-DNDEBUG")]


def check_mcuboot_warnings(project):
    owned = {"boot.c", "product.c", "trusted_key.c", "flash.c", "boot_log.c", "app_port.c", "boot_control.c", "mcx_flash.c"}
    upstream = {"loader.c", "ecc.c", "asn1parse.c", "fsl_k4_controller.c"}
    files = owned | upstream
    checked = set()
    commands = project / "build/cmake/compile_commands.json"
    for entry in json.loads(commands.read_text(encoding="utf-8")):
        source = Path(entry["file"]).name
        if source not in files:
            continue
        actual = PROJECT_WARNINGS.intersection(shlex.split(entry["command"]))
        if actual != (PROJECT_WARNINGS if source in owned else set()):
            raise RuntimeError(f"{source}: unexpected MCUboot compile warnings {sorted(actual)}")
        checked.add(source)
    if files != checked:
        raise RuntimeError(f"Missing MCUboot compile commands for {files - checked}")


def check(project, config, override=None, *, extra=(), warnings=PROJECT_WARNINGS, ipo=None):
    build = project / "build/cmake"
    key = f"CMAKE_C_FLAGS_{config.upper()}"
    command = ["cmake", "-S", ".", "-B", build, f"-DCMAKE_BUILD_TYPE={config}", "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON"]
    if override:
        command.append(f"-D{key}={override}")
    run([*command, *extra], project)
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
        if lto != ((config == "MinSizeRel") if ipo is None else ipo):
            raise RuntimeError(f"{project.name} {config} {source}: unexpected LTO state {lto}")
        actual = (PROJECT_WARNINGS | {"-Wshadow"}).intersection(args)
        if options != expected or actual != (warnings if source in PROJECT else set()):
            raise RuntimeError(f"{project.name} {config} {source}: expected build flags {expected} and "
                               f"project warnings only on project sources, got {options} and {sorted(actual)}")
        checked.add(source)
    if checked != SOURCES:
        raise RuntimeError(f"{project.name} {config}: missing compile commands for {SOURCES - checked}")
    print(f"{project.name} {config} {override or 'defaults'}: compile options PASS", flush=True)


if __name__ == "__main__":
    with TemporaryDirectory(prefix="fly-options-") as root:
        plain = Path(root).resolve() / "timebase"
        generate(SDK, plain, "timebase", "stm32f103x6", "baremetal")
        run(["cmake", "-S", ".", "-B", "build/cmake", "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON"], plain)
        entries = json.loads((plain / "build/cmake/compile_commands.json").read_text(encoding="utf-8"))
        timebase = next(item for item in entries if Path(item["file"]) == plain / "board/time.c")
        if not PROJECT_WARNINGS.issubset(shlex.split(timebase["command"])):
            raise RuntimeError("board/time.c is missing project warnings")
        for board in ("stm32f103x6", FRDM_BOARD):
            app = Path(root).resolve() / board
            generate(SDK, app, board, board, "freertos-nanosig")
            for build_type in ("Debug", "Release", "MinSizeRel"):
                check(app, build_type)
            check(app, "Debug", "-O1")
            check(app, "Release", "-O1 -g -DNDEBUG")
            ipo = "CMAKE_INTERPROCEDURAL_OPTIMIZATION_DEBUG"
            check(app, "Debug", "-O1", extra=[f"-D{ipo}=ON"], ipo=True)
            cmake = app / "CMakeLists.txt"
            text = cmake.read_text(encoding="utf-8")
            start = text.index("set(PROJECT_WARNING_OPTIONS")
            end = text.index(")", start)
            for options in ("-Wshadow", ""):
                cmake.write_text(text[:start] + "set(PROJECT_WARNING_OPTIONS " + options + text[end:], encoding="utf-8")
                check(app, "Debug", extra=["-UCMAKE_C_FLAGS_DEBUG", f"-U{ipo}"], warnings=set(options.split()))
