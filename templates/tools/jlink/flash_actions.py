"""J-Link consumes an existing common payload without altering it."""

import hashlib
import json
import os
from pathlib import Path
from platform import system
import shutil
import stat
import sys
import tempfile
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile, ZipInfo
from zlib import error as CompressionError

sys.path.insert(0, str(Path(os.environ["FLY_SDK_DIR"]) / "tool" / "python"))

from file_lock import file_lock
from firmware_payload import manifest_file, read_verified_manifest_bytes
from firmware_zip import publish_new_zip, select_zip_path
from jlink_support import check_tool, device_settings, materialized, offline_assets, tool, tool_path
from provider_runtime import ProviderError, provider_main, require_tool, run_child, tool_failed, validate_artifact


def _command_body(partitions, filenames):
    lines = ["r", "h"]
    for partition, filename in zip(partitions, filenames):
        if any(char in filename for char in '\r\n"'):
            raise ProviderError("INVALID_REQUEST", "J-Link command paths cannot contain quotes or newlines", exit_code=2)
        lines.append(f'loadfile "{filename}" {partition["address"]}')
    return "\n".join([*lines, "r", "g", "qc", ""])


def _commander_args(settings):
    device, interface, speed, scan_chain = settings
    return [
        "-ExitOnError", "1", "-NoGui", "1", "-AutoConnect", "1",
        "-Device", device, "-If", interface, "-Speed", speed, "-JTAGConf", scan_chain,
    ]


def flash_run(request, path, manifest, settings):
    commander = require_tool(tool(request, "jlink"), "J-Link Commander")
    partitions = manifest["partitions"]
    filenames = [tool_path(commander, manifest_file(path, part["bin"])) for part in partitions]
    identity = [
        {"name": part["name"], "address": part["address"], "sha256": part["bin"]["sha256"]}
        for part in partitions
    ]
    print(f"J-Link firmware {manifest['artifact_id']}", flush=True)
    for part in identity:
        print(f"  {part['name']} {part['address']} sha256={part['sha256']}", flush=True)
    with tempfile.TemporaryDirectory(prefix="fly-jlink-") as work:
        script = Path(work) / "download.jlink"
        script.write_text(_command_body(partitions, filenames), encoding="utf-8")
        status = run_child([commander, *_commander_args(settings), "-CommandFile", tool_path(commander, script)])
    if status:
        raise tool_failed("J-Link Commander", status)
    return {
        "artifact_id": manifest["artifact_id"], "partitions": identity,
        "record_path": None, "virtual_ms": None,
    }


def _launchers(settings):
    device, interface, speed, _ = settings
    flash_args = " ".join(_commander_args(settings))
    rtt_args = f"--device {device} --if {interface} --speed {speed}"
    cd_bin = '#!/bin/sh\nset -eu\ncd "$(dirname "$0")"\n'
    platform_case = (
        'case "$(uname -s):$(uname -m)" in\n'
        '  Darwin:*) reader=tool/jlink/macos/rtt-shell ;;\n'
        '  Linux:x86_64) reader=tool/jlink/linux-x64/rtt-shell ;;\n'
        '  Linux:i?86) reader=tool/jlink/linux-x86/rtt-shell ;;\n'
        '  *) echo "RTT reader unavailable on this host" >&2; exit 1 ;;\n'
        'esac\n'
    )
    win_init = (
        '@echo off\r\ncd /d "%~dp0" || exit /b 1\r\n'
        'set "platform=win-x64"\r\n'
        'if "%PROCESSOR_ARCHITECTURE%"=="x86" if "%PROCESSOR_ARCHITEW6432%"=="" set "platform=win-x86"\r\n'
    )
    return {
        "burn.sh": f'{cd_bin}exec "${{JLINK_EXE:-JLinkExe}}" {flash_args} -CommandFile download.jlink\n',
        "log.sh": f'{cd_bin}{platform_case}exec "$reader" {rtt_args}\n',
        "burn.bat": f'{win_init}"tool\\jlink\\%platform%\\JLink.exe" {flash_args} -CommandFile download.jlink\r\nexit /b %errorlevel%\r\n',
        "log.bat": f'{win_init}"tool\\jlink\\%platform%\\rtt-shell.exe" {rtt_args}\r\nexit /b %errorlevel%\r\n',
    }


def _files(partitions):
    for part in partitions:
        yield part["bin"]
        symbols = part["symbols"]
        if symbols:
            yield symbols["elf"]
            if symbols["debug_file"]:
                yield symbols["debug_file"]


def _digest(stream):
    checksum = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        checksum.update(block)
    return checksum.hexdigest()


def _entry(name, mode):
    entry = ZipInfo(name)
    entry.create_system = 3  # Make Unix modes explicit regardless of the host.
    entry.external_attr = (stat.S_IFREG | mode) << 16
    entry.compress_type = ZIP_DEFLATED
    return entry


def _asset_mode(name, source_mode):
    # Only the Unix RTT readers are executed with POSIX permission checks.
    if name.endswith("/rtt-shell") and (system() == "Windows" or source_mode & 0o111):
        return 0o755
    return 0o644


def _write_file(output, name, source, mode=None):
    with source.open("rb") as stream:
        metadata = os.fstat(stream.fileno())
        header = b""
        if mode is None:
            mode = _asset_mode(name, metadata.st_mode)
            # Read and keep the prefix from the very stream used to write the ZIP.
            # A previous path check cannot vouch for assets that changed since.
            header = stream.read(80)
            if not header or header.startswith(b"version https://git-lfs.github.com/spec/v1"):
                raise ProviderError("TOOL_MISSING",
                                    f"{source} is empty or an LFS pointer; run git lfs pull in the FLY SDK")
        entry = _entry(name, mode)
        entry.file_size = metadata.st_size
        with output.open(entry, "w") as destination:
            destination.write(header)
            shutil.copyfileobj(stream, destination)

        # Closing the ZIP writer replaces file_size with the actual byte count.
        after = os.fstat(stream.fileno())
        if (entry.file_size != metadata.st_size or after.st_size != metadata.st_size
                or after.st_mtime_ns != metadata.st_mtime_ns or after.st_ctime_ns != metadata.st_ctime_ns
                or after.st_mode != metadata.st_mode):
            raise ProviderError("ARTIFACT_MISMATCH", f"{name} changed during J-Link export")


