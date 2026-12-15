"""J-Link consumes an existing common payload without altering it."""

import hashlib
import json
import os
import re
from pathlib import Path
from platform import system
import shutil
import stat
import sys
import tempfile
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile, ZipInfo
from zlib import error as CompressionError

SDK_ROOT = Path(os.environ["FLY_SDK_DIR"]).resolve()
sys.path.insert(0, str(SDK_ROOT / "tool" / "python"))

from file_lock import file_lock
from firmware_elf import ElfImage
from firmware_payload import manifest_file, read_verified_manifest_bytes
from firmware_zip import publish_new_zip, select_zip_path
from jlink_support import asset_directory, check_tool, device_settings, materialized, offline_assets, tool, tool_path
from provider_runtime import ProviderError, provider_main, require_tool, run_child, tool_failed, validate_artifact


# Unverifiable APP-only releases remain exportable for archival and inspection.
BOOT_UNAVAILABLE = object()


def _boot_requirement(manifest):
    """Return the installed BOOT range and digest required by a signed APP-only package."""
    parts = {part["name"]: part for part in manifest["partitions"]}
    signed = [part["name"] for part in manifest["partitions"] if "mcuboot" in part]
    if not signed:
        return None
    if signed != ["APP"]:
        raise ProviderError("ARTIFACT_INVALID", "MCUboot requires one signed APP partition")
    app = parts["APP"]
    meta = app["mcuboot"]
    if "boot_sha256" not in meta:
        return None if "BOOT" in parts else BOOT_UNAVAILABLE
    if set(parts) not in ({"APP"}, {"BOOT", "APP"}) or len(parts) != len(manifest["partitions"]):
        raise ProviderError("ARTIFACT_INVALID", "MCUboot permits only APP or BOOT + APP")

    from mcuboot_layouts import layout_profile

    layout = layout_profile(meta["layout"])
    size, digest = meta["boot_size"], meta["boot_sha256"]
    if layout and (layout["chip"] != manifest["chip"] or not 0 < size <= layout["boot_capacity"]
                   or int(app["address"], 16) != layout["primary_address"]
                   or app["bin"]["size"] > layout["slot_size"] - layout["trailer_size"]):
        raise ProviderError("ARTIFACT_INVALID", "Incompatible MCUboot layout")
    if "BOOT" in parts:
        boot = parts["BOOT"]
        if ((layout and int(boot["address"], 16) != layout["boot_address"])
                or boot["bin"]["sha256"] != digest or boot["bin"]["size"] != size):
            raise ProviderError("ARTIFACT_INVALID", "MCUboot APP requires a different BOOT binary")
        return None
    if not layout:
        return BOOT_UNAVAILABLE
    return layout["boot_address"], size, digest


def _check_boot(commander, settings, folder, requirement):
    address, size, digest = requirement
    boot = folder / "installed-boot"
    script = folder / "read-boot.jlink"
    script.write_text(f'SaveBin "{tool_path(commander, boot)}", {address:#x}, {size:#x}\nqc\n', encoding="utf-8")
    log = folder / "read-boot.log"
    with log.open("wb") as output:
        status = run_child([commander, *_commander_args(settings), "-CommandFile", tool_path(commander, script)],
                           stdout=output)
    report = log.read_text(encoding="utf-8", errors="replace")
    print(report, end="", flush=True)
    if status:
        raise tool_failed("J-Link BOOT read", status)
    serials = re.findall(r"^S/N:[ \t]*([1-9][0-9]*)[ \t]*$", report, re.MULTILINE)
    if len(serials) != 1:
        raise ProviderError("EXECUTION_ERROR", "Cannot identify one J-Link probe. No firmware programmed.")
    if not boot.is_file() or boot.stat().st_size != size or hashlib.sha256(boot.read_bytes()).hexdigest() != digest:
        raise ProviderError("INCOMPATIBLE_TARGET", "APP-only requires a matching BOOT. Use the full package first.")
    return serials[0]


def _command_body(partitions, filenames, completion=None):
    lines = ["r", "h"]
    for partition, filename in zip(partitions, filenames):
        if any(char in filename for char in '\r\n"'):
            raise ProviderError("INVALID_REQUEST", "J-Link command paths cannot contain quotes or newlines", exit_code=2)
        lines.append(f'loadfile "{filename}" {partition["address"]}')
    lines.extend(["r", "g"])
    # Commander can return 0 after an interrupted connection. Only a new log
    # opened after all LoadFile commands and the restart proves we got here.
    if completion is not None:
        if any(char in completion for char in '\r\n"'):
            raise ProviderError("INVALID_REQUEST", "Invalid J-Link temporary directory", exit_code=2)
        lines.append(f'Log "{completion}"')
    return "\n".join([*lines, "qc", ""])


def _commander_args(settings):
    device, interface, speed, scan_chain = settings
    return [
        "-ExitOnError", "1", "-NoGui", "1", "-AutoConnect", "1",
        "-Device", device, "-If", interface, "-Speed", speed, "-JTAGConf", scan_chain,
    ]


