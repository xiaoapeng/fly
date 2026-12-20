"""MCUboot release checks shared by packaging, online programming and offline export."""

from pathlib import Path
import runpy

from firmware_parts import BOOT_UNAVAILABLE

layout_profile = runpy.run_path(str(Path(__file__).with_name("mcuboot_layouts.py")))["layout_profile"]


def check_project_layout(metadata, layout):
    """旧签名的主槽即便能放下，交换时仍可能擦到新划出的存储区。"""
    if (not isinstance(metadata, dict) or metadata.get("layout") != layout["id"]
            or metadata.get("slot_size") != layout["slot_size"]):
        raise ValueError("Signed MCUboot layout differs from partitions.json")


def symbol_input(part, binary):
    """Verify the signed image before matching the unwrapped payload to its ELF."""
    address = int(part["address"], 16)
    verifier = Path(__file__).with_name("mcuboot_image.py")
    metadata = part["mcuboot"]
    profile = layout_profile(metadata.get("layout"), metadata.get("slot_size")) if isinstance(metadata, dict) else None
    payload = runpy.run_path(str(verifier))["verify_image"](binary, metadata, layout_profile=profile)
    if part["version"] != "v" + metadata["version"] or part["capacity"] != metadata["slot_size"]:
        raise ValueError("MCUboot version or slot capacity differs from partition")
    if address % metadata["align"]:
        raise ValueError("MCUboot slot address is not aligned")
    return payload, address + metadata["header_size"]


def boot_requirement(manifest):
    """Return the installed BOOT range and digest required by a signed APP-only package."""
    parts = {part["name"]: part for part in manifest["partitions"]}
    signed = [part["name"] for part in manifest["partitions"] if "mcuboot" in part]
    if signed != ["APP"]:
        raise ValueError("MCUboot requires one signed APP partition")
    app = parts["APP"]
    meta = app["mcuboot"]
    if "boot_sha256" not in meta:
        return None if "BOOT" in parts else BOOT_UNAVAILABLE
    if set(parts) not in ({"APP"}, {"BOOT", "APP"}) or len(parts) != len(manifest["partitions"]):
        raise ValueError("MCUboot permits only APP or BOOT + APP")

    layout = layout_profile(meta["layout"], meta.get("slot_size"))
    size, digest = meta["boot_size"], meta["boot_sha256"]
    if layout and (layout["chip"] != manifest["chip"] or not 0 < size <= layout["boot_capacity"]
                   or int(app["address"], 16) != layout["primary_address"]
                   or app["bin"]["size"] > layout["slot_size"] - layout["trailer_size"]):
        raise ValueError("Incompatible MCUboot layout")
    if "BOOT" in parts:
        boot = parts["BOOT"]
        if ((layout and int(boot["address"], 16) != layout["boot_address"])
                or boot["bin"]["sha256"] != digest or boot["bin"]["size"] != size):
            raise ValueError("MCUboot APP requires a different BOOT binary")
        return None
    if not layout:
        return BOOT_UNAVAILABLE
    return layout["boot_address"], size, digest
