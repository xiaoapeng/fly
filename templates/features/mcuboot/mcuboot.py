"""Transfer signed images through the application's J-Link mailbox."""

import argparse
from contextlib import contextmanager
import ctypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import sys
import time

MAGIC = 0x31594C46
HEADER = struct.Struct("<16I")
STATUS, BEGIN, WRITE, FINISH, REQUEST_TEST, CONFIRM, RESET = range(1, 8)
STATES = ("confirmed", "downloading", "ready", "pending", "trial", "error")
ERRORS = ("ok", "invalid argument", "busy; finish the current update first",
          "flash failed", "unexpected offset", "image integrity or signature rejected",
          "command unavailable in this state", "self-test failed", "incompatible image")


def library_path():
    override = os.getenv("JLINK_LIBRARY")
    if override:
        return override
    if sys.platform == "win32":
        name = "JLink_x64.dll" if ctypes.sizeof(ctypes.c_void_p) == 8 else "JLinkARM.dll"
        folder = Path(os.getenv("ProgramFiles", r"C:\Program Files")) / "SEGGER/JLink"
    elif sys.platform == "darwin":
        name, folder = "libjlinkarm.dylib", Path("/Applications/SEGGER/JLink")
    else:
        name, folder = "libjlinkarm.so", Path("/opt/SEGGER/JLink")
    commander = shutil.which("JLink.exe" if sys.platform == "win32" else "JLinkExe")
    if commander and Path(commander).resolve().with_name(name).is_file():
        return str(Path(commander).resolve().with_name(name))
    return str(folder / name)


@contextmanager
def connect(serial, device, speed, mailbox):
    lib = ctypes.CDLL(library_path())
    lib.JLINKARM_Open.restype = ctypes.c_char_p
    lib.JLINKARM_GetSN.restype = ctypes.c_uint32
    deny = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32)(
        lambda *_: 2)  # DLG_BUTTON_NO: never unlock/erase a protected target.

    def execute(command):
        error = ctypes.create_string_buffer(512)
        if lib.JLINKARM_ExecCommand(command, error, len(error)) < 0:
            raise RuntimeError(f"{command!r} failed: {error.value!r}")

    execute(b"DisableAutoUpdateFW")
    if serial is not None:
        if not 0 < serial <= 0xffffffff or lib.JLINKARM_EMU_SelectByUSBSN(serial) < 0:
            raise RuntimeError("J-Link serial not found")
    elif lib.JLINKARM_SelectUSB(0) != 0:
        raise RuntimeError("Cannot select J-Link USB probe")
    try:
        error = lib.JLINKARM_Open()
        if error:
            raise RuntimeError(error.decode(errors="replace"))
        lib.JLINK_SetHookUnsecureDialog(deny)
        if serial is not None and lib.JLINKARM_GetSN() != serial:
            raise RuntimeError("Unexpected J-Link serial")
        if lib.JLINKARM_TIF_Select(1) < 0:
            raise RuntimeError("Cannot select SWD")
        execute(f"Device = {device}".encode("ascii"))
        lib.JLINKARM_SetSpeed(speed)
        if lib.JLINKARM_Connect() < 0 or not lib.JLINKARM_IsConnected():
            raise RuntimeError(f"Cannot connect to {device}")
        print(f"J-Link {lib.JLINKARM_GetSN()} {device}")
        yield Probe(lib, mailbox)
    finally:
        lib.JLINKARM_Close()


class MailboxReadError(RuntimeError):
    """SWD memory reads may be unavailable briefly during target reset."""


class Probe:
    def __init__(self, lib, mailbox):
        self.lib = lib
        self.mailbox = mailbox

    def read(self):
        data = ctypes.create_string_buffer(HEADER.size)
        if self.lib.JLINKARM_ReadMemEx(self.mailbox, len(data), data, 4) != len(data):
            raise MailboxReadError("Cannot read MCUboot application mailbox")
        return HEADER.unpack(data.raw)

    def write(self, offset, data):
        size = len(data)
        if self.lib.JLINKARM_WriteMemEx(self.mailbox + offset, size, data, 4 if size % 4 == 0 else 1) != size:
            raise RuntimeError("Cannot write MCUboot application mailbox")


def describe(header):
    state = STATES[header[8]] if header[8] < len(STATES) else "unknown"
    version = "{}.{}.{}+{}".format(*header[10:14])
    return f"version={version} state={state} received={header[9]} flash_error={header[14]:#x}"


def check_result(header):
    result = header[7]
    if result:
        reason = ERRORS[result] if result < len(ERRORS) else f"device error {result}"
        raise RuntimeError(f"{reason}: {describe(header)}")


def wait_for_app(probe, reset_sequence=None):
    # Boot publishes MAGIC last. After RESET the previous APP can disappear
    # before its ACK is readable. Wait for a fresh mailbox, never replay RESET.
    deadline = time.monotonic() + (5 if reset_sequence is None else 60)
    last_error = None
    while time.monotonic() < deadline:
        try:
            header = probe.read()
            last_error = None
        except MailboxReadError as error:
            last_error = error
        else:
            if header[0] == MAGIC:
                if reset_sequence is None or header[1] == header[2] == 0:
                    return header
                if header[2] == reset_sequence:
                    check_result(header)
        time.sleep(0.1)
    if last_error:
        raise last_error
    if reset_sequence is not None:
        raise RuntimeError("APP did not restart. Check BOOT RTT for image rejection or recovery.")
    raise RuntimeError("MCUboot APP not ready. Check BOOT RTT or run flash-run for initial installation.")


