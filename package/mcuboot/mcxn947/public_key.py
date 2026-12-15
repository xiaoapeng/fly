"""Emit only the trusted public key for the board port."""
import argparse
from pathlib import Path
import runpy

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("public", type=Path)
parser.add_argument("output", type=Path)
args = parser.parse_args()
decode = runpy.run_path(str(Path(__file__).resolve().parents[1] / "mcuboot_image.py"))["public_key_der"]
try:
    der = decode(args.public.read_text(encoding="ascii"))
except (OSError, ValueError) as error:
    parser.error(f"Provide the trusted ECDSA-P256 public PEM: {error}")
args.output.write_text(", ".join(f"0x{x:02x}" for x in der), encoding="ascii")
