"""Install this project's FLY SDK from fly.lock using only Git and Python."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from time import time


MANAGED_MARKER = ".git/fly-managed"
SDK_ENTRY_FILES = ("tools/python/build.py", "cmake/fly-configure.cmake")
SETUP_COMMAND = "./build.sh setup or build.bat setup on Windows"
RUN_SETUP = f"Run {SETUP_COMMAND}."
LOCAL_SDK_RECOVERY = (
    "Select the locked SDK commit. To install from fly.lock, clear the applicable "
    "FLY_ROOT, .fly-root, or CMake FLY_SDK_DIR override, or move the unmanaged fly path aside, "
    f"then run {SETUP_COMMAND}."
)


def git_result(directory, args, *, diagnostic=False, **kwargs):
    command = ["git", "-C", str(directory)]
    if diagnostic:
        command.extend(["-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false",
                        "-c", "core.hooksPath=", "-c", "submodule.recurse=false"])
        timeout = 2
        if os.environ.get("FLY_DOCTOR_DEADLINE"):
            timeout = min(timeout, float(os.environ["FLY_DOCTOR_DEADLINE"]) - time())
        if timeout <= 0:
            raise subprocess.TimeoutExpired(command, timeout)
        kwargs.update(timeout=timeout, env=dict(os.environ, GIT_OPTIONAL_LOCKS="0",
                                          GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0"))
    return subprocess.run([*command, *args], **kwargs)


def git(directory, *args, capture=False, diagnostic=False):
    result = git_result(directory, args, diagnostic=diagnostic, check=True, text=True,
                        stdout=subprocess.PIPE if capture else None)
    return result.stdout.strip() if capture else None


def read_lock(project):
    try:
        with (project / "fly.lock").open(encoding="utf-8") as lock:
            pin = json.load(lock)
    except json.JSONDecodeError as error:
        raise ValueError("fly.lock is not valid JSON. Ask the project maintainer for the pin.") from error
    if not isinstance(pin, dict):
        raise ValueError("fly.lock must be a JSON object with url and commit fields.")
    return pin


def is_commit(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-fA-F]{40}(?:[0-9a-fA-F]{24})?", value) is not None


def read_pin(project):
    pin = read_lock(project)
    url = pin.get("url")
    commit = pin.get("commit")
    if not isinstance(url, str) or not url.strip() or not is_commit(commit):
        raise ValueError("fly.lock needs a repository URL and a full FLY commit. Ask the project maintainer for the pin.")
    return url, commit.lower()


def is_sdk(directory):
    return all((directory / entry).is_file() for entry in SDK_ENTRY_FILES)


def is_managed(directory):
    # A junction can expose a different project's managed SDK on Windows.
    return (
        not directory.is_symlink()
        and (directory / MANAGED_MARKER).is_file()
        and directory.resolve() == directory.parent.resolve() / directory.name
    )


def head(directory, *, diagnostic=False):
    return git(directory, "rev-parse", "--verify", "HEAD", capture=True, diagnostic=diagnostic)


def configured_origin(directory, *, diagnostic=False):
    return git(directory, "config", "--local", "--get", "remote.origin.url", capture=True, diagnostic=diagnostic)


class DiagnosticUnverified(ValueError):
    pass


def has_changes(directory, *, diagnostic=False):
    if not diagnostic:
        return bool(git(directory, "status", "--porcelain", capture=True))

    # Filters may execute subprocesses and write to the checkout. Read status
    # with the configured filters disabled, then verify materialized LFS files
    # against the SHA-256 pointers in the index without calling Git LFS.
    configured = git_result(directory, ["config", "--name-only", "--get-regexp", r"^filter\."],
                            diagnostic=True, capture_output=True, text=True)
    if configured.returncode not in (0, 1):
        configured.check_returncode()
    drivers = {key.rsplit(".", 1)[0] for key in configured.stdout.splitlines() if key.count(".") >= 2}
    args = [option for driver in sorted(drivers) for key, value in
            (("clean", ""), ("process", ""), ("required", "false"))
            for option in ("-c", f"{driver}.{key}={value}")]
    status = git_result(directory, [*args, "status", "--porcelain", "-z"], diagnostic=True,
                        check=True, capture_output=True).stdout.rstrip(b"\0")
    for item in status.split(b"\0") if status else ():
        if not item.startswith(b" M "):
            return True
        name = os.fsdecode(item[3:])
        attributes = git_result(directory, ["check-attr", "-z", "filter", "--", name], diagnostic=True,
                                check=True, capture_output=True).stdout.split(b"\0")
        if attributes[2] in (b"unspecified", b"unset"):
            return True
        if attributes[2] != b"lfs":
            raise DiagnosticUnverified(f"Cannot verify filtered SDK file {name} without running its Git filter.")
        pointer = git_result(directory, ["cat-file", "blob", f":{name}"], diagnostic=True,
                             check=True, capture_output=True).stdout
        match = re.fullmatch(rb"version https://git-lfs.github.com/spec/v1\noid sha256:([a-f0-9]{64})\nsize ([0-9]+)\n", pointer)
        target = directory / name
        if match is None or not target.is_file() or target.stat().st_size != int(match[2]):
            return True
        digest = sha256()
        with target.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest().encode("ascii") != match[1]:
            return True
    return False


def check_local_pin(project, sdk, *, diagnostic=False):
    try:
        pin = read_lock(project)
    except FileNotFoundError:
        return
    # Generation from an SDK archive records a null commit for local use.
    if "commit" in pin and pin["commit"] is None:
        return
    expected = pin.get("commit")
    if not is_commit(expected):
        raise ValueError("fly.lock needs a full FLY commit. Ask the project maintainer for the pin.")

    result = git_result(
        sdk, ["rev-parse", "--show-toplevel", "HEAD"], diagnostic=diagnostic,
        capture_output=True,
        text=True,
        encoding=sys.getfilesystemencoding(),
        errors="surrogateescape",
    )
    # Git can walk up to the application's repository when the SDK has no Git metadata.
    lines = result.stdout.rstrip("\n").rsplit("\n", 1)
    if (result.returncode != 0 or len(lines) != 2 or not is_commit(lines[1])
            or Path(lines[0]).resolve() != sdk.resolve()):
        raise ValueError(f"Cannot verify the expected SDK commit {expected} at {sdk}. {LOCAL_SDK_RECOVERY}")
    actual = lines[1]
    expected = expected.lower()
    if actual != expected:
        raise ValueError(
            f"The selected FLY SDK at {sdk} differs from fly.lock "
            f"(expected {expected}, found {actual}). {LOCAL_SDK_RECOVERY}"
        )


    return expected, actual


def check_managed_sdk(project, sdk, *, diagnostic=False):
    url, expected = read_pin(project)
    actual = head(sdk, diagnostic=diagnostic)
    if actual != expected:
        raise ValueError(
            f"The installed FLY SDK at {sdk} differs from fly.lock (expected {expected}, found {actual}). "
            f"Clear any FLY_ROOT override, then run {SETUP_COMMAND}."
        )
    if configured_origin(sdk, diagnostic=diagnostic) != url:
        raise ValueError(
            f"The installed FLY SDK repository differs from fly.lock. Move the existing {sdk} aside. {RUN_SETUP}"
        )
    if has_changes(sdk, diagnostic=diagnostic):
        raise ValueError(
            "The installed FLY SDK has local changes. Use FLY_ROOT to build with a separate local checkout "
            "at the locked commit."
        )


    return expected, actual


def check_selected_sdk(project, sdk, *, diagnostic=False):
    if not is_sdk(sdk):
        raise ValueError(f"A compatible FLY SDK was not found at {sdk}. Check the selected path. {RUN_SETUP}")
    installed = project / "fly"
    if is_managed(installed) and installed.resolve() == sdk.resolve():
        return check_managed_sdk(project, installed, diagnostic=diagnostic)
    return check_local_pin(project, sdk, diagnostic=diagnostic)


def resolve_sdk(project, explicit=None):
    override = explicit or os.environ.get("FLY_ROOT")
    if not override:
        installed = project / "fly"
        if os.path.lexists(installed):
            return installed
        path_file = project / ".fly-root"
        if not path_file.is_file():
            return None
        override = path_file.read_text(encoding="utf-8").splitlines()
        if not override or not override[0]:
            raise ValueError(f"No SDK path is recorded in {path_file}. {RUN_SETUP}")
        override = override[0]
    return project / Path(override).expanduser()


def require_sdk(project, explicit=None):
    selected = resolve_sdk(project, explicit)
    if selected is None:
        raise ValueError(f"Could not locate FLY. {RUN_SETUP} Alternatively, set FLY_ROOT.")
    check_selected_sdk(project, selected)
    return selected.resolve()


def build_python(sdk, *, timeout=None):
    venv_python = sdk / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
    for candidate in (os.environ.get("FLY_PYTHON"), str(venv_python)):
        python = shutil.which(candidate) if candidate else None
        if python:
            try:
                result = subprocess.run(
                    [python, *(["-B"] if timeout is not None else []),
                     "-c", "import sys; sys.exit(sys.version_info < (3, 8))"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout,
                )
            except OSError:
                continue
            if result.returncode == 0:
                return os.path.abspath(python)
    return sys.executable


def run_build(project, arguments):
    sdk = require_sdk(project)
    python = build_python(sdk)
    command = [python, "-B", str(sdk / "tools/python/build.py"), "--project-dir", str(project), *arguments]
    environment = dict(os.environ, _FLY_APPLICATION_LAUNCHER="1")
    if os.name != "nt":
        os.execve(python, command, environment)
    return subprocess.call(command, env=environment)


def run_doctor(project, arguments):
    parser = argparse.ArgumentParser(prog="build.bat doctor" if os.name == "nt" else "./build.sh doctor",
                                     description="Check local application prerequisites offline.")
    parser.add_argument("--action", choices=["flash-run"], help="Check runtime prerequisites instead of build prerequisites.")
    parser.add_argument("--via", metavar="PROVIDER", help="Select an enabled provider for --action flash-run.")
    options = parser.parse_args(arguments)
    if options.via is not None and (not options.via or not options.action):
        parser.error("--via requires --action flash-run and a provider name")

    selected = resolve_sdk(project)
    if selected is None:
        raise ValueError(f"Could not locate FLY. {RUN_SETUP} Alternatively, set FLY_ROOT to the matching local SDK.")
    try:
        expected, actual = check_selected_sdk(project, selected, diagnostic=True) or (None, None)
        if actual is None and (selected / ".git").exists():
            actual = head(selected, diagnostic=True)
    except subprocess.TimeoutExpired:
        print(f"[UNVERIFIED] SDK: {selected}; Git did not respond. Dependent checks were skipped.", file=sys.stderr)
        return 1
    except DiagnosticUnverified as error:
        print(f"[UNVERIFIED] SDK: {selected}; {error} Dependent checks were skipped.", file=sys.stderr)
        return 1
    sdk = selected.resolve()
    source = "FLY_ROOT" if os.environ.get("FLY_ROOT") else "project-local fly" if selected == project / "fly" else ".fly-root"
    if not (sdk / "tools/python/doctor.py").is_file():
        raise ValueError(f"The selected FLY SDK at {sdk} has no doctor command. "
                         "Use build --help and the available action queries from that SDK version.")
    sys.path.insert(0, str(sdk / "tools/python"))
    from doctor import application

    selected_python = sys.executable
    if options.action is None:
        try:
            selected_python = build_python(sdk, timeout=2)
        except subprocess.TimeoutExpired as error:
            print(f"[UNVERIFIED] Build Python: {error.cmd[0]} did not respond during interpreter selection.", file=sys.stderr)
            return 1
    return application(sdk, project, options, (source, expected, actual), build_python=selected_python)


def checkout(directory, commit):
    git(directory, "fetch", "--depth=1", "--no-tags", "origin", commit)
    if git(directory, "rev-parse", "--verify", "FETCH_HEAD", capture=True) != commit:
        raise ValueError("Git fetched a different commit than the one in fly.lock.")
    try:
        for entry in SDK_ENTRY_FILES:
            git(directory, "cat-file", "-e", f"{commit}:{entry}")
    except subprocess.CalledProcessError as error:
        raise ValueError("The locked FLY commit does not support application-root CMake. Update fly.lock.") from error
    git(directory, "checkout", "--detach", commit)


def install(project, sdk, url, commit):
    with tempfile.TemporaryDirectory(prefix=".fly-setup-", dir=project) as temp:
        staging = Path(temp)
        object_format = ["--object-format=sha256"] if len(commit) == 64 else []
        git(staging, "init", "--quiet", *object_format)
        git(staging, "remote", "add", "--", "origin", url)
        checkout(staging, commit)
        if not is_sdk(staging):
            raise ValueError("The locked commit does not contain a FLY SDK.")
        (staging / MANAGED_MARKER).touch()
        if os.path.lexists(sdk):
            raise FileExistsError(f"{sdk} appeared during setup. Run setup again to inspect it.")
        staging.rename(sdk)


def setup(project, sdk):
    selected = resolve_sdk(project)
    if selected is not None and (os.environ.get("FLY_ROOT") or selected != sdk or not is_managed(sdk)):
        check_selected_sdk(project, selected)
        print(f"Using local FLY SDK at {selected.resolve()}")
        return

    url, commit = read_pin(project)
    if is_managed(sdk):
        if configured_origin(sdk) != url:
            raise ValueError(f"The URL in fly.lock changed. Move your existing {sdk} checkout before running setup.")
        if has_changes(sdk):
            raise ValueError(f"{sdk} contains local changes. Review them before running setup.")
        if head(sdk) != commit:
            branch = git(sdk, "rev-parse", "--abbrev-ref", "HEAD", capture=True)
            if branch != "HEAD":
                raise ValueError(f"{sdk} is on branch {branch}. Setup updates detached checkouts only.")
            checkout(sdk, commit)
    else:
        install(project, sdk, url, commit)
    if not is_sdk(sdk):
        raise ValueError("The locked FLY commit does not support application-root CMake. Update fly.lock.")
    print(f"FLY SDK ready at {commit} in {sdk}")


def main(arguments=None):
    parser = argparse.ArgumentParser(prog="build.bat setup" if os.name == "nt" else "./build.sh setup",
                                     description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help=argparse.SUPPRESS)
    mode.add_argument("--resolve", action="store_true", help=argparse.SUPPRESS)
    mode.add_argument("--build", nargs=argparse.REMAINDER, help=argparse.SUPPRESS)
    parser.add_argument("--sdk-dir", help=argparse.SUPPRESS)
    parser.add_argument("--configured-sdk-dir", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(arguments)
    if args.sdk_dir is not None and not (args.check or args.resolve):
        parser.error("--sdk-dir requires --check or --resolve")
    if args.configured_sdk_dir is not None and not args.resolve:
        parser.error("--configured-sdk-dir requires --resolve")
    project = Path(__file__).resolve().parents[2]
    sdk = project / "fly"
    try:
        if args.check:
            if args.sdk_dir is not None:
                check_selected_sdk(project, project / Path(args.sdk_dir).expanduser())
            elif is_managed(sdk):
                check_managed_sdk(project, sdk)
        elif args.resolve:
            # A build subprocess uses its launcher's already selected SDK.
            explicit = os.environ.get("FLY_APP_SDK_DIR") or args.sdk_dir
            selected = require_sdk(project, explicit)
            if args.configured_sdk_dir is None:
                print(selected.as_posix())
            elif selected != args.configured_sdk_dir:
                raise ValueError(
                    f"The selected FLY SDK moved from {args.configured_sdk_dir} to {selected}. "
                    "Reconfigure the application with CMake before building."
                )
        elif args.build is not None:
            if args.build[:1] == ["setup"]:
                return main(args.build[1:])
            if args.build[:1] == ["doctor"]:
                signal.signal(signal.SIGINT, signal.default_int_handler)
                signal.signal(signal.SIGTERM, signal.default_int_handler)
                return run_doctor(project, args.build[1:])
            return run_build(project, args.build)
        else:
            setup(project, sdk)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"FLY SDK: {error}", file=sys.stderr)
        if args.build is not None and args.build[:1] == ["doctor"]:
            print("[INFO] Dependent checks: application prerequisites were not checked", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        if args.build is not None and args.build[:1] == ["doctor"]:
            print("FLY doctor interrupted.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
