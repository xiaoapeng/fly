#!/usr/bin/env python3
"""Run the published Ubuntu quick start and retain evidence for each stage."""

import argparse
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
from time import monotonic


APP = "quick-demo"
BOARD = "frdm-mcxn947-core0"
CHIP = "MCXN947"
TEMPLATE = "baremetal-nanosig"
DURATION = 6000
SIMULATOR_WALL_LIMIT = 48
# The provider enforces the simulator deadline. Allow time for CLI startup and cleanup.
RENODE_COMMAND_WATCHDOG = SIMULATOR_WALL_LIMIT + 15
BASH_CREATE = ("./fly.sh new quick-demo --board frdm-mcxn947-core0 "
               "--template baremetal-nanosig --pack tool/renode && cd ../fly-project/quick-demo")
BASH_PACKAGE = "./build.sh make_img"
BASH_RUN = "./build.sh flash-run --via renode --duration-ms 6000"
SDK_DOWNLOAD = "git clone --depth 1 https://github.com/xiaoapeng/fly.git && cd fly"
HEARTBEAT = re.compile(r"^\[\s*(\d+\.\d+)\]\s+\[\s*SYS\]\s+heartbeat$", re.MULTILINE)
READBACK = re.compile(r"^FLY_BIN_READBACK ([a-f0-9]+) (\d+) ([a-f0-9]{64})(?:\s+\[.*)?$", re.MULTILINE)
TRANSPORT_ERROR = (r"could not resolve host|temporary failure in name resolution|network is unreachable|"
                   r"is unreachable|certificate verify failed|ssl certificate problem|certificate_verify_failed|"
                   r"failed to establish a new connection|name or service not known")
GIT_NETWORK_ERROR = re.compile(
    rf"^\s*(?:\[fly_fetch_git_project\] \S+: )?fatal: (?:unable to access [^\n]+?: )?"
    rf"(?P<reason>{TRANSPORT_ERROR}|failed to connect [^\n]+?: could not connect to server)[^\n]*$",
    re.IGNORECASE | re.MULTILINE,
)
PIP_INSTALL = re.compile(r"^Installing Python dependencies in .+$", re.MULTILINE)
PIP_NETWORK_ERROR = re.compile(
    rf"^(?:WARNING: Retrying \(Retry\(total=\d+,|Could not fetch URL )[^\n]*"
    rf"(?P<reason>{TRANSPORT_ERROR}|problem confirming the ssl certificate)",
    re.IGNORECASE | re.MULTILINE,
)
PIP_TERMINAL_FAILURE = re.compile(r"^ERROR: (?:Could not install packages|No matching distribution found)\b",
                                  re.MULTILINE)
PIP_FALLBACK = "Could not prepare the SDK Python environment. Using "
COMPILER_ERROR = re.compile(r"^(?:[^\n]+:\d+(?::\d+)?: (?:fatal )?error|collect2: error):", re.MULTILINE)


class SmokeFailure(RuntimeError):
    pass


class EnvironmentUnavailable(SmokeFailure):
    pass


def require(condition, message):
    if not condition:
        raise SmokeFailure(message)