def _members(source):
    """Read entries to check their CRCs and identify the content independent of the ZIP encoding."""
    with ZipFile(source) as archive:
        members = {}
        occupied = set()
        for entry in archive.infolist():
            name = entry.filename
            if name.casefold() in occupied:
                raise BadZipFile(f"Duplicate export member {name}")
            occupied.add(name.casefold())
            with archive.open(entry) as stream:
                members[name] = (entry.create_system, entry.external_attr, entry.file_size, _digest(stream))
    return members


def _reusable_digest(path, members):
    try:
        with path.open("rb") as stream:
            if _members(stream) == members:
                stream.seek(0)
                return _digest(stream)
    except Exception:
        # A ZIP that cannot be read and matched cannot be reused.
        return None
    return None


def _stage_zip(staged, path, manifest, settings, assets):
    partitions = manifest["partitions"]
    records = list(_files(partitions))
    scripts = {"download.jlink": _command_body(partitions, [part["bin"]["path"] for part in partitions]),
               **_launchers(settings)}
    names = ["manifest.json", *(record["path"] for record in records), *scripts,
             *(name for _, name in assets)]
    if len({name.casefold() for name in names}) != len(names):
        raise ProviderError("ARTIFACT_INVALID", "Firmware names conflict with J-Link ZIP members")

    manifest_bytes = read_verified_manifest_bytes(path, manifest)
    with ZipFile(staged, "w", ZIP_DEFLATED) as output:
        output.writestr(_entry("manifest.json", 0o644), manifest_bytes)
        for record in records:
            _write_file(output, record["path"], manifest_file(path, record), 0o644)
        for name, body in scripts.items():
            output.writestr(_entry(name, 0o755 if name.endswith(".sh") else 0o644), body)
        for source, name in assets:
            _write_file(output, name, source)
    try:
        members = _members(staged)
    except (BadZipFile, CompressionError, RuntimeError, EOFError) as error:
        raise ProviderError("ARTIFACT_INVALID", f"Cannot verify staged J-Link ZIP: {error}") from error
    if set(members) != set(names):
        raise ProviderError("ARTIFACT_INVALID", "J-Link ZIP is incomplete")
    for record in records:
        if members[record["path"]][2:] != (record["size"], record["sha256"]):
            raise ProviderError("ARTIFACT_MISMATCH", f"{record['path']} changed during J-Link export")
    generated = {"manifest.json": manifest_bytes, **{name: body.encode("utf-8") for name, body in scripts.items()}}
    for name, content in generated.items():
        if members[name][2:] != (len(content), hashlib.sha256(content).hexdigest()):
            raise ProviderError("ARTIFACT_INVALID", f"Cannot verify generated J-Link ZIP member {name}")
    return members


def export(request, path, manifest, settings):
    assets = offline_assets(request)
    missing = [str(src) for src, _ in assets if not materialized(src)]
    if missing:
        raise ProviderError("TOOL_MISSING", "Run git lfs pull in the FLY SDK for: " + ", ".join(missing))
    archive_dir = Path(request["project_root"]) / "image" / "exports" / "jlink" / request["target"] / request["build_type"]
    archive_dir.mkdir(parents=True, exist_ok=True)
    artifact_id = manifest["artifact_id"]
    with tempfile.TemporaryDirectory(prefix=".export-", dir=archive_dir) as staging:
        staged = Path(staging) / "export.zip"
        members = _stage_zip(staged, path, manifest, settings, assets)
        # Hash the portable entry metadata and uncompressed content hashes.
        identity = json.dumps(members, sort_keys=True, separators=(",", ":")).encode("utf-8")
        export_id = hashlib.sha256(identity).hexdigest()
        reusable = {}

        def matches(candidate):
            digest = _reusable_digest(candidate, members)
            if digest is None:
                return False
            reusable[candidate] = digest
            return True

        with file_lock(archive_dir / ".publish.lock"):
            archive = select_zip_path(archive_dir, manifest, "jlink-offline", export_id=export_id, matches=matches)
            sha256 = reusable.get(archive)
            if sha256 is None:
                with staged.open("rb") as stream:
                    sha256 = _digest(stream)
                publish_new_zip(staged, archive)
    print(f"J-Link export {artifact_id}: {archive}", flush=True)
    return {"artifact_id": artifact_id, "archive_path": str(archive), "sha256": sha256}


def action(request, _session):
    if request["action"] == "flash-run" and "duration_ms" in request["options"]:
        raise ProviderError("INVALID_REQUEST", "--duration-ms is only available for simulation", exit_code=2)
    settings = device_settings(request)
    if request["operation"] == "check":
        if request["action"] == "export":
            missing = [
                {"id": relative, "message": f"{path} is missing or an LFS pointer; run git lfs pull in the SDK"}
                for path, relative in offline_assets(request) if not materialized(path)
            ]
            return {"available": not missing, "missing": missing}
        return check_tool(request, "jlink", "Install SEGGER J-Link Commander or set the jlink tool path")
    path, manifest = validate_artifact(request)
    handler = {"flash-run": flash_run, "export": export}[request["action"]]
    return handler(request, path, manifest, settings)


if __name__ == "__main__":
    raise SystemExit(provider_main(action))
