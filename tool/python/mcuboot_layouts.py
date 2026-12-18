"""SDK-owned board profiles for MCUboot image verification and programming."""

import argparse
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


def _partitions(profile, boot, slot):
    """Resolve the offset pair within the board's Core 0 window, in bytes."""
    sector = profile["trailer_size"]  # The offset port reserves one erase sector per trailer.
    primary = profile["boot_address"] + boot
    if slot is None:
        slot = profile["slot_size"] if boot == profile["boot_capacity"] else profile["primary_limit"] - primary
    if (type(slot) is not int or boot <= 0 or slot <= sector or boot % sector or slot % sector
            or primary + slot > profile["primary_limit"]):
        raise ValueError(f"APP_MCUBOOT_BOOT_KIB and APP_MCUBOOT_SLOT_KIB must be positive multiples "
                         f"of {sector // 1024} KiB, leave room for the trailer and fit in Core 0 "
                         f"({profile['primary_limit'] // 1024} KiB)")
    # The signed TLV already includes slot size. Bind a relocated primary separately.
    identifier = profile["id"]
    if boot != profile["boot_capacity"]:
        identifier += f":boot-{boot // 1024}"
    return dict(profile, id=identifier, boot_capacity=boot, primary_address=primary, slot_size=slot)


def layout_profile(layout_id, slot_size=None):
    """Reconstruct only board-approved placements from the signed ID and slot size."""
    if not isinstance(layout_id, str):
        return None
    profiles = layout_profiles()
    profile = profiles.get(layout_id)
    if profile is not None:
        if "primary_limit" not in profile:
            return profile
        return _partitions(profile, profile["boot_capacity"], slot_size)

    base, _, kib = layout_id.rpartition(":boot-")
    if base not in profiles or "primary_limit" not in profiles[base]:
        return None
    if not kib.isdecimal() or len(kib) > 8:
        raise ValueError("Invalid MCUboot BOOT capacity")
    result = _partitions(profiles[base], int(kib) * 1024, slot_size)
    if result["id"] != layout_id:
        raise ValueError("Invalid MCUboot layout ID")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("--BOOT", type=int)
    parser.add_argument("--SLOT", type=int)
    args = parser.parse_args()
    defaults = json.loads(args.profile.read_text(encoding="utf-8"))
    boot = defaults["boot_capacity"] if args.BOOT is None else args.BOOT * 1024
    slot = None if args.SLOT is None else args.SLOT * 1024
    try:
        print(json.dumps(_partitions(defaults, boot, slot), indent=2))
    except ValueError as error:
        parser.error(str(error))
