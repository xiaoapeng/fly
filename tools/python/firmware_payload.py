"""Build and verify probe-independent FLY firmware archives."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import re
import runpy
import subprocess
from tempfile import TemporaryDirectory
from typing import NamedTuple
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile
from zlib import error as ZipDataError

from file_lock import file_lock
from firmware_elf import ElfImage
from firmware_parts import parse_firmware_parts
from firmware_zip import publish_new_zip, select_zip_path, zip_name_candidates


# The only signed format in schema 3. Neither CLI arguments nor archive
# metadata may supply the verifier path.
_SIGNED_FORMAT = "mcuboot"
SCHEMA_VERSION = 3
OBJCOPY_ARGS = ("--strip-debug", "--strip-unneeded", "-O", "binary")
OBJCOPY_RULE_VERSION = 1

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
_HEX_ADDRESS = re.compile(r"0x(?:0|[1-9a-f][0-9a-f]*)")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_VERSION = re.compile(r"v(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}")
_MANIFEST_FIELDS = "schema_version artifact_id chip target build_type firmware_name created_at source partitions"
_PARTITION_FIELDS = "name version address capacity bin origin symbols objcopy"

PACKAGE_RECEIPT = "_FLY_PACKAGE_RECEIPT"

class ArtifactError(ValueError):
    def __init__(self, message, code="ARTIFACT_INVALID", **details):
        super().__init__(message)
        self.code = code
        self.details = details


def _digest(content):
    return sha256(content).hexdigest()


def _canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def _manifest_bytes(manifest):
    """格式化发布清单，工件标识仍由紧凑的规范 JSON 计算。"""
    return (json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def _artifact_id(manifest):
    data = {key: value for key, value in manifest.items() if key != "artifact_id"}
    data["partitions"] = sorted(data["partitions"], key=lambda part: part["name"])
    return _digest(_canonical_json(data))


def _strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ArtifactError(f"Repeated JSON key {key!r}")
        result[key] = value
    return result


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=_strict_object)
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ArtifactError(f"Cannot read {path}: {error}") from error


def _keys(value, expected, label):
    if not isinstance(value, dict) or set(value) != set(expected.split()):
        raise ArtifactError(f"{label}: expected only the fields {expected}")


def _string(value, label, pattern=None):
    if not isinstance(value, str) or not value or (pattern and not pattern.fullmatch(value)):
        raise ArtifactError(f"{label}: invalid value {value!r}")
    return value


def _uint(value, label, minimum=0):
    if type(value) is not int or value < minimum:
        raise ArtifactError(f"{label}: expected integer >= {minimum}")
    return value


def _record(path, content):
    return {"path": path.as_posix(), "sha256": _digest(content), "size": len(content)}


def manifest_file(manifest_path, record):
    """Resolve a single archive file without allowing paths outside the artifact."""
    relative = _string(record["path"], "file path")
    path = PurePosixPath(relative)
    if (path.is_absolute() or "\\" in relative or ":" in relative or
            any(part in ("", ".", "..") for part in relative.split("/"))):
        raise ArtifactError(f"Unsafe archive path {relative!r}")
    try:
        root = Path(manifest_path).resolve(strict=True).parent
        candidate = root.joinpath(*path.parts).resolve(strict=True)
        if root not in candidate.parents or not candidate.is_file():
            raise ArtifactError(f"Invalid archive file {relative!r}")
    except (OSError, RuntimeError) as error:
        raise ArtifactError(f"Archive file {relative!r} is unavailable: {error}") from error
    return candidate


def _read_file(manifest_path, record, label, claimed):
    _keys(record, "path sha256 size", label)
    _string(record["sha256"], label + " hash", _SHA256)
    _uint(record["size"], label + " size", 1)
    path = manifest_file(manifest_path, record)
    if path in claimed or path == Path(manifest_path).resolve():
        raise ArtifactError(f"{label}: reused archive file {path}")
    claimed.add(path)
    try:
        if path.stat().st_size != record["size"]:
            raise ArtifactError(f"{label}: file size differs from manifest")
        content = path.read_bytes()
    except OSError as error:
        raise ArtifactError(f"{label}: cannot read {path}: {error}") from error
    if len(content) != record["size"] or _digest(content) != record["sha256"]:
        raise ArtifactError(f"{label}: file hash or size differs from manifest")
    return content


def _validate_firmware_name(value):
    _string(value, "firmware name")
    if "\0" in value:
        raise ArtifactError("Invalid firmware name")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ArtifactError("Firmware name contains invalid UTF-8 characters") from error


def _capacity_failed(name, actual, limit):
    return ArtifactError(f"Partition {name}: packed firmware is {actual} bytes, exceeds capacity {limit} bytes",
                         "CAPACITY_EXCEEDED", partition=name, packed_size=actual, capacity=limit)


def _bin_name(part):
    suffix = ".signed.bin" if _SIGNED_FORMAT in part else ".bin"
    return part["name"] + suffix


def _attachment_names(manifest):
    if "files" not in manifest:
        return []
    records = manifest["files"]
    if not isinstance(records, list) or not records:
        raise ArtifactError("Expected a nonempty files array")
    reserved = {"manifest.json", "symbols"}
    reserved.update(_bin_name(part).casefold() for part in manifest["partitions"])
    names = []
    for record in records:
        _keys(record, "path sha256 size", "attachment")
        name = _string(record["path"], "attachment name")
        if (any(c in name for c in '/\\:*?"<>|\0') or name.endswith((" ", "."))
                or name.casefold() in reserved):
            raise ArtifactError(f"Invalid or conflicting attachment name: {name!r}")
        reserved.add(name.casefold())
        names.append(name)
    return names


def _signed_release():
    path = Path(__file__).resolve().parents[2] / "packages/mcuboot/release.py"
    if not path.is_file():
        raise ArtifactError("Signed image support is missing from this SDK")
    return runpy.run_path(str(path))


def _symbol_input(part, binary):
    """Return the bytes covered by the ELF and their physical load address."""
    if _SIGNED_FORMAT in part:
        return _signed_release()["symbol_input"](part, binary)
    return binary, int(part["address"], 16)


def boot_requirement(manifest):
    """For a verified archive return None, BOOT_UNAVAILABLE or (address, size, sha256)."""
    if not any(_SIGNED_FORMAT in part for part in manifest["partitions"]):
        return None
    try:
        return _signed_release()["boot_requirement"](manifest)
    except ValueError as error:
        raise ArtifactError(str(error)) from error


def _verify_partition(manifest_path, part, claimed):
    name = part["name"]
    binary = _read_file(manifest_path, part["bin"], f"{name} BIN", claimed)
    if len(binary) > part["capacity"]:
        raise _capacity_failed(name, len(binary), part["capacity"])

    if part["origin"] not in ("built", "external"):
        raise ArtifactError(f"Partition {name}: unknown origin")
    symbols = part["symbols"]
    if symbols is None:
        if part["origin"] == "built" or part["objcopy"] is not None:
            raise ArtifactError(f"Partition {name}: missing paired ELF")
        return
    _keys(symbols, "elf debug_file", f"{name} symbols")
    elf = _read_file(manifest_path, symbols["elf"], f"{name} ELF", claimed)
    debug = b""
    debug_name = None
    debug_file = symbols["debug_file"]
    if debug_file is not None:
        debug = _read_file(manifest_path, debug_file, f"{name} debug file", claimed)
        path = PurePosixPath(debug_file["path"])
        if path.parent != PurePosixPath(symbols["elf"]["path"]).parent:
            raise ArtifactError(f"Partition {name}: debug file must be next to ELF")
        debug_name = path.name
    _keys(part["objcopy"], "rule_version tool_version args load_address", f"{name} objcopy")
    _string(part["objcopy"]["tool_version"], f"{name} objcopy version")
    _string(part["objcopy"]["load_address"], f"{name} ELF load address", _HEX_ADDRESS)
    if (type(part["objcopy"]["rule_version"]) is not int or
            part["objcopy"]["rule_version"] != OBJCOPY_RULE_VERSION or
            part["objcopy"]["args"] != list(OBJCOPY_ARGS)):
        raise ArtifactError(f"Partition {name}: unsupported ELF export rule")
    try:
        image = ElfImage(elf)
        payload, address = _symbol_input(part, binary)
        lma = image.verify_binary(payload, address, part["capacity"])
        if part["objcopy"]["load_address"] != hex(lma):
            raise ValueError("ELF load address differs from recorded objcopy load address")
        image.verify_debug_file(debug_name, debug)
    except ValueError as error:
        code = getattr(error, "code", "ARTIFACT_MISMATCH")
        raise ArtifactError(f"Partition {name}: {error}", code, partition=name) from error


def _project_storage(project_root, partitions):
    # 独立打包工具没有工程清单。仅新发布读取应用配置，历史包始终按自身清单验证。
    if not (project_root / "fly.project.json").is_file():
        return ()
    from partitions import project_layout

    try:
        storage, layout, _ = project_layout(project_root, optional=True)
        if layout:
            for part in partitions:
                if _SIGNED_FORMAT in part:
                    _signed_release()["check_project_layout"](part[_SIGNED_FORMAT], layout)
    except (OSError, ValueError, KeyError) as error:
        raise ArtifactError(f"Cannot resolve partitions.json: {error}") from error
    return storage


def _validate_ranges(partitions, storage=()):
    names = set()
    binaries = set()
    regions = []
    for part in partitions:
        signed = isinstance(part, dict) and _SIGNED_FORMAT in part
        _keys(part, _PARTITION_FIELDS + (" " + _SIGNED_FORMAT if signed else ""), "partition")
        name = _string(part["name"], "partition name", _NAME)
        if name.casefold() in names:
            raise ArtifactError(f"Repeated partition {name!r}")
        names.add(name.casefold())
        # A raw APP.signed and a signed APP both export APP.signed.bin.
        binary = _bin_name(part).casefold()
        if binary in binaries:
            raise ArtifactError(f"Conflicting BIN name for partition {name!r}")
        binaries.add(binary)
        address = int(_string(part["address"], f"{name} address", _HEX_ADDRESS), 16)
        if signed:
            if part["origin"] != "built":
                raise ArtifactError(f"Partition {name}: signed image requires a project ELF")
            _string(part["version"], f"{name} version")
        else:
            _string(part["version"], f"{name} version", _VERSION)
        capacity = _uint(part["capacity"], f"{name} capacity", 1)
        end = address + capacity
        for row in storage:
            start = row["address"]
            limit = start + row["size"]
            if address < limit and start < end:
                raise ArtifactError(f"Partition {name} [{address:#x}, {end:#x}) overlaps "
                                    f"storage.{row['name']} [{start:#x}, {limit:#x})")
        regions.append((address, end, name))
    regions.sort()
    for previous, current in zip(regions, regions[1:]):
        if current[0] < previous[1]:
            raise ArtifactError(f"Partitions {previous[2]} and {current[2]} overlap")


def load_artifact(manifest_path, *, chip=None, artifact_id=None, target=None, build_type=None):
    """Validate a published firmware archive and return its manifest unchanged."""
    path = Path(manifest_path)
    manifest = _read_json(path)
    version = manifest.get("schema_version") if isinstance(manifest, dict) else None
    if type(version) is not int or version != SCHEMA_VERSION:
        raise ArtifactError("Unsupported firmware manifest version. Rebuild and repackage with make-img.")
    _keys(manifest, _MANIFEST_FIELDS + (" files" if "files" in manifest else ""), "firmware manifest")
    _string(manifest["artifact_id"], "artifact ID", _SHA256)
    for field in ("chip", "target", "build_type"):
        _string(manifest[field], field, _NAME)
    for field, expected in (("chip", chip), ("artifact_id", artifact_id), ("target", target), ("build_type", build_type)):
        if expected is not None and manifest[field] != expected:
            raise ArtifactError(f"Artifact {field} is {manifest[field]!r}, expected {expected!r}", "ARTIFACT_MISMATCH")
    _validate_firmware_name(manifest["firmware_name"])
    timestamp = _string(manifest["created_at"], "creation time")
    try:
        if not timestamp.endswith("Z") or "T" not in timestamp:
            raise ValueError
        datetime.fromisoformat(timestamp[:-1] + "+00:00")
    except ValueError as error:
        raise ArtifactError("Expected UTC ISO-8601 creation time") from error
    _keys(manifest["source"], "git_commit dirty", "firmware source")
    if manifest["source"]["git_commit"] is not None:
        _string(manifest["source"]["git_commit"], "git commit", re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}"))
    if type(manifest["source"]["dirty"]) is not bool:
        raise ArtifactError("Source dirty flag must be boolean")
    partitions = manifest["partitions"]
    if not isinstance(partitions, list) or not partitions:
        raise ArtifactError("Expected a nonempty partition array")
    _validate_ranges(partitions)
    claimed = set()
    for part in partitions:
        _verify_partition(path, part, claimed)
    _attachment_names(manifest)
    for record in manifest.get("files", ()):
        _read_file(path, record, "attachment", claimed)
    if _artifact_id(manifest) != manifest["artifact_id"]:
        raise ArtifactError("Artifact ID differs from the manifest content", "ARTIFACT_MISMATCH")
    return manifest


def image_directory(project_root, target, build_type):
    """Default output lives directly under the configuration, named packages beside its files."""
    _string(target, "target", _NAME)
    _string(build_type, "build type", _NAME)
    if (target.casefold() in ("symbols", "manifest.json") or target.endswith(".")
            or target.lower().endswith((".bin", ".zip"))):
        raise ArtifactError(f"Reserved package name: {target}")
    output = Path(project_root).resolve() / "image" / build_type
    if target != "default":
        output /= target
    if output.resolve() != output:
        raise ArtifactError(f"Linked image directory is not allowed: {output}")
    return output


def package_state(project_root, target, build_type):
    return Path(project_root) / "build" / "packaging" / build_type / target / "state.json"


def find_artifact(project_root, target, build_type):
    path = image_directory(project_root, target, build_type) / "manifest.json"
    if not path.is_file() or path.is_symlink():
        raise ArtifactError(f"No firmware package at {path}. Run make-img for {target} {build_type}.")
    manifest = _read_json(path)
    if (not isinstance(manifest, dict) or manifest.get("target") != target
            or manifest.get("build_type") != build_type):
        raise ArtifactError("Current firmware manifest does not match the selected package.", "ARTIFACT_MISMATCH")
    return path


def _git_source(project_root):
    def git(*args):
        try:
            return subprocess.run(["git", "-C", str(project_root), *args], capture_output=True, text=True)
        except FileNotFoundError:
            return None
    root = git("rev-parse", "--show-toplevel")
    if not root or root.returncode or Path(root.stdout.strip()).resolve() != project_root:
        return {"git_commit": None, "dirty": True}
    revision = git("rev-parse", "--verify", "HEAD")
    status = git("status", "--porcelain")
    return {
        "git_commit": revision.stdout.strip() if revision and revision.returncode == 0 else None,
        "dirty": bool(not status or status.returncode or status.stdout.strip()),
    }


def _atomic_json(destination, data):
    with TemporaryDirectory(prefix=".fly-state-", dir=destination.parent) as temp:
        pending = Path(temp) / "state.json"
        pending.write_bytes(_canonical_json(data) + b"\n")
        pending.replace(destination)


def _snapshot(parts, symbols):
    result = {}
    for part in parts:
        name = part.bin_name
        raw = Path(part.file_path).read_bytes()
        if name not in symbols:
            result[name] = (raw, None, None, None)
            continue
        elf_path, debug_path = symbols[name]
        elf = Path(elf_path).read_bytes()
        debug = Path(debug_path).read_bytes() if debug_path else None
        result[name] = (raw, elf, Path(debug_path).name if debug_path else None, debug)
    return result


def _objcopy_version(tool):
    if not tool:
        raise ArtifactError("Specify the toolchain objcopy when archiving ELF symbols", "TOOL_MISSING")
    try:
        result = subprocess.run([tool, "--version"], check=True, capture_output=True, text=True)
        version, *_ = result.stdout.splitlines()
        return version
    except (OSError, subprocess.CalledProcessError, ValueError) as error:
        raise ArtifactError(f"Unable to read objcopy version from {tool}: {error}") from error


def _write_symbols(package, name, snapshot, part, objcopy_tool, objcopy_version):
    raw, content, debug_name, debug = snapshot
    if content is None:
        return
    relative = Path("symbols")
    target = package / relative
    target.mkdir(exist_ok=True)
    elf_path = relative / f"{name}.elf"
    (package / elf_path).write_bytes(content)
    debug_file = None
    if debug is not None:
        debug_path = relative / f"{name}.debug"
        (package / debug_path).write_bytes(debug)
        debug_file = _record(debug_path, debug)

    try:
        payload, address = _symbol_input(part, raw)
        elf = ElfImage(content)
        lma = elf.verify_binary(payload, address, part["capacity"])
        elf.verify_debug_file(debug_name, debug)
        with TemporaryDirectory(prefix=".fly-objcopy-", dir=package.parent) as temp:
            # 先验证原始配对，再只改发布副本的调试文件引用。归档校验会复核新名称与 CRC。
            if debug is not None and debug_name != debug_path.name:
                source = Path(temp) / "source.elf"
                (package / elf_path).rename(source)
                subprocess.run([objcopy_tool, "--remove-section=.gnu_debuglink",
                                f"--add-gnu-debuglink={package / debug_path}", str(source), str(package / elf_path)],
                               check=True, capture_output=True)
                content = (package / elf_path).read_bytes()
            export = Path(temp) / "raw.bin"
            command = [objcopy_tool, *OBJCOPY_ARGS, str(package / elf_path), str(export)]
            subprocess.run(command, check=True, capture_output=True, text=True)
            if export.read_bytes() != payload:
                raise ValueError("raw BIN differs from objcopy export")
    except (ValueError, subprocess.CalledProcessError) as error:
        code = getattr(error, "code", "ARTIFACT_MISMATCH")
        raise ArtifactError(f"Partition {name}: {error}", code, partition=name) from error
    part["symbols"] = {"elf": _record(elf_path, content), "debug_file": debug_file}
    part["objcopy"] = {"rule_version": OBJCOPY_RULE_VERSION, "tool_version": objcopy_version,
                       "args": list(OBJCOPY_ARGS), "load_address": hex(lma)}


class _ZipMember(NamedTuple):
    path: Path
    size: int
    digest: str


def read_verified_manifest_bytes(manifest_path, manifest, *, include_files=True):
    """Check the source bytes before exporting the full or partition-only manifest."""
    try:
        content = manifest_path.read_bytes()
        recorded = json.loads(content.decode("utf-8"), object_pairs_hook=_strict_object)
        unchanged = _canonical_json(recorded) == _canonical_json(manifest)
    except (OSError, ValueError) as error:
        raise ArtifactError(f"Cannot read manifest for ZIP publication: {error}") from error
    if not unchanged:
        raise ArtifactError("Manifest changed before ZIP publication", "ARTIFACT_MISMATCH")
    if not include_files and "files" in recorded:
        # 离线烧录包只携带分区及符号，清单须与实际成员一致。
        del recorded["files"]
        recorded["artifact_id"] = _artifact_id(recorded)
        return _manifest_bytes(recorded)
    return content


def _zip_members(manifest_path, manifest):
    content = read_verified_manifest_bytes(manifest_path, manifest)
    files = {"manifest.json": _ZipMember(manifest_path, len(content), _digest(content))}
    records = list(manifest.get("files", ()))
    for part in manifest["partitions"]:
        records.append(part["bin"])
        if part["symbols"]:
            records.append(part["symbols"]["elf"])
            if part["symbols"]["debug_file"]:
                records.append(part["symbols"]["debug_file"])
    for record in records:
        path = manifest_file(manifest_path, record)
        files[record["path"]] = _ZipMember(path, record["size"], record["sha256"])
    return files


def _matches_zip_member(archive, name, member):
    if archive.getinfo(name).file_size != member.size:
        return False
    content = archive.read(name)
    return _digest(content) == member.digest and content == member.path.read_bytes()


def _checked_zip_digest(archive, files, expected=None):
    try:
        if archive.is_symlink() or not archive.is_file():
            return None
        with archive.open("rb") as stream:
            checksum = sha256()
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                checksum.update(block)
            digest = checksum.hexdigest()
            if expected is not None and digest != expected:
                return None
            with ZipFile(stream) as zipped:
                if sorted(zipped.namelist()) == sorted(files) and all(
                        _matches_zip_member(zipped, name, member) for name, member in files.items()):
                    return digest
    except (OSError, BadZipFile, ZipDataError, RuntimeError, EOFError, ValueError):
        pass
    return None


def _find_payload_zip(manifest_path, manifest, files, expected=None):
    directory = manifest_path.parent
    by_name = {}
    for path in directory.iterdir():
        by_name.setdefault(path.name.rstrip(" .").casefold(), []).append(path)
    for name in zip_name_candidates(manifest, "firmware"):
        candidates = by_name.get(name.casefold(), ())
        if len(candidates) == 1 and _checked_zip_digest(candidates[0], files, expected):
            return candidates[0]
    return None


def find_payload_zip(manifest_path, manifest):
    """Locate a matching published ZIP for an already validated manifest."""
    try:
        manifest_path = Path(manifest_path).resolve(strict=True)
        files = _zip_members(manifest_path, manifest)
        return _find_payload_zip(manifest_path, manifest, files)
    except (OSError, RuntimeError, ValueError):
        return None


def _matches_output(output, archived, requested, snapshot, objcopy, tool_version):
    # Verify the current writer under the old timestamp before reusing an
    # archive with a different implementation key.
    candidate = dict(requested, created_at=archived["created_at"],
                     partitions=[dict(part) for part in requested["partitions"]])
    with TemporaryDirectory(prefix=".fly-compare-", dir=output) as temp:
        _stage_payload(Path(temp) / "payload", candidate, snapshot, objcopy, tool_version)
    return candidate["artifact_id"] == archived["artifact_id"]


def _cache_lookup(output, state_path, key, requested, snapshot, objcopy, tool_version):
    manifest_path = output / "manifest.json"
    if manifest_path.is_symlink():
        raise ArtifactError(f"Linked manifest is not allowed: {manifest_path}")
    try:
        manifest = load_artifact(manifest_path, chip=requested["chip"], target=requested["target"],
                                 build_type=requested["build_type"])
        files = _zip_members(manifest_path, manifest)
    except ArtifactError:
        return None
    identity = manifest["artifact_id"]
    try:
        state = _read_json(state_path)
        _keys(state, "artifact_id key zip_sha256", "package cache")
    except ArtifactError:
        state = {}
    hit = state.get("artifact_id") == identity and state.get("key") == key
    if not hit and not _matches_output(output, manifest, requested, snapshot, objcopy, tool_version):
        return None
    if files["manifest.json"].digest != _digest(_manifest_bytes(manifest)):
        # 仅排版变化时复用原时间戳和工件标识，按正常发布流程同步目录和 ZIP。
        current = dict(requested, created_at=manifest["created_at"])
        return _package(output, current, snapshot, objcopy, tool_version, key, state_path)
    archive = _find_payload_zip(manifest_path, manifest, files, state.get("zip_sha256")) if hit else None
    if archive is None:
        archive, _ = _publish_zip(output, manifest, files, key, state_path)
    return manifest_path, identity, archive


def create_payload(project_root, *, target, build_type, chip, firmware_name,
                   firmware_parts, symbols=None, external_symbols=None, image_metadata=None, objcopy=None, receipt=None,
                   files=()):
    """Package final binaries and paired symbols, then publish one artifact atomically."""
    project_root = Path(project_root).resolve(strict=True)
    for value, field in ((target, "target"), (build_type, "build type"), (chip, "chip")):
        _string(value, field, _NAME)
    _validate_firmware_name(firmware_name)
    image_metadata = image_metadata or {}
    for name, (image_format, _) in image_metadata.items():
        if image_format != _SIGNED_FORMAT:
            raise ArtifactError(f"Partition {name}: unsupported image format {image_format!r}")
    parts = parse_firmware_parts(firmware_parts, signed_partitions=image_metadata)
    if not parts:
        raise ArtifactError("Expected at least one firmware partition")
    symbols = symbols or {}
    external_symbols = external_symbols or {}
    if symbols.keys() & external_symbols.keys():
        raise ArtifactError("A partition cannot declare both built and external symbols")
    if image_metadata.keys() - symbols.keys():
        raise ArtifactError("Signed partitions require matching project symbols")
    all_symbols = {**symbols, **external_symbols}
    if all_symbols.keys() - {part.bin_name for part in parts}:
        raise ArtifactError("Symbol declaration refers to an unknown partition")
    manifest = {
        "schema_version": SCHEMA_VERSION, "chip": chip,
        "target": target, "build_type": build_type, "firmware_name": firmware_name,
        "source": _git_source(project_root), "partitions": [],
    }
    for part in parts:
        text = part.start_addr
        address = int(text, 16 if text.lower().startswith("0x") else 10)
        record = {
            "name": part.bin_name, "version": part.bin_version_str,
            "address": hex(address), "capacity": part.capacity, "bin": None,
            "origin": "built" if part.bin_name in symbols else "external",
            "symbols": None, "objcopy": None,
        }
        if part.bin_name in image_metadata:
            image_format, metadata = image_metadata[part.bin_name]
            record[image_format] = _read_json(metadata)
        manifest["partitions"].append(record)
    manifest["partitions"].sort(key=lambda part: part["name"])
    _validate_ranges(manifest["partitions"], _project_storage(project_root, manifest["partitions"]))
    binaries = _snapshot(parts, all_symbols)
    attachments = {}
    for source in map(Path, files):
        if not source.is_file():
            raise ArtifactError(f"Missing attachment file: {source}")
        if source.name in attachments:
            raise ArtifactError(f"Duplicate attachment name: {source.name}")
        attachments[source.name] = source.read_bytes()
    if attachments:
        manifest["files"] = [_record(Path(name), attachments[name]) for name in sorted(attachments)]
        _attachment_names(manifest)
    tool_version = _objcopy_version(objcopy) if all_symbols else None

    def snapshot_identity(entry):
        raw, elf, debug_name, debug = entry
        return [_digest(raw), _digest(elf) if elf is not None else None,
                debug_name, _digest(debug) if debug is not None else None]

    sources = ("firmware_payload.py", "firmware_elf.py")
    implementation = [_digest(Path(__file__).with_name(source).read_bytes()) for source in sources]
    key = _digest(_canonical_json([manifest, {part: snapshot_identity(entry) for part, entry in binaries.items()},
                                   tool_version, OBJCOPY_ARGS, implementation]))

    snapshot = (binaries, attachments)
    output = image_directory(project_root, target, build_type)
    state = package_state(project_root, target, build_type)
    with file_lock(state.with_name(".publish.lock")):
        output.mkdir(parents=True, exist_ok=True)
        cached = _cache_lookup(output, state, key, manifest, snapshot, objcopy, tool_version)
        if cached:
            path, identity, archive = cached
        else:
            manifest["created_at"] = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
            path, identity, archive = _package(output, manifest, snapshot, objcopy, tool_version, key, state)
        if receipt is not None:
            _atomic_json(receipt, {"artifact_id": identity, "reused": cached is not None, "archive_path": str(archive)})
        return {"artifact_id": identity, "manifest_path": str(path)}


def _stage_payload(package, manifest, snapshot, objcopy, tool_version):
    package.mkdir()
    binaries, attachments = snapshot
    for name, content in attachments.items():
        (package / name).write_bytes(content)
    for part in manifest["partitions"]:
        name = part["name"]
        raw = binaries[name][0]
        if len(raw) > part["capacity"]:
            raise _capacity_failed(name, len(raw), part["capacity"])
        binary = package / _bin_name(part)
        binary.write_bytes(raw)
        part["bin"] = _record(Path(binary.name), raw)
        _write_symbols(package, name, binaries[name], part, objcopy, tool_version)
    identity = manifest["artifact_id"] = _artifact_id(manifest)
    manifest_path = package / "manifest.json"
    manifest_path.write_bytes(_manifest_bytes(manifest))
    load_artifact(manifest_path, artifact_id=identity)
    return identity


def _package(output, manifest, snapshot, objcopy, tool_version, key, state_path):
    with TemporaryDirectory(prefix=".fly-payload-", dir=output) as temp:
        package = Path(temp) / "payload"
        identity = _stage_payload(package, manifest, snapshot, objcopy, tool_version)
        current = output / "manifest.json"
        previous = Path(temp) / "previous"
        previous.mkdir()
        # 只替换发布文件，保留同级的历史 ZIP 和其他包。先撤下旧清单，最后发布新清单。
        entries = [entry for entry in package.iterdir() if entry.name != current.name]
        names = {entry.name for entry in entries}
        old_files = set()
        if current.is_file():
            try:
                old = _read_json(current)
                if old["artifact_id"] == _artifact_id(old):
                    names.update(_bin_name(part) for part in old["partitions"] if _NAME.fullmatch(part["name"]))
                    if any(part.get("symbols") for part in old["partitions"]):
                        names.add("symbols")
                    old_files.update(_attachment_names(old))
                    # 取消发布时只清理仍与旧清单一致的附件，保留用户替换的文件。
                    for record in old.get("files", ()):
                        if record["path"] not in names:
                            try:
                                _read_file(current, record, "previous attachment", set())
                            except ArtifactError:
                                continue
                            names.add(record["path"])
            except (ArtifactError, KeyError, TypeError):
                pass
        for name in _attachment_names(manifest):
            if name not in old_files and (output / name).exists():
                raise ArtifactError(f"Attachment would overwrite an existing file: {name}")
        # 归档和缓存均成功后才切换当前文件，避免烧录端拿到发布失败的版本。
        files = _zip_members(package / current.name, manifest)
        archive, created = _publish_zip(output, manifest, files, key, state_path)
        moved = []
        try:
            for name in [current.name, *sorted(names)]:
                source = output / name
                if source.is_symlink() or (source.is_dir() and name != "symbols"):
                    raise ArtifactError(f"Unexpected entry in firmware output: {source}")
                if source.exists():
                    source.rename(previous / name)
            for entry in [*entries, package / current.name]:
                destination = output / entry.name
                entry.rename(destination)
                moved.append(destination)
        except BaseException:
            for entry in reversed(moved):
                entry.rename(package / entry.name)
            for entry in sorted(previous.iterdir(), key=lambda item: item.name == current.name):
                entry.rename(output / entry.name)
            if created:
                archive.unlink()
            raise
        return current, identity, archive


def _publish_zip(output, manifest, files, key, state_path):
    # Preserve occupied names, even if a damaged ZIP has the same short ID.
    matching = {}

    def matches(path):
        digest = _checked_zip_digest(path, files)
        if digest is not None:
            matching[path] = digest
        return digest is not None

    destination = select_zip_path(output, manifest, "firmware", matches=matches)
    if destination.name.casefold() in {name.casefold() for name in files}:
        raise ArtifactError(f"Attachment conflicts with firmware ZIP: {destination.name}")
    identity = manifest["artifact_id"]
    digest = matching.get(destination)
    if digest is not None:
        _atomic_json(state_path, {"key": key, "artifact_id": identity, "zip_sha256": digest})
        return destination, False

    with TemporaryDirectory(prefix=".fly-zip-", dir=output) as temp:
        staged = Path(temp) / "payload.zip"
        with ZipFile(staged, "w", compression=ZIP_DEFLATED, strict_timestamps=False) as archive:
            for name, member in sorted(files.items()):
                archive.write(member.path, name)
        digest = _checked_zip_digest(staged, files)
        if digest is None:
            raise ArtifactError("Staged firmware ZIP does not match the validated archive")
        publish_new_zip(staged, destination)
        try:
            _atomic_json(state_path, {"key": key, "artifact_id": identity, "zip_sha256": digest})
        except BaseException:
            destination.unlink()
            raise
    return destination, True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("project-root", "target", "build-type", "chip", "firmware-name"):
        parser.add_argument("--" + option, required=True)
    parser.add_argument("--firmware-parts", nargs="+", required=True)
    parser.add_argument("--symbols", nargs=3, action="append", default=[], metavar=("NAME", "ELF", "DEBUG"))
    parser.add_argument("--external-symbols", nargs=3, action="append", default=[], metavar=("NAME", "ELF", "DEBUG"))
    parser.add_argument("--image-metadata", nargs=3, action="append", default=[], metavar=("NAME", "FORMAT", "METADATA"))
    parser.add_argument("--file", dest="files", action="append", default=[])
    parser.add_argument("--objcopy")
    options = vars(parser.parse_args())
    try:
        for field in ("symbols", "external_symbols"):
            pairs = options[field]
            symbols = {name: (elf, debug if debug != "-" else None) for name, elf, debug in pairs}
            if len(symbols) != len(pairs):
                raise ArtifactError("Repeated symbols declaration")
            options[field] = symbols
        entries = options["image_metadata"]
        options["image_metadata"] = {name: (fmt, path) for name, fmt, path in entries}
        if len(options["image_metadata"]) != len(entries):
            raise ArtifactError("Repeated image metadata declaration")
        receipt = os.environ.get(PACKAGE_RECEIPT)
        print(json.dumps(create_payload(**options, receipt=Path(receipt) if receipt else None)))
    except (OSError, ValueError) as error:
        parser.exit(1, f"{getattr(error, 'code', 'ARTIFACT_INVALID')}: {error}\n")


if __name__ == "__main__":
    main()
