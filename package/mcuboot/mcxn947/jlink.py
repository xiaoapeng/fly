"""FRDM-MCXN947 Core 0 MCUboot programming rules for J-Link."""

import hashlib
import json
import re
from pathlib import Path

from provider_runtime import ProviderError


LAYOUT = json.loads(Path(__file__).with_name("legacy-layout.json").read_text(encoding="utf-8"))


def guard(manifest):
    parts = {p["name"]: p for p in manifest["partitions"]}
    app = parts.get("APP", {})
    meta = app.get("mcuboot", {})
    bound = [p["name"] for p in manifest["partitions"] if "boot_sha256" in p.get("mcuboot", {})]
    if bound and (bound != ["APP"] or set(parts) not in ({"APP"}, {"BOOT", "APP"})
                  or len(parts) != len(manifest["partitions"])):
        raise ProviderError("ARTIFACT_INVALID", "MCXN947 MCUboot permits only APP or BOOT + APP")
    if not bound:
        if any("mcuboot" in p for p in parts.values()):
            return "0 -" if "BOOT" in parts and int(parts["BOOT"]["address"], 16) == LAYOUT["boot_address"] else "0 legacy"
        # A raw APP can also overwrite a live swap or rollback.
        return "0 native" if app.get("address") == f'{LAYOUT["boot_address"]:#x}' and "BOOT" not in parts else "0 -"
    size, digest = meta["boot_size"], meta["boot_sha256"]
    if (meta.get("layout") != LAYOUT["id"] or not 0 < size <= LAYOUT["boot_capacity"]
            or not re.fullmatch("[a-f0-9]{64}", digest)
            or int(app["address"], 16) != LAYOUT["primary_address"]
            or app["bin"]["size"] > LAYOUT["slot_size"] - LAYOUT["trailer_size"]):
        raise ProviderError("ARTIFACT_INVALID", "Incompatible MCXN947 MCUboot layout")
    if "BOOT" in parts:
        boot = parts["BOOT"]
        if (int(boot["address"], 16) != LAYOUT["boot_address"]
                or boot["bin"]["sha256"] != digest or boot["bin"]["size"] != size):
            raise ProviderError("ARTIFACT_INVALID", "MCUboot APP requires a different BOOT binary")
        return "0 offset-v1"
    return f"{size} {digest}"


def _state_reads():
    sector_size = LAYOUT["trailer_size"]
    primary_trailer = LAYOUT["primary_address"] + LAYOUT["slot_size"] - sector_size
    secondary_magic = LAYOUT["secondary_address"] + LAYOUT["slot_size"] + sector_size - 16
    return {
        "mailbox": (LAYOUT["mailbox_address"], 36),
        "primary": (primary_trailer, sector_size),
        "secondary": (secondary_magic, 16),
        "vectors": (LAYOUT["boot_address"], 8),
        "header": (LAYOUT["primary_address"], 4),
        "phase": (0x2005fff0, 4),
    }


def render_preflight(fragment):
    """Fill the standalone launcher with the same addresses used for live programming."""
    reads = _state_reads()
    start, size = reads["primary"]
    values = {name: hex(address) for name, (address, _) in reads.items()}
    values.update(sector_end=hex(start + size), sector_size=str(size), sector_hex=hex(size),
                  sector_chars=str(2 * size), boot_capacity=str(LAYOUT["boot_capacity"]))
    try:
        return re.sub(r"@([A-Za-z0-9_]+)@", lambda match: values[match[1]], fragment)
    except KeyError as error:
        raise ValueError(f"Unknown J-Link preflight field {error}") from error


