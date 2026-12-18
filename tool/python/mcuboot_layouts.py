"""SDK-owned board profiles for MCUboot image verification and programming."""

import json
from pathlib import Path


_BOARDS = Path(__file__).resolve().parents[2] / "templates/boards"


def layout_profiles():
    """Index trusted board profiles. Archives cannot supply paths or override an ID."""
    profiles = {}
    for path in sorted(_BOARDS.glob("*/mcuboot/layout.json")):
        profile = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(profile, dict) or not isinstance(profile.get("id"), str) or not profile["id"]:
            raise ValueError(f"Invalid MCUboot layout ID in {path}")
        if profile.get("tlv_format") != "geometry-v1":
            raise ValueError(f"Invalid MCUboot tlv_format in {path}, expected geometry-v1")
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
