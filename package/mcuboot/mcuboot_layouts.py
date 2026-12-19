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


def offset_layout(profile, boot, slot, *, storage_start=None):
    """Resolve the offset pair within the board's Core 0 window, in bytes."""
    sector = profile["trailer_size"]  # The offset port reserves one erase sector per trailer.
    primary = profile["boot_address"] + boot
    limit = profile["primary_limit"] - primary
    if storage_start is not None:
        limit = min(limit, storage_start - profile["secondary_address"] - sector)
    if slot is None:
        slot = limit
    if boot <= 0 or boot % sector:
        raise ValueError(f"boot must be a positive multiple of {sector // 1024} KiB")
    if type(slot) is not int or slot <= sector or slot % sector or slot > limit:
        raise ValueError(f"slot must be a multiple of {sector // 1024} KiB larger than one sector, "
                         f"maximum {max(0, limit) // 1024} KiB with this boot and storage")
    # The signed TLV already includes slot size. Bind a relocated primary separately.
    identifier = profile["id"]
    if boot != profile["boot_capacity"]:
        identifier += f":boot-{boot // 1024}"
    return dict(profile, id=identifier, boot_capacity=boot, primary_address=primary, slot_size=slot)


def resolve_offset(profile, flash, banks, edges, storage_start, boot, slot):
    """The FRDM offset port needs matching erase units and a separate exchange sector."""
    sector = profile["trailer_size"]
    base, second = profile["boot_address"], profile["secondary_address"]
    if (banks != [base, second, second + (second - base)] or profile["primary_limit"] != second
            or flash["write_size"] != profile["align"] or int(flash["erased_value"], 0) != 255
            or edges != set(range(base, banks[-1] + 1, sector))):
        raise ValueError("offset swap requires matching banks and uniform erase sectors")
    boot = profile["boot_capacity"] if boot is None else boot
    layout = offset_layout(profile, boot, slot, storage_start=storage_start)
    primary, slot = layout["primary_address"], layout["slot_size"]
    candidate = second + sector
    return layout, [
        ("BOOT", base, primary), ("APP", primary, primary + slot),
        ("Free", primary + slot, second), ("Swap", second, candidate),
        ("OTA", candidate, candidate + slot), ("Free", candidate + slot, storage_start)]


def layout_profile(layout_id, slot_size=None):
    """Reconstruct only board-approved placements from the signed ID and slot size."""
    if not isinstance(layout_id, str):
        return None
    profiles = layout_profiles()
    profile = profiles.get(layout_id)
    if profile is not None:
        if "primary_limit" not in profile:
            return profile
        return offset_layout(profile, profile["boot_capacity"], slot_size)

    base, _, kib = layout_id.rpartition(":boot-")
    if base not in profiles or "primary_limit" not in profiles[base]:
        return None
    if not kib.isdecimal() or len(kib) > 8:
        raise ValueError("Invalid MCUboot BOOT capacity")
    result = offset_layout(profiles[base], int(kib) * 1024, slot_size)
    if result["id"] != layout_id:
        raise ValueError("Invalid MCUboot layout ID")
    return result
