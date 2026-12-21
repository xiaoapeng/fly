"""Portable names for ZIP exports of an immutable firmware archive."""

from datetime import datetime
import errno
from hashlib import sha256
import os
import re
import sys


ZIP_NAME_LIMIT = 200
_ID_LENGTHS = range(8, 65, 4)
_COMPONENT_LIMITS = (32, 20, 28, 68)
_ID = re.compile(r"[0-9a-f]{64}")
_PURPOSE = re.compile(r"[a-z][a-z0-9-]{0,15}")
_WINDOWS_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", re.IGNORECASE)


def _component(value, limit, *, allow_plus=False):
    pattern = r"[^A-Za-z0-9._+-]+" if allow_plus else r"[^A-Za-z0-9._-]+"
    clean = re.sub(pattern, "-", value).strip("._-") or "item"
    if _WINDOWS_DEVICE.match(clean):
        clean = "item-" + clean
    if clean == value and len(clean) <= limit:
        return clean
    suffix = sha256(value.encode("utf-8")).hexdigest()[:8]
    if limit <= len(suffix) + 1:
        return suffix[:limit]
    prefix = clean[:limit - len(suffix) - 1].rstrip("._-")
    return f"{prefix}-{suffix}"


def zip_name_candidates(manifest, purpose, *, export_id=None):
    """Yield names with increasingly specific IDs after a prefix collision."""
    artifact_id = manifest["artifact_id"]
    identities = (artifact_id,) if export_id is None else (artifact_id, export_id)
    if not _PURPOSE.fullmatch(purpose) or not all(_ID.fullmatch(identity) for identity in identities):
        raise ValueError("Invalid purpose or identity for a firmware ZIP")
    versions = "_".join(f"{part['name']}-{part['version']}"
                        for part in sorted(manifest["partitions"], key=lambda part: part["name"]))
    allow_plus = "+" in versions
    fields = (manifest["firmware_name"], manifest["build_type"], manifest["target"], versions)
    # 缓存命中和离线导出都沿用清单的创建时间，只在命名时转换为本地时间。
    created = datetime.fromisoformat(manifest["created_at"].replace("Z", "+00:00"))
    stamp = created.astimezone().strftime("%Y%m%d-%H%M%S")
    for width in _ID_LENGTHS:
        suffixes = [artifact_id[:width]] if width == 8 else [identity[:width] for identity in identities]
        suffixes.insert(0, stamp)
        # Reserve separators, the extension, the timestamp and the variable identity suffixes.
        budget = ZIP_NAME_LIMIT - len(purpose) - sum(map(len, suffixes)) - len(fields) - len(suffixes) - 4
        tokens = [_component(field, limit, allow_plus=allow_plus) for field, limit in zip(fields, _COMPONENT_LIMITS)]
        if sum(map(len, tokens)) > budget:
            tokens = [_component(field, min(limit, budget // len(fields)), allow_plus=allow_plus)
                      for field, limit in zip(fields, _COMPONENT_LIMITS)]
        firmware, build_type, target, partitions = tokens
        package = [] if manifest["target"] == "default" else [target]
        yield "_".join([firmware, build_type, *package, partitions, *suffixes, purpose]) + ".zip"


def select_zip_path(directory, manifest, purpose, *, export_id=None, matches=None):
    """Find a reusable ZIP or a free name. Call under the destination's lock."""
    occupied = {}
    for path in directory.iterdir():
        occupied.setdefault(path.name.rstrip(" .").casefold(), []).append(path)
    free = None
    for name in zip_name_candidates(manifest, purpose, export_id=export_id):
        existing = occupied.get(name.casefold(), ())
        if not existing:
            if free is None:
                free = directory / name
        elif len(existing) == 1 and matches is not None:
            path, = existing
            if not path.is_symlink() and path.is_file() and matches(path):
                return path
    if free is not None:
        return free
    raise FileExistsError(f"No unused firmware ZIP name in {directory}")


def _exclusive_rename_unavailable(destination):
    return OSError(errno.ENOTSUP, "Atomic ZIP publication is unsupported on this filesystem or platform",
                   destination)


def _rename_zip_exclusive(staged, destination):
    if sys.platform not in ("darwin", "linux"):
        raise _exclusive_rename_unavailable(destination)
    try:
        import ctypes
    except ImportError as error:
        raise _exclusive_rename_unavailable(destination) from error

    libc = ctypes.CDLL(None, use_errno=True)
    source = os.fsencode(staged)
    target = os.fsencode(destination)
    if sys.platform == "darwin":
        rename = getattr(libc, "renamex_np", None)
        argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
        args = (source, target, 0x4)  # RENAME_EXCL
    else:
        rename = getattr(libc, "renameat2", None)
        argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
        args = (-100, source, -100, target, 1)  # AT_FDCWD and RENAME_NOREPLACE
    if rename is None:
        raise _exclusive_rename_unavailable(destination)

    rename.argtypes = argtypes
    rename.restype = ctypes.c_int
    if rename(*args) != 0:
        code = ctypes.get_errno()
        if code in (errno.EINVAL, errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP):
            raise _exclusive_rename_unavailable(destination)
        raise OSError(code, os.strerror(code), destination)


def publish_new_zip(staged, destination):
    """Publish a complete ZIP without replacing an existing file."""
    if os.name == "nt":
        # Windows rename refuses to replace an existing destination.
        staged.rename(destination)
        return

    try:
        os.link(staged, destination)
    except OSError as error:
        if error.errno not in (errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EPERM, errno.EXDEV):
            raise
        _rename_zip_exclusive(staged, destination)
