#!/usr/bin/env python3
"""Send a signed APP to a connected device shell, stopping at ready.

Pipe device output to stdin and forward stdout to the device. Keep stderr
separate for progress and the manual test and reset commands.
"""

import argparse
import base64
import hashlib
import os
from pathlib import Path
from queue import Empty, Queue
import re
import secrets
import sys
from threading import Thread
from time import monotonic


def read_lines(queue):
    """Keep blocking pipe reads off the timeout path, including on Windows."""
    line = b""
    try:
        while chunk := os.read(sys.stdin.fileno(), 4096):
            for piece in chunk.splitlines(keepends=True):
                if len(line) <= 256:
                    line += piece
                if piece.endswith((b"\r", b"\n")):
                    if len(line) <= 256:
                        queue.put(line.rstrip(b"\r\n"))
                    line = b""
    except OSError:
        pass
    finally:
        queue.put(None)


class Sender:
    def __init__(self, session, timeout):
        self.session = session
        self.timeout = timeout
        self.seq = 0
        self.lines = Queue(maxsize=128)
        Thread(target=read_lines, args=(self.lines,), daemon=True).start()

    def request(self, op, *args):
        self.seq += 1
        command = " ".join(map(str, ("fw", op, self.session, self.seq, *args)))
        pattern = re.compile(
            f"@FW {self.session} {self.seq} {op} ".encode("ascii")
            + rb"(?:ERR code=([0-9]+)|OK next=([0-9]+) state=([a-z_]+) version=([!-~]+))")
        # Only writes can be replayed without first inspecting device state.
        for _ in range(3 if op == "write" else 1):
            sys.stdout.buffer.write(command.encode("ascii") + b"\n")
            sys.stdout.buffer.flush()
            deadline = monotonic() + self.timeout
            while (remaining := deadline - monotonic()) > 0:
                try:
                    line = self.lines.get(timeout=remaining)
                except Empty:
                    break
                if line is None:
                    raise RuntimeError(f"device disconnected during {op}")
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

    def send(self, image, size, digest):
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
        print(f"To start a trial, run fw test {self.session} {self.seq + 1}", file=sys.stderr)
        print(f"After OK, run fw reset {self.session} {self.seq + 2}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, metavar="APP.signed.bin")
    parser.add_argument("--timeout", type=float, default=10, help="seconds per reply (default 10)")
    args = parser.parse_args()
    if not 0 < args.timeout <= 300:
        parser.error("timeout must be positive and at most 300 seconds")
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
            # Six digits leave room for the offset and sequence on a 128-byte line.
            Sender(secrets.randbelow(999999) + 1, args.timeout).send(image, size, digest.hexdigest())
    except (RuntimeError, OSError) as error:
        parser.exit(1, f"fw_send: {error}\nCheck fw status; use fw abort to discard a staged download.\n")


if __name__ == "__main__":
    main()