def flash_run(request, path, manifest, settings):
    requirement = _boot_requirement(manifest)
    if requirement is BOOT_UNAVAILABLE:
        raise ProviderError("INCOMPATIBLE_TARGET", "Cannot verify APP-only BOOT binding. Use a matching full package.")
    commander = require_tool(tool(request, "jlink"), "J-Link Commander")
    partitions = manifest["partitions"]
    identity = [
        {"name": part["name"], "address": part["address"], "sha256": part["bin"]["sha256"]}
        for part in partitions
    ]
    print(f"J-Link firmware {manifest['artifact_id']}", flush=True)
    for part in identity:
        print(f"  {part['name']} {part['address']} sha256={part['sha256']}", flush=True)
    with tempfile.TemporaryDirectory(prefix="fly-jlink-") as work:
        script = Path(work) / "download.jlink"
        completion = Path(work) / "completed.log"
        args = _commander_args(settings)
        # The published archive can change while the user connects the
        # probe. Verify and program only our private, per-run copy.
        filenames = []
        for part in partitions:
            record = part["bin"]
            copy = Path(work) / record["path"]
            shutil.copyfile(manifest_file(path, record), copy)
            with copy.open("rb") as stream:
                if copy.stat().st_size != record["size"] or _digest(stream) != record["sha256"]:
                    raise ProviderError("ARTIFACT_MISMATCH", f"{copy.name} changed before programming")
            filenames.append(tool_path(commander, copy))
        if requirement:
            serial = _check_boot(commander, settings, Path(work), requirement)
            args.extend(["-SelectEmuBySN", serial])
        commands = _command_body(partitions, filenames, tool_path(commander, completion))
        script.write_text(commands, encoding="utf-8")
        status = run_child([commander, *args, "-CommandFile", tool_path(commander, script)])
        if status:
            raise tool_failed("J-Link Commander", status)
        if not completion.is_file() or not completion.stat().st_size:
            raise ProviderError("EXECUTION_ERROR", "J-Link programming and verification not confirmed. "
                                "Check for interruption, probe connection, target power and writable "
                                "temporary storage before retrying.")
    return {
        "artifact_id": manifest["artifact_id"], "partitions": identity,
        "record_path": None, "virtual_ms": None,
    }


def _launchers(request):
    root = asset_directory(request).with_name("offline")
    scripts = {}
    for name in ("burn.sh", "log.sh", "burn.bat", "log.bat", "jlink-offline.ps1"):
        try:
            body = (root / name).read_text(encoding="utf-8")
        except (OSError, ValueError) as error:
            raise ProviderError("TOOL_MISSING", f"Cannot prepare offline J-Link launcher {name}: {error}") from error
        scripts[name] = body.replace("\n", "\r\n") if name.endswith(".bat") else body
    return scripts


def _settings_table(settings, commands):
    fields = ("device", "interface", "speed", "scan_chain")
    for field, value in zip(fields, settings):
        if not isinstance(value, str) or not value or any(char in value for char in "\r\n\t"):
            raise ProviderError("INVALID_REQUEST", f"Invalid J-Link setting {field}", exit_code=2)
    entries = "".join(f"{field}\t{value}\n" for field, value in zip(fields, settings))
    return entries + "download_sha256\t" + hashlib.sha256(commands.encode("utf-8")).hexdigest() + "\n"


def _rtt_addresses(path, part, programmed_ranges):
    symbols = part["symbols"]
    if not symbols:
        return []
    for role in ("elf", "debug_file"):
        record = symbols[role]
        if not record:
            continue
        content = manifest_file(path, record).read_bytes()
        if len(content) != record["size"] or hashlib.sha256(content).hexdigest() != record["sha256"]:
            raise ProviderError("ARTIFACT_MISMATCH", f"{record['path']} changed during J-Link export")
        try:
            addresses = ElfImage(content).writable_symbol_addresses("_SEGGER_RTT")
        except ValueError:
            # An optional symbol table may be missing or use an unsupported form.
            continue
        addresses = [
            address for address in addresses if 0 < address <= 0xffffffff
            and not any(start <= address < end for start, end in programmed_ranges)
        ]
        if addresses:
            return addresses
    return []


def _rtt_table(path, partitions):
    # Trust the selected archive's programmed ranges. The consuming board's
    # present-day memory layout may differ from the one that produced the ELF.
    programmed_ranges = []
    for part in partitions:
        start = int(part["address"], 16)
        programmed_ranges.append((start, start + part["capacity"]))
    return "".join(f"{part['name']}\t{part['version']}\t{address:#x}\n"
                   for part in partitions for address in _rtt_addresses(path, part, programmed_ranges))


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


def _offline_commands(partitions, requirement):
    # A direct Commander invocation must stop before the launcher-only checks.
    lines = ["qc"]
    if requirement is BOOT_UNAVAILABLE:
        lines.append("// BOOT unavailable")
    elif requirement:
        address, size, digest = requirement
        lines.append(f"// BOOT {address:#x} {size} {digest}")
    images = [part["bin"] for part in partitions]
    lines.extend(f'// SHA256 {image["sha256"]} {image["size"]} {image["path"]}' for image in images)
    lines.append("qc\n" if requirement is BOOT_UNAVAILABLE else _command_body(partitions, [image["path"] for image in images]))
    return "\n".join(lines)


def _stage_zip(staged, path, manifest, settings, assets, launchers, requirement):
    partitions = manifest["partitions"]
    records = list(_files(partitions))
    commands = _offline_commands(partitions, requirement)
    scripts = {**launchers,
               "download.jlink": commands,
               "jlink-settings.tsv": _settings_table(settings, commands),
               "rtt-addresses.tsv": _rtt_table(path, partitions)}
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
    requirement = _boot_requirement(manifest)
    assets = offline_assets(request)
    missing = [str(src) for src, _ in assets if not materialized(src)]
    if missing:
        raise ProviderError("TOOL_MISSING", "Run git lfs pull in the FLY SDK for: " + ", ".join(missing))
    archive_dir = Path(request["project_root"]) / "image" / "exports" / "jlink" / request["target"] / request["build_type"]
    archive_dir.mkdir(parents=True, exist_ok=True)
    artifact_id = manifest["artifact_id"]
    with tempfile.TemporaryDirectory(prefix=".export-", dir=archive_dir) as staging:
        staged = Path(staging) / "export.zip"
        members = _stage_zip(staged, path, manifest, settings, assets, _launchers(request), requirement)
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