def command(probe, code, data=b"", offset=0, total=0):
    before = wait_for_app(probe) if code == STATUS else probe.read()
    if before[0] != MAGIC:
        raise RuntimeError("MCUboot APP not ready. Check BOOT RTT or run flash-run for initial installation.")
    if before[1] != before[2]:
        raise RuntimeError("Mailbox busy. Wait for the current operation to finish.")
    sequence = (before[2] + 1) & 0xffffffff or 1
    if data:
        probe.write(HEADER.size, data)
    probe.write(12, struct.pack("<4I", code, offset, len(data), total))
    probe.write(4, struct.pack("<I", sequence))
    if code == RESET:
        return wait_for_app(probe, sequence)
    deadline = time.monotonic() + 30
    last_error = None
    while time.monotonic() < deadline:
        try:
            header = probe.read()
            last_error = None
        except MailboxReadError as error:
            if code != STATUS:
                raise
            # The device may have acknowledged STATUS before SWD dropped.
            # Keep polling the original sequence without posting another request.
            last_error = error
        else:
            if header[0] == MAGIC and header[2] == sequence:
                check_result(header)
                return header
        time.sleep(0.1 if last_error else 0.005)
    if last_error:
        raise last_error
    raise RuntimeError(f"Timeout waiting for command {code}. Check BOOT RTT and query status.")


def restart(probe):
    command(probe, RESET)
    return command(probe, STATUS)


def read_image(path, layout):
    digest = None
    if path is None:
        root = Path(__file__).resolve().parent / "image"
        current = json.loads((root / "CURRENT.json").read_bytes())
        manifest = root / current["manifest_path"]
        record = json.loads(manifest.read_bytes())
        if current["artifact_id"] != record["artifact_id"]:
            raise ValueError("Changed archive. Run make-img again.")
        app, = [p for p in record["partitions"] if p["name"] == "APP" and "mcuboot" in p]
        path = manifest.parent / app["bin"]["path"]
        digest = app["bin"]["sha256"]
    capacity = layout["slot_size"] - layout["trailer_size"]
    header_size = layout["header_size"]
    with path.open("rb") as stream:
        data = stream.read(capacity + 1)
    if len(data) > capacity:
        raise ValueError("Image exceeds the primary slot payload capacity")
    if (len(data) <= header_size or data[:4] != b"\x3d\xb8\xf3\x96"
            or int.from_bytes(data[8:10], "little") != header_size):
        raise ValueError(f"Expected an MCUboot signed APP with a {header_size:#x}-byte header")
    sha = hashlib.sha256(data).hexdigest()
    if digest and digest != sha:
        raise ValueError("APP SHA-256 differs from the selected archive")
    print(f"{path} sha256={sha}")
    return data


def run(probe, action, image):
    header = command(probe, STATUS)
    print(describe(header), flush=True)
    if action == "status":
        return
    if action == "confirm":
        header = command(probe, CONFIRM)
    elif action == "reset":
        header = restart(probe)
    else:
        if image is not None:
            if header[8] in (3, 4):
                raise RuntimeError("Upgrade pending or in trial. Confirm or reset before another download.")
            command(probe, BEGIN, hashlib.sha256(image).digest(), total=len(image))
            for offset in range(0, len(image), 1024):
                command(probe, WRITE, image[offset:offset+1024], offset)
            header = command(probe, FINISH)
            print(f"Signed image verified ({len(image)} bytes)", flush=True)
        if action != "download":
            command(probe, REQUEST_TEST)
            header = restart(probe)
            if header[8] != 4 or (image and header[10:14] != struct.unpack_from("<BBHI", image, 20)):
                raise RuntimeError(f"Trial failed. Check BOOT RTT. {describe(header)}")
            print("Trial active. Run mcuboot.py confirm after self-test, or mcuboot.py reset to revert.")
    print(describe(header))


def project_settings(project):
    config = project / "board/mcuboot-layout.json"
    if not config.is_file():
        raise ValueError("Missing board MCUboot layout. Check the generated board files.")
    layout = json.loads(config.read_bytes())
    selection = json.loads((project / "fly.project.json").read_bytes())["packs"]
    board, = (item for item in selection if item.startswith("board/"))
    jlink = json.loads((project / "tool/packs/tool/jlink/pack.json").read_bytes())
    device = jlink["compatibility"]["board_data"][board]["device"]
    settings = jlink["settings"]
    if settings["interface"].upper() != "SWD":
        raise ValueError("The J-Link mailbox example requires SWD.")
    return layout, device, int(settings["speed"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", type=int, help="J-Link USB serial number")
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("status", "confirm", "reset", "request-test"):
        actions.add_parser(name)
    for name in ("download", "upgrade"):
        actions.add_parser(name).add_argument("image", nargs="?", type=Path,
                                             help="APP.signed.bin (defaults to the latest default package)")
    args = parser.parse_args()
    try:
        layout, device, speed = project_settings(Path(__file__).resolve().parent)
        image = read_image(args.image, layout) if hasattr(args, "image") else None
        with connect(args.serial, device, speed, layout["mailbox_address"]) as probe:
            run(probe, args.action, image)
    except (OSError, RuntimeError, ValueError, AttributeError, KeyError, TypeError) as error:
        parser.exit(1, f"MCUboot: {error}\nCheck make-img output, J-Link installation (JLINK_LIBRARY) and target.\n")


if __name__ == "__main__":
    main()
