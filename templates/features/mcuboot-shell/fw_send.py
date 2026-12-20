#!/usr/bin/env python3
"""Send a signed APP to a connected device shell, stopping at ready by default.

Use --shell-session to share a running RTT console, or pipe device output to
stdin and forward stdout to the device. Progress goes to stderr.
"""

import argparse
import base64
import hashlib
import os
from pathlib import Path
from queue import Empty, Queue
import re
import secrets
import shutil
import subprocess
import sys
from threading import Thread
from time import monotonic


def project_sdk():
    project = Path(__file__).resolve().parent
    sys.path.insert(0, str(project / "tools/python"))
    from setup_fly import require_sdk
    sdk = require_sdk(project)
    sys.path.insert(0, str(sdk / "tools/python"))
    return sdk


def bundled_reader(sdk):
    sys.path.insert(0, str(sdk / "templates/tools/jlink"))
    from jlink_support import tool
    reader = tool({"sdk_root": sdk, "tool_overrides": {}}, "rtt-shell")
    if not reader:
        raise RuntimeError("cannot locate rtt-shell, specify --rtt-shell PATH")
    return reader


def activation_target(image, digest):
    """Resolve the candidate through the same SDK and archive checks as flashing."""
    from firmware_payload import load_artifact, manifest_file
    from firmware_elf import ElfImage

    path = image.parent / "manifest.json"
    parts = load_artifact(path)["partitions"]
    app = next((p for p in parts if p["name"] == "APP"), None)
    if (not app or not app.get("mcuboot") or not app["symbols"]
            or manifest_file(path, app["bin"]) != image.resolve()
            or app["bin"]["sha256"] != digest):
        raise ValueError("expected archived signed APP with matching symbols")
    addresses = set()
    for record in app["symbols"].values():
        if record:
            content = manifest_file(path, record).read_bytes()
            if hashlib.sha256(content).hexdigest() != record["sha256"]:
                raise ValueError("APP symbols changed after validation")
            addresses.update(ElfImage(content).writable_symbol_addresses("_SEGGER_RTT"))
    if len(addresses) != 1:
        raise ValueError("expected one writable APP _SEGGER_RTT address")
    address = addresses.pop()
    if not 0 < address <= 0xffffffff or address % 4 or any(
            int(p["address"], 16) <= address < int(p["address"], 16) + p["capacity"]
            for p in parts):
        raise ValueError("invalid APP RTT address")
    return app["mcuboot"]["version"], address


def read_lines(queue, client):
    """Keep blocking reads off the timeout path, including on Windows."""
    line = b""
    try:
        while True:
            if client:
                event = client.stdout.readline()
                if not event:
                    break
                if not event.startswith(b"rx "):
                    control = event.rstrip(b"\r\n").decode("ascii", errors="replace")
                    if control == "attached":
                        line = b""
                    queue.put(control)
                    continue
                chunk = bytes.fromhex(event[3:].decode("ascii"))
            else:
                chunk = os.read(sys.stdin.fileno(), 4096)
                if not chunk:
                    break
            for piece in chunk.splitlines(keepends=True):
                if len(line) <= 256:
                    line += piece
                if piece.endswith((b"\r", b"\n")):
                    if len(line) <= 256:
                        queue.put(line.rstrip(b"\r\n"))
                    line = b""
    except (OSError, ValueError) as error:
        queue.put(f"error {error}")
    finally:
        queue.put(None)


