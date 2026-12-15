"""SDK-owned board profiles for MCUboot image verification and programming."""

import json
from pathlib import Path


_BOARDS = Path(__file__).resolve().parents[2] / "templates/boards"


_FORMATS = {"layout.json": "geometry-v1", "legacy-layout.json": "legacy-id"}


def layout_profiles():
    """Index trusted board profiles. Archives cannot supply paths or override an ID."""
    profiles = {}
    paths = (path for name in _FORMATS for path in _BOARDS.glob(f"*/mcuboot/{name}"))
    for path in sorted(paths):
        profile = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(profile, dict) or not isinstance(profile.get("id"), str) or not profile["id"]:
            raise ValueError(f"Invalid MCUboot layout ID in {path}")
        if profile.get("tlv_format") != _FORMATS[path.name]:
            raise ValueError(f"Invalid MCUboot tlv_format in {path}, expected {_FORMATS[path.name]}")
        layout_id = profile["id"]
        if layout_id in profiles:
            raise ValueError(f"Duplicate MCUboot layout ID {layout_id} in {path}")
        profiles[layout_id] = profile
    return profiles


def layout_profile(layout_id):
    """Return the registered board profile, or None for an unregistered layout."""
    if not isinstance(layout_id, str):
        return None
    return layout_profiles().get(layout_id)