def json_file(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def fences(markdown, *, top_level_only=False):
    lines = iter(markdown.splitlines())
    for line in lines:
        # The marked quick-start steps use prose and top-level fences only.
        if top_level_only and line.strip():
            require(not re.match(r"(?: {0,3}(?:>|\t)| {4})", line),
                    "README quick start has quoted or indented blocks outside its command fences")
        opening = re.fullmatch(r"( {0,3})(`{3,}|~{3,})(.*)", line)
        if not opening:
            continue
        indent, marker, info = opening.groups()
        if marker.startswith("`") and "`" in info:
            continue
        closing = re.compile(rf" {{0,3}}{marker[0]}{{{len(marker)},}}[ \t]*")
        content = []
        for line in lines:
            if closing.fullmatch(line):
                break
            spaces = len(line) - len(line.lstrip(" "))
            content.append(line[min(spaces, len(indent)):])
        yield marker, info.strip(), "\n".join(content)


def published_steps(readme):
    def section(stage):
        marker = rf"<!-- quick-start:{stage} -->(.*?)<!-- /quick-start:{stage} -->"
        sections = re.findall(marker, readme, re.DOTALL)
        require(len(sections) == 1, f"README must have one {stage} block")
        return sections[0]

    blocks = {}
    for stage, expected in (("create", ["sh", "sh", "bat", "bat"]), ("run", ["sh", "bat"]),
                            ("edit", ["diff"]), ("rerun", ["sh", "bat"])):
        blocks[stage] = list(fences(section(stage), top_level_only=True))
        require([tag for _, tag, _ in blocks[stage]] == expected,
                f"README {stage} has unexpected command blocks")

    def block(stage, language):
        return [body for _, tag, body in blocks[stage] if tag == language]

    sh_create = block("create", "sh")
    require(sh_create == [SDK_DOWNLOAD, BASH_CREATE], "README Bash creation differs from H2")
    bat_create = (BASH_CREATE.replace("./fly.sh", "fly.bat")
                  .replace("../fly-project/quick-demo", r"..\fly-project\quick-demo"))
    require(block("create", "bat") == [SDK_DOWNLOAD, bat_create], "README cmd creation differs from H2")
    rounds = []
    for stage in ("run", "rerun"):
        sh_run = block(stage, "sh")
        expected = f"{BASH_PACKAGE} && {BASH_RUN}"
        require(sh_run == [expected], f"README Bash {stage} must package and then run Renode for 6000 ms")
        require(block(stage, "bat") == [expected.replace("./build.sh", "build.bat")],
                f"README cmd {stage} must package and then run Renode for 6000 ms")
        rounds.append(sh_run[0].split(" && "))

    [edit] = block("edit", "diff")
    old, new = edit.splitlines()
    require(old == "-static const ns_time_us_t heartbeat_period_us = 1000000u;"
            and new == "+static const ns_time_us_t heartbeat_period_us = 500000u;",
            "README must change only the heartbeat period from 1000000u to 500000u")
    paths = re.findall(r"`([^`\n]+\.c)`", section("edit"))
    require(paths == ["app/biz/heartbeat.c"], "README must identify the application heartbeat source")
    return sh_create[1], rounds, paths[0], old[1:], new[1:]


def cli_result(output, key):
    for line in reversed(output.splitlines()):
        if line.startswith("{"):
            item = json.loads(line)
            if key in item:
                return item
    raise SmokeFailure(f"Missing CLI result field {key}")


def fresh_records(app):
    return set((app / "image/logs/renode").glob("*/*/*/*/record.json"))


def digest(data):
    return {"size": len(data), "sha256": sha256(data).hexdigest()}


def package_evidence(app, output, directory):
    result = cli_result(output, "manifest_path")
    require((result["target"], result["build_type"]) == ("default", "Release"),
            f"Expected default / Release: {result}")
    path = Path(result["manifest_path"]).resolve()
    artifact = result["artifact_id"]
    require(path == app / "image/default/Release" / artifact / "manifest.json",
            f"Unexpected published manifest: {path}")
    manifest = json_file(path)
    shutil.copy2(path, directory / "manifest.json")
    require(manifest["artifact_id"] == artifact and manifest["chip"] == CHIP,
            "Manifest does not match the make_img result or expected chip")
    [partition] = manifest["partitions"]
    require(manifest["schema_version"] == 2 and not {"board_id", "core_id"} & (manifest.keys() | partition.keys()),
            "New archive must not contain a board or core identity")
    raw_path = app / "build/cmake/fly_app.bin"
    final_path = (path.parent / partition["bin"]["path"]).resolve()
    require(final_path == path.parent / "APP.bin", f"Unexpected final binary: {final_path}")
    raw = raw_path.read_bytes()
    final = final_path.read_bytes()
    shutil.copy2(raw_path, directory / "raw.bin")
    shutil.copy2(final_path, directory / "APP.bin")
    observed = {"artifact_id": artifact, "partition": partition["name"], "address": partition["address"],
                "capacity": partition["capacity"], "raw": digest(raw), "final": digest(final)}
    write_json(directory / "package.json", observed)
    require(observed["raw"] == partition["raw"] and final.startswith(raw),
            f"Raw output differs from the packaged bytes or manifest: {observed['raw']}")
    require(observed["final"] == {"size": partition["bin"]["size"], "sha256": partition["bin"]["sha256"]},
            f"Final output differs from the manifest: {observed['final']}")
    require(len(final) <= observed["capacity"], "Final output exceeds partition capacity")
    return path, manifest, observed


def heartbeat_times(output, rtt, period, crc):
    marker = f"CRC32 {crc.upper().replace('0X', '0x')} (OK)"
    require(marker in output and marker in rtt, f"Missing {marker} in terminal or RTT")
    times = [Decimal(stamp) * 1000 for stamp in HEARTBEAT.findall(rtt)]
    terminal_times = [Decimal(stamp) * 1000 for stamp in HEARTBEAT.findall(output)]
    require(len(times) >= 3 and times == terminal_times,
            f"Expected at least 3 identical terminal/RTT heartbeats, got {terminal_times} and {times}")
    intervals = [times[0], *(end - start for start, end in zip(times, times[1:]))]
    require(all(abs(gap - period) <= 20 for gap in intervals) and DURATION - period - 20 <= times[-1] <= DURATION,
            f"Expected {period} ± 20 ms heartbeats through {DURATION} ms, got {times}")
    return [int(stamp) if stamp == int(stamp) else float(stamp) for stamp in times]


def collect_run(records, directory):
    require(len(records) == 1, f"Expected one new Renode run record, got {len(records)}")
    [source] = records
    for name in ("record.json", "rtt.log", "console.log", "run.resc", "run.complete"):
        path = source.with_name(name)
        if path.is_file():
            shutil.copy2(path, directory / name)
    return source


def check_run(output, source, directory, path, manifest, observed, period, cli_wall_seconds):
    result = cli_result(output, "record_path")
    record = json_file(directory / "record.json")
    [partition] = manifest["partitions"]
    expected_id = manifest["artifact_id"]
    verify_run_record(result, record, path, source)
    expected_part = {"name": partition["name"], "address": partition["address"], "sha256": partition["bin"]["sha256"]}
    require(record["partitions"] == [expected_part] and result["partitions"] == [expected_part],
            "Run partition identity differs from the manifest")
    console = (directory / "console.log").read_text(encoding="utf-8", errors="replace")
    observed_readback = [{"address": hex(int(address, 16)), "size": int(size), "sha256": checksum}
                         for address, size, checksum in READBACK.findall(console)]
    expected_readback = {"address": observed["address"], **observed["final"]}
    write_json(directory / "readback.json", {"expected": [expected_readback], "observed": observed_readback})
    require(observed_readback == [expected_readback],
            f"Renode readback differs from partition: expected {expected_readback}, got {observed_readback}")
    require((directory / "run.complete").read_text(encoding="utf-8") == str(DURATION),
            "Renode completion marker did not confirm the requested duration")
    simulator_wall_seconds = record.get("simulator_wall_seconds")
    require(type(simulator_wall_seconds) in (int, float) and 0 <= simulator_wall_seconds <= SIMULATOR_WALL_LIMIT,
            f"Expected a measured Renode duration of at most {SIMULATOR_WALL_LIMIT} wall-clock seconds, "
            f"got {simulator_wall_seconds!r}. See record.json and console.log")
    rtt = (directory / "rtt.log").read_text(encoding="utf-8")
    times = heartbeat_times(output, rtt, period, partition["trailer"]["crc32"])
    report = {"artifact_id": expected_id, "crc32": partition["trailer"]["crc32"], "virtual_ms": DURATION,
              "simulator_wall_seconds": simulator_wall_seconds, "flash_run_wall_seconds": cli_wall_seconds,
              "expected_heartbeat_ms": period, "heartbeat_ms": times}
    write_json(directory / "result.json", report)
    return report


def verify_run_record(result, record, path, source):
    expected_id = path.parent.name
    require(Path(result["record_path"]).resolve() == source
            and result["artifact_id"] == record["artifact_id"] == expected_id
            and Path(record["manifest_path"]).resolve() == path,
            f"Ran {record['artifact_id']}, expected this round's {expected_id}")
    require(record["provider"] == "renode" and record["status"] == "ok" and record["exit_code"] == 0
            and record["target"] == "default" and record["build_type"] == "Release"
            and record["requested_virtual_ms"] == record["virtual_ms"] == result["virtual_ms"] == DURATION,
            f"Expected successful {DURATION} ms Renode completion, got {record}")


def command(shell, command_line, cwd, log, timeout, *, env=None):
    started = monotonic()
    with log.open("wb") as output:
        try:
            result = subprocess.run([shell, "-c", command_line], cwd=cwd, stdin=subprocess.DEVNULL,
                                    stdout=output, stderr=subprocess.STDOUT, timeout=timeout, env=env, check=False)
        except subprocess.TimeoutExpired as error:
            raise SmokeFailure(f"Command exceeded {timeout} wall-clock seconds. See {log.name}") from error
    return result.returncode, log.read_text(encoding="utf-8", errors="replace"), monotonic() - started


def require_success(exit_code, output, logfile, *, downloads_dependencies=False):
    if not exit_code:
        return
    if downloads_dependencies:
        problem = GIT_NETWORK_ERROR.search(output)
        if problem and not COMPILER_ERROR.search(output, problem.end()):
            raise EnvironmentUnavailable(f"Git dependency download unavailable ({problem['reason']}). See {logfile}")
        pip = PIP_INSTALL.search(output)
        if pip:
            install_log = output[pip.end():]
            problem = PIP_NETWORK_ERROR.search(install_log)
            if problem and PIP_FALLBACK not in install_log:
                failed = PIP_TERMINAL_FAILURE.search(install_log, problem.end())
                if failed and not COMPILER_ERROR.search(install_log, failed.end()):
                    raise EnvironmentUnavailable(f"Python package index unavailable ({problem['reason']}). See {logfile}")
    raise SmokeFailure(f"Command exited with status {exit_code}. See {logfile}")


def check_environment(shell, sdk, evidence):
    renode = shutil.which("renode")
    if not renode and sys.platform == "darwin":
        renode = next((str(path / "Renode.app/Contents/MacOS/renode")
                       for path in (Path.home() / "Applications", Path("/Applications"))
                       if (path / "Renode.app/Contents/MacOS/renode").is_file()), None)
    tools = {
        "git": "git", "python": sys.executable, "cmake": "cmake", "make": "make",
        "arm-none-eabi-gcc": "arm-none-eabi-gcc", "renode": renode, "shell": shell,
    }
    versions = {}
    problems = []
    for name, program in tools.items():
        try:
            result = subprocess.run([program, "--version"], cwd=sdk, capture_output=True,
                                    text=True, check=True, timeout=15)
            versions[name] = {"path": shutil.which(program), "version": result.stdout.strip()}
        except (OSError, TypeError, subprocess.SubprocessError):
            problems.append(f"{name} unavailable")
    if renode and versions.get("renode", {}).get("version", "").partition("\n")[0] != "Renode v1.17.0":
        problems.append("Expected Renode v1.17.0")
    release = Path("/etc/os-release")
    distribution = release.read_text(encoding="utf-8") if sys.platform == "linux" and release.is_file() else None
    write_json(evidence / "environment.json", {"platform": platform.platform(), "distribution": distribution,
                                                "tools": versions, "problems": problems})
    if problems:
        raise EnvironmentUnavailable("; ".join(problems))


def check_arm_toolchain(shell, sdk, evidence, env):
    guide = (sdk / "docs/guides/first-run-environment.md").read_text(encoding="utf-8")
    section = guide.partition("## 工具链自检")[2].partition('<a name="renode">')[0]
    blocks = {tag: body for _, tag, body in fences(section)}
    require({"c", "sh"} <= blocks.keys(), "Environment guide is missing the C or shell toolchain probe")
    directory = evidence / "arm-toolchain"
    directory.mkdir()
    (directory / "arm-check.c").write_text(blocks["c"], encoding="utf-8")
    logfile = directory / "arm-check.log"
    result, output, _ = command(shell, blocks["sh"], directory, logfile, 30, env=env)
    if result:
        if re.search(r"fatal error: (?:stdint|stdlib|string)\.h:|"
                     r"cannot find (?:-l|[^\n]*?(?:\.specs|\.o))|"
                     r"cannot read spec file|"
                     r"^(?:[^\n]*[/\\])?arm-check\.c:\d+:\d+: error: "
                     r"no include path in which to search for (?:stdint|stdlib|string)\.h$|"
                     r"ld: error: .* uses VFP register arguments, [^\n]*libc_nano\.a\(",
                     output, re.IGNORECASE | re.MULTILINE):
            raise EnvironmentUnavailable("ARM target headers or libraries are unavailable. See arm-toolchain/arm-check.log")
        raise SmokeFailure("The documented ARM toolchain probe failed. See arm-toolchain/arm-check.log")
    require((directory / "arm-check.elf").is_file(), "The documented ARM probe did not produce arm-check.elf")


def run_smoke(args, report):
    sdk, evidence = args.sdk.resolve(), args.evidence.resolve()
    report["stage"] = "checkout"
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=sdk, text=True).strip()
    report["tested_sha"] = revision
    require(revision == args.expected_sha, f"Expected commit {args.expected_sha}, found {revision}")
    status = subprocess.check_output(["git", "status", "--porcelain"], cwd=sdk, text=True)
    require(not status, "Expected a clean checkout of the tested commit")
    readme = (sdk / "README.md").read_text(encoding="utf-8")
    (evidence / "README.md").write_text(readme, encoding="utf-8")
    for name in (".venv", "dl", ".PATH.env.json", ".git.mirror-source.json"):
        require(not (sdk / name).exists(), f"Expected a fresh SDK, found {name}")
    require(sdk.name == "fly", "SDK checkout must be named fly")
    app = sdk.parent / "fly-project" / APP
    require(not app.exists(), f"Expected an empty application directory, found {app}")

    env = {key: value for key, value in os.environ.items()
           if not key.startswith("FLY_") and key not in {"PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"}}
    report["stage"] = "readme"
    create, rounds, filename, before, after = published_steps(readme)
    report["stage"] = "environment"
    check_environment(args.shell, sdk, evidence)
    check_arm_toolchain(args.shell, sdk, evidence, env)
    report["stage"] = "create"
    result, output, _ = command(args.shell, f"{create} && pwd -P", sdk, evidence / "create.log", 60, env=env)
    require_success(result, output, "create.log")
    require(output.splitlines()[-1] == str(app) and "Created" in output,
            f"Expected creation to enter {app}. See create.log")
    project = json_file(app / "fly.project.json")
    shutil.copy2(app / "fly.project.json", evidence)
    shutil.copy2(app / "defconfig", evidence)
    require(set(project["packs"]) == {f"board/{BOARD}", f"app/{TEMPLATE}", "tool/renode"},
            f"Unexpected selected packs: {project['packs']}")
    require(not (app / "build").exists(), "Build directory exists before the documented first make_img")
    print(f"PASS  Create {APP} with tool/renode", flush=True)

    original_raw = None
    for index, (package, run) in enumerate(rounds, 1):
        directory = evidence / ("first-run" if index == 1 else "second-run")
        directory.mkdir()
        if index == 2:
            report["stage"] = "edit"
            source = app / filename
            old = source.read_bytes()
            require(old.splitlines().count(before.encode()) == 1, f"Expected one matching declaration in {filename}")
            updated = old.replace(before.encode(), after.encode(), 1)
            source.write_bytes(updated)
            (directory / "edit.diff").write_text(f"{filename}\n-{before}\n+{after}\n", encoding="utf-8")
        report["stage"] = f"{directory.name}/package"
        result, output, _ = command(args.shell, package, app, directory / "make_img.log", 900, env=env)
        require_success(result, output, f"{directory.name}/make_img.log", downloads_dependencies=True)
        path, manifest, observed = package_evidence(app, output, directory)
        cache = app / "build/cmake/CMakeCache.txt"
        cache_data = cache.read_text(encoding="utf-8")
        require("CMAKE_GENERATOR:INTERNAL=Unix Makefiles\n" in cache_data, "Expected the Unix Makefiles generator")
        resolved = re.search(r"^FLY_RESOLVED_SDK_DIR:[^=]+=([^\n]+)$", cache_data, re.MULTILINE)
        require(resolved, "CMake did not report the resolved SDK directory")
        actual_sdk = Path(resolved[1]).resolve()
        write_json(directory / "sdk.json", {"expected_sdk": str(sdk), "configured_sdk": str(actual_sdk)})
        require(actual_sdk == sdk, f"CMake resolved SDK {actual_sdk}, expected the tested checkout {sdk}")
        require(original_raw is None or observed["raw"]["sha256"] != original_raw,
                "Second-round raw BIN digest did not change")
        original_raw = observed["raw"]["sha256"]
        print(f"PASS  {directory.name} package · {observed['artifact_id']}", flush=True)

        report["stage"] = f"{directory.name}/renode"
        records = fresh_records(app)
        try:
            result, output, wall_seconds = command(args.shell, run, app, directory / "terminal.log", RENODE_COMMAND_WATCHDOG, env=env)
        except SmokeFailure:
            new_records = fresh_records(app) - records
            if len(new_records) == 1:
                collect_run(new_records, directory)
            raise
        new_records = fresh_records(app) - records
        if result and len(new_records) == 1:
            collect_run(new_records, directory)
        require_success(result, output, f"{directory.name}/terminal.log")
        source = collect_run(new_records, directory)
        detail = check_run(output, source, directory, path, manifest, observed, 1000 // index, wall_seconds)
        report["runs"].append(detail)
        print(f"PASS  {directory.name} · CRC OK · {len(detail['heartbeat_ms'])} heartbeats · "
              f"{detail['virtual_ms']} ms virtual · {detail['simulator_wall_seconds']:.2f} s wall", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk", required=True, type=Path, help="Fresh checkout at <workspace>/fly")
    parser.add_argument("--expected-sha", required=True, help="Full expected checkout commit ID")
    parser.add_argument("--evidence", required=True, type=Path, help="Directory outside the SDK and application")
    parser.add_argument("--shell", choices=("bash", "zsh"), default="bash")
    args = parser.parse_args()
    args.evidence.mkdir(parents=True, exist_ok=True)
    report = {"expected_sha": args.expected_sha, "stage": "start", "runs": []}
    print(f"Quick start · {BOARD} · {TEMPLATE}", flush=True)
    try:
        run_smoke(args, report)
        report.update(status="passed", stage="complete", message="Both documented Renode runs passed")
        code = 0
    except EnvironmentUnavailable as error:
        report.update(status="environment unverified", message=str(error))
        code = 2
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError, SmokeFailure) as error:
        report.update(status="behavior failed", message=str(error))
        code = 1
    print(f"{report['status'].upper()} · {report['stage']} · {report['message']} · See {args.evidence}")
    write_json(args.evidence / "report.json", report)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
