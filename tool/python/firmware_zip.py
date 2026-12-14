"""Portable names for ZIP exports of an immutable firmware archive."""

import errno
from hashlib import sha256
import os
import re


ZIP_NAME_LIMIT = 200
_ID_LENGTHS = range(12, 65, 4)
_COMPONENT_LIMITS = (32, 20, 28, 68)
_ID = re.compile(r"[0-9a-f]{64}")
_PURPOSE = re.compile(r"[a-z][a-z0-9-]{0,15}")
_WINDOWS_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", re.IGNORECASE)


def _component(value, limit):
    clean = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip("._-") or "item"
    if _WINDOWS_DEVICE.match(clean):
        clean = "item-" + clean
    if clean == value and len(clean) <= limit:
        return clean
    suffix = sha256(value.encode("utf-8")).hexdigest()[:8]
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
    fields = (manifest["firmware_name"], manifest["build_type"], manifest["target"], versions)
    for width in _ID_LENGTHS:
        suffixes = [identity[:width] for identity in identities]
        # Reserve separators, the extension and the variable identity suffixes.
        budget = ZIP_NAME_LIMIT - len(purpose) - sum(map(len, suffixes)) - len(fields) - len(suffixes) - 4
        tokens = [_component(field, limit) for field, limit in zip(fields, _COMPONENT_LIMITS)]
        if sum(map(len, tokens)) > budget:
            tokens = [_component(field, min(limit, budget // len(fields)))
                      for field, limit in zip(fields, _COMPONENT_LIMITS)]
        firmware, build_type, target, partitions = tokens
        yield "_".join([firmware, purpose, build_type, target, partitions, *suffixes]) + ".zip"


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


def publish_new_zip(staged, destination):
    """Publish a complete ZIP under the destination's lock."""
    if os.name != "nt":
        try:
            os.link(staged, destination)
            return
        except OSError as error:
            if error.errno not in (errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EPERM, errno.EXDEV):
                raise
    # Windows rename is non-replacing. On POSIX file systems without hard
    # links, the publisher's lock serializes selection and this rename.
    if os.path.lexists(destination):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), destination)
    staged.rename(destination)