class Sender:
    def __init__(self, session, timeout, client=None):
        self.session = session
        self.timeout = timeout
        self.seq = 0
        self.client = client
        self.lines = Queue(maxsize=128)
        Thread(target=read_lines, args=(self.lines, client), daemon=True).start()
        if client:
            self.wait_for("ready", monotonic() + timeout)

    def receive(self, op, deadline):
        while deadline is None or (remaining := deadline - monotonic()) > 0:
            try:
                event = self.lines.get(timeout=0.5 if deadline is None else min(0.5, remaining))
            except Empty:
                continue
            if event is None:
                raise RuntimeError(f"device disconnected during {op}")
            if isinstance(event, str) and event.startswith("error "):
                raise RuntimeError(event)
            return event
        return None

    def wait_for(self, control, deadline):
        while (event := self.receive(control, deadline)) is not None:
            if event == control:
                return
            if isinstance(event, str):
                raise RuntimeError(f"unexpected session event: {event}")
        raise RuntimeError(f"no {control} event from rtt-shell")

    def transmit(self, command, prefix="line"):
        stream = self.client.stdin if self.client else sys.stdout.buffer
        if self.client:
            command = f"{prefix} {command}"
        stream.write(command.encode("ascii") + b"\n")
        stream.flush()
        if self.client:
            # A human may be editing a line. Start the ACK clock only after delivery.
            self.wait_for("sent", None)

    def activate(self, target, address):
        _, state, _ = self.request("test")
        if state != "pending":
            raise RuntimeError(f"test returned state={state}, expected pending")
        self.seq += 1
        # Reset can interrupt its own reply. Never issue it again on timeout.
        self.transmit(f"fw reset {self.session} {self.seq}", f"switch 0x{address:08x}")
        deadline = monotonic() + self.timeout
        self.wait_for("attached", deadline)
        expected = "trial"
        while (line := self.receive("activation", deadline)) is not None:
            # Console initialization can print its prompt before the boot module runs.
            if isinstance(line, bytes) and line.startswith(b"nsshell> "):
                line = line[len(b"nsshell> "):]
            if isinstance(line, str) or line == b"[APP] MCUboot confirmation failed":
                raise RuntimeError(f"activation failed: {line!r}")
            match = re.fullmatch(rb"\[APP\] MCUboot version (\S+) state=(\w+)", line)
            if match:
                if match.groups() != (target.encode(), expected.encode()):
                    raise RuntimeError(f"unexpected startup: {line!r}")
                print(line.decode(), file=sys.stderr)
                if expected == "confirmed":
                    return
                expected = "confirmed"
        raise RuntimeError(f"no startup version={target} state={expected} after reset")

    def request(self, op, *args):
        self.seq += 1
        command = " ".join(map(str, ("fw", op, self.session, self.seq, *args)))
        pattern = re.compile(
            f"@FW {self.session} {self.seq} {op} ".encode("ascii")
            + rb"(?:ERR code=([0-9]+)|OK next=([0-9]+) state=([a-z_]+) version=([!-~]+))")
        # Only writes can be replayed without first inspecting device state.
        for _ in range(3 if op == "write" else 1):
            self.transmit(command)
            deadline = monotonic() + self.timeout
            while (line := self.receive(op, deadline)) is not None:
                if isinstance(line, str):
                    raise RuntimeError(f"unexpected session event: {line}")
                match = pattern.fullmatch(line)
                if match:
                    code, offset, state, version = match.groups()
                    if code:
                        raise RuntimeError(f"{op} failed with code {int(code)}")
                    return int(offset), state.decode(), version.decode()
        raise TimeoutError(f"no reply for {op} sequence {self.seq}")

    def check(self, expected, state, op, *args):
        try:
            reply = self.request(op, *args)
        except TimeoutError:
            if op == "write":
                raise
            reply = self.request("status")
            if (op == "begin" and reply[0] == 0 and reply[1] in ("confirmed", "downloading")) or (
                    op == "finish" and reply[:2] == (expected, "downloading")):
                reply = self.request(op, *args)
        if reply[:2] != (expected, state):
            raise RuntimeError(f"{op} returned next={reply[0]} state={reply[1]}, "
                               f"expected next={expected} state={state}")
        return reply[2]

    def send(self, image, size, digest, candidate=None):
        self.check(0, "downloading", "begin", size, digest)
        for offset in range(0, size, 64):
            length = min(64, size - offset)
            block = image.read(length)
            if len(block) != length:
                raise RuntimeError("image was truncated while sending")
            self.check(offset + len(block), "downloading", "write", offset,
                       base64.b64encode(block).decode("ascii"))
            if offset % 4096 == 0:
                print(f"{offset + len(block)}/{size} bytes", file=sys.stderr)
        version = self.check(size, "ready", "finish")
        print(f"ready ({size} bytes), running version={version}", file=sys.stderr)
        if candidate:
            self.activate(*candidate)
            return
        print(f"To start a trial, run fw test {self.session} {self.seq + 1}", file=sys.stderr)
        print(f"After OK, run fw reset {self.session} {self.seq + 2}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, metavar="APP.signed.bin")
    parser.add_argument("--timeout", type=float, default=10, help="seconds per reply (default 10)")
    parser.add_argument("--shell-session", help="connect to an existing rtt-shell session")
    parser.add_argument("--rtt-shell", help="rtt-shell executable")
    parser.add_argument("--activate", action="store_true",
                        help="verify the archive, request a trial, reset once and observe confirmation")
    args = parser.parse_args()
    if args.activate and not args.shell_session:
        parser.error("--activate requires --shell-session")
    if not 0 < args.timeout <= 300:
        parser.error("timeout must be positive and at most 300 seconds")
    client = None
    try:
        with args.image.open("rb") as image:
            size = os.fstat(image.fileno()).st_size
            if not 0 < size <= 0xffffffff:
                parser.error("expected a nonempty image of at most 4294967295 bytes")
            digest = hashlib.sha256()
            remaining = size
            while remaining:
                block = image.read(min(remaining, 65536))
                if not block:
                    raise RuntimeError("image was truncated while hashing")
                digest.update(block)
                remaining -= len(block)
            image.seek(0)
            checksum = digest.hexdigest()
            reader = args.rtt_shell or shutil.which("rtt-shell")
            if args.activate or (args.shell_session and not reader):
                sdk = project_sdk()
                reader = reader or bundled_reader(sdk)
            candidate = activation_target(args.image, checksum) if args.activate else None
            if args.shell_session:
                client = subprocess.Popen([reader, "--connect", args.shell_session],
                                          stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            # Six digits leave room for the offset and sequence on a 128-byte line.
            sender = Sender(secrets.randbelow(999999) + 1, args.timeout, client)
            sender.send(image, size, checksum, candidate)
    except KeyboardInterrupt:
        parser.exit(130, "fw_send: cancelled. Check device state before continuing.\n")
    except (RuntimeError, OSError, ValueError, ImportError, subprocess.SubprocessError) as error:
        parser.exit(1, f"fw_send: {error}\nCheck fw status before continuing. Do not repeat reset.\n")
    finally:
        if client:
            client.terminate()
            try:
                client.wait(timeout=2)
            except subprocess.TimeoutExpired:
                client.kill()
                client.wait()
            # The child has closed its pipe ends, so a Windows reader can finish.
            client.stdout.close()
            try:
                client.stdin.close()
            except BrokenPipeError:
                pass


if __name__ == "__main__":
    main()