def preflight(capture, path_for, folder, instructions):
    size, digest = instructions.split()
    if digest == "legacy":
        raise ProviderError("ARTIFACT_INVALID", "Legacy signed APP has no compatible BOOT binding. "
                            "Use its original SDK and matching BOOT, or rebuild a bound APP.")
    reads = _state_reads()
    primary_trailer, sector_size = reads["primary"]
    secondary_magic = reads["secondary"][0]
    if int(size):
        reads["boot"] = (LAYOUT["boot_address"], int(size))
    serial, state = capture(reads)
    mailbox = state["mailbox"]
    # Identify the installed firmware independently of the incoming package.
    # BOOT uses a separate stack and remains present while slot 0 is erased.
    vectors = state["vectors"]
    sp = int.from_bytes(vectors[:4], "little")
    pc = int.from_bytes(vectors[4:], "little")
    native = sp in (0x2004e000, 0x2004c000) and 0x400 < pc < 0xc0000 and pc & 1
    erased = vectors == b"\xff" * 8
    running = mailbox[:4] == b"FLY1"
    signed = state["header"] == bytes.fromhex("3db8f396")
    mailbox_idle = (state["phase"] == b"\x03\0\0\0" and running
                    and mailbox[32:] == bytes(4) and mailbox[4:8] == mailbox[8:12])
    if signed and running and not mailbox_idle:
        native = False
    primary = state["primary"][-48:]
    magic = bytes.fromhex("10002de15d29410b8d77679c110f1f8a")
    blank = primary == b"\xff" * 48
    confirmed = primary[0] == primary[16] == 1 and primary[32:] == magic
    # With a known native reset vector and a raw incoming package, both
    # addresses can hold application data instead of swap status.
    native_reflash = native and size == "0" and digest == "native"
    # A short native APP leaves the previous signed header, confirmed trailer
    # and RAM intact. Its reset vector, not those stale bytes, now owns boot.
    plain = native and (primary[32:] != magic or confirmed)
    factory = erased and not signed and not running and blank
    idle = sp == 0x2005ffe0 and signed and mailbox_idle and (blank or confirmed)
    if not native_reflash and (state["secondary"] != b"\xff" * 16 or not (plain or factory or idle)):
        if native and digest == "offset-v1" and state["secondary"] != b"\xff" * 16:
            raise ProviderError("INCOMPATIBLE_TARGET", f"MCUboot secondary slot has existing data at {secondary_magic:#x}. "
                                "No firmware programmed. Check the migration layout and back up the data.")
        reason = "MCUboot update active or state unknown"
        if running and mailbox[32:] == b"\x04\0\0\0":
            reason = "MCUboot update active (trial)"
        raise ProviderError("INCOMPATIBLE_TARGET", f"{reason}. No firmware programmed. "
                            "Run python3 mcuboot.py status from the MCUboot project. "
                            "For a trial, run python3 mcuboot.py confirm to keep it or "
                            "python3 mcuboot.py reset to roll back before programming.")
    if int(size) and (not idle or hashlib.sha256(state["boot"]).hexdigest() != digest):
        raise ProviderError("INCOMPATIBLE_TARGET", "APP-only requires the matching BOOT and a running confirmed APP. "
                            "For initial installation use flash-run default.")
    # Re-read the approved snapshot in the exclusive programming session.
    # With ExitOnError=1 a mismatch exits before the first reset/halt. Check
    # the request/ack pair last, immediately before Commander takes control.
    checks = "".join(f'VerifyBin "{path_for(folder / name)}", {address:#x}\n'
                     for name, (address, _) in reversed(reads.items()))
    if plain and digest == "offset-v1" and state["primary"] != b"\xff" * sector_size:
        # The last primary sector was program space in the old application.
        # LoadFile may skip blank data. Keep both erase endpoints inside this
        # sector and verify all 8 KiB before installing either executable.
        sector = folder / ".primary-reset.bin"
        sector.write_bytes(b"\xff" * sector_size)
        file = path_for(sector)
        print(f"Initializing MCUboot primary state sector [{primary_trailer:#x}, {primary_trailer + sector_size:#x}).", flush=True)
        checks += ('exec SetDisableSkipBlankDataOnProg = 1\nr\nh\n'
                   f'loadfile "{file}" {primary_trailer:#x}\nVerifyBin "{file}", {primary_trailer:#x}\n'
                   'exec SetDisableSkipBlankDataOnProg = 0\n')
    return serial, checks
