"""Build and verify unpadded, unencrypted ECDSA-P256 images with MCUboot imgtool."""

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory


IMGTOOL_VERSION = "2.5.0"
IMGTOOL_REQUIREMENT = f"imgtool=={IMGTOOL_VERSION}"

# Unprotected TLVs emitted by imgtool 2.5.0 in the supported profile:
# area header, SHA256, KEYHASH, ECDSASIG header and variable DER signature.
_SIGNED_TLVS = struct.Struct("<HH HH32s HH32s HH")
_P256_SPKI = bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d03010703420004")


class ImgtoolError(ValueError):
    def __init__(self, reason, code="TOOL_FAILED"):
        self.code = code
        super().__init__(f"{reason}. Install {IMGTOOL_REQUIREMENT} or set FLY_MCUBOOT_IMGTOOL to its executable")


def sdk_imgtool():
    return Path(__file__).resolve().parents[2] / ".venv" / (
        "Scripts/imgtool.exe" if os.name == "nt" else "bin/imgtool")


def _imgtool(*args):
    local = sdk_imgtool()
    exe = os.environ.get("FLY_MCUBOOT_IMGTOOL") or (local if local.is_file() else "imgtool")
    # Do not echo the key location, the environment or tool diagnostics that
    # may include private inputs. A passphrase prompt cannot run in a build.
    try:
        result = subprocess.run([exe, *args], stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=60)
    except FileNotFoundError:
        raise ImgtoolError("Cannot find imgtool", "TOOL_MISSING") from None
    except subprocess.TimeoutExpired:
        raise ImgtoolError(f"imgtool {args[0]} timed out after 60 seconds") from None
    except OSError:
        raise ImgtoolError("Cannot execute imgtool") from None
    if result.returncode:
        # imgtool 2.5.0 verify exits 1 when the image fails validation.
        if args[0] == "version" or (args[0] == "verify" and result.returncode != 1):
            raise ImgtoolError(f"imgtool {args[0]} exited with status {result.returncode}")
        hint = {
            "keygen": "check write access to the new key directory",
            "keyinfo": "set FLY_MCUBOOT_SIGNING_KEY to an unencrypted private PEM",
            "getpub": "check FLY_MCUBOOT_SIGNING_KEY (unencrypted ECDSA-P256 PEM required)",
            "sign": "check the private key and slot capacity including swap status space",
            "verify": "image signature or public key is invalid",
        }.get(args[0], f"install {IMGTOOL_REQUIREMENT}")
        raise ValueError(f"MCUboot imgtool {args[0]} failed: {hint}")
    return result.stdout


def _check_imgtool_version():
    if _imgtool("version").strip() != IMGTOOL_VERSION.encode("ascii"):
        raise ImgtoolError("Unsupported MCUboot imgtool version")


def _settings(version, header_size, slot_size, align):
    if not isinstance(version, str) or len(version) > 24 or not re.fullmatch(
            r"[0-9]+\.[0-9]+\.[0-9]+\+[0-9]+", version):
        raise ValueError("MCUboot version must be MAJOR.MINOR.REVISION+BUILD")
    numbers = tuple(map(int, re.split(r"[.+]", version)))
    if "{}.{}.{}+{}".format(*numbers) != version:
        raise ValueError("MCUboot version fields cannot contain leading zeros")
    if any(n > limit for n, limit in zip(numbers, (255, 255, 65535, 4294967295))):
        raise ValueError("MCUboot version out of range")
    if type(align) is not int or align not in (1, 2, 4, 8, 16, 32):
        raise ValueError("Invalid MCUboot write alignment")
    if type(header_size) is not int or not 32 <= header_size <= 65535 or header_size % max(4, align):
        raise ValueError("Invalid MCUboot header size or alignment")
    if type(slot_size) is not int or not header_size < slot_size <= 0xffffffff or slot_size % align:
        raise ValueError("Invalid MCUboot slot size or alignment")
    return numbers


def public_key_der(pem):
    if not isinstance(pem, str) or len(pem) > 256 or not re.fullmatch(
            r"-----BEGIN PUBLIC KEY-----\n[A-Za-z0-9+/=\n]+\n-----END PUBLIC KEY-----\n?", pem):
        raise ValueError("Expected an MCUboot public key in PEM format")
    der = base64.b64decode("".join(pem.splitlines()[1:-1]), validate=True)
    # SubjectPublicKeyInfo: id-ecPublicKey, prime256v1, uncompressed EC point.
    if len(der) != len(_P256_SPKI) + 64 or not der.startswith(_P256_SPKI):
        raise ValueError("Expected an ECDSA-P256 public key")
    return der


def _layout_value(metadata, layout_profile):
    layout = metadata["layout"]
    if not isinstance(layout, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:+-]{0,127}", layout):
        raise ValueError("Invalid MCUboot layout ID")
    fields = ("header_size", "slot_size", "align", "trailer_size")
    if layout_profile is not None:
        if (not isinstance(layout_profile, dict) or layout_profile.get("id") != layout
                or any(type(layout_profile.get(key)) is not int or metadata[key] != layout_profile[key]
                       for key in fields)):
            raise ValueError("Incompatible MCUboot layout profile")
        if layout_profile.get("tlv_format") == "legacy-id":
            return layout
        if layout_profile.get("tlv_format") != "geometry-v1":
            raise ValueError("Invalid MCUboot layout profile tlv_format")
    return "v1|" + layout + "|" + "|".join(str(metadata[key]) for key in fields)


def verify_image(binary, metadata, layout_profile=None):
    """Validate the complete signed file and return just the ELF-derived payload."""
    fields = {"version", "header_size", "slot_size", "align", "public_key"}
    bound = fields | {"boot_size", "boot_sha256", "trailer_size", "layout"}
    if type(metadata) is not dict or set(metadata) not in (fields, bound):
        raise ValueError("Invalid MCUboot metadata")
    header, slot, align = metadata["header_size"], metadata["slot_size"], metadata["align"]
    version = _settings(metadata["version"], header, slot, align)
    key_hash = hashlib.sha256(public_key_der(metadata["public_key"])).digest()
    if len(binary) < 32:
        raise ValueError("MCUboot image truncated")
    # imgtool 2.5.0 Image._trailer_size for our unencrypted swap profile:
    # three writes per sector, four aligned flags and aligned 16-byte magic.
    max_align = max(8, align)
    reserved = 128 * 3 * align + 4 * max_align + max(16, max_align)
    protected_tlvs = b""
    if "boot_size" in metadata:
        value = _layout_value(metadata, layout_profile).encode("ascii")
        protected_tlvs = struct.pack("<HHHH", 0x6908, 8 + len(value), 0xA0, len(value)) + value
        trailer = metadata["trailer_size"]
        if (type(metadata["boot_size"]) is not int or metadata["boot_size"] <= 0
                or not isinstance(metadata["boot_sha256"], str)
                or not re.fullmatch(r"[a-f0-9]{64}", metadata["boot_sha256"])
                or type(trailer) is not int or not reserved <= trailer < slot or trailer % align):
            raise ValueError("Invalid MCUboot BOOT fingerprint or trailer size")
        reserved = trailer
    if len(binary) + reserved > slot:
        raise ValueError(f"MCUboot image ({len(binary)} bytes) plus swap status ({reserved} bytes) "
                         f"exceeds slot capacity ({slot} bytes)")
    magic, load, offset, protected, size, flags, *actual = struct.unpack_from("<IIHHIIBBHI", binary)
    if (magic != 0x96F3B83D or load or flags or not size or offset != header
            or tuple(actual) != version):
        raise ValueError("MCUboot header or version does not match metadata")

    # imgtool verify checks the signature but can return before reaching the
    # end of the TLV block. Bind the key hash and reject any extra records.
    payload_end = header + size
    end = payload_end + protected
    if protected != len(protected_tlvs) or binary[payload_end:end] != protected_tlvs:
        raise ValueError("Missing or incompatible MCUboot protected layout TLV")
    tlvs = binary[end:]
    if len(tlvs) < _SIGNED_TLVS.size:
        raise ValueError("Truncated MCUboot TLVs")
    tag, total, hash_type, hash_len, digest, key_type, key_len, fingerprint, sig_type, sig_len = (
        _SIGNED_TLVS.unpack_from(tlvs))
    signature = tlvs[_SIGNED_TLVS.size:]
    if (tag, total) != (0x6907, len(tlvs)) or len(signature) != sig_len:
        raise ValueError("Invalid MCUboot TLV length or trailing bytes")
    if ((hash_type, hash_len) != (0x10, 32) or digest != hashlib.sha256(binary[:end]).digest()
            or (key_type, key_len) != (0x01, 32) or fingerprint != key_hash
            or sig_type != 0x22 or sig_len < 8 or signature[0] != 0x30 or signature[1] != sig_len - 2):
        raise ValueError("Invalid MCUboot digest, signing key hash or signature TLV")
    _check_imgtool_version()
    with TemporaryDirectory(prefix="fly-mcuboot-verify-") as folder:
        image = Path(folder) / "image.bin"
        public = Path(folder) / "public.pem"
        image.write_bytes(binary)
        public.write_bytes(metadata["public_key"].encode("ascii"))
        _imgtool("verify", "-k", public, image)
    return binary[header:payload_end]


def export_public_key(key):
    _imgtool("keyinfo", "-k", key, "--require", "private")
    public = _imgtool("getpub", "-k", key, "-e", "pem").decode("ascii").replace("\r\n", "\n")
    public_key_der(public)
    return public


def sign(args):
    binding = (args.trusted_public_key, args.boot_bin, args.trailer_size, args.layout)
    if any(value is not None for value in binding) and not all(binding):
        raise ValueError("Specify trusted public key, BOOT binary, trailer size and layout together")
    _settings(args.version, args.header_size, args.slot_size, args.align)
    key = os.environ.get("FLY_MCUBOOT_SIGNING_KEY")
    if args.trusted_public_key and key is None:
        key = args.trusted_public_key.parent.parent / ".fly-dev-keys/private.pem"
    if not key or not Path(key).is_absolute() or not Path(key).is_file():
        launcher = "fly.bat" if os.name == "nt" else "./fly.sh"
        raise ValueError("Set FLY_MCUBOOT_SIGNING_KEY to the absolute path of the existing private "
                         "ECDSA-P256 PEM. Restore it from backup if missing. Only for a new trust pair, "
                         f"run {launcher} keygen --output <new-directory> in the SDK.")
    _check_imgtool_version()
    public = export_public_key(key)
    if args.trusted_public_key and public_key_der(public) != public_key_der(
            args.trusted_public_key.read_text(encoding="ascii")):
        raise ValueError("Signing key does not match the BOOT public key. Restore the original signing key.")
    metadata = dict(version=args.version, header_size=args.header_size, slot_size=args.slot_size,
                    align=args.align, public_key=public)
    layout_profile = None
    if args.layout_profile:
        if not args.boot_bin:
            raise ValueError("MCUboot layout profile requires a bound BOOT")
        layout_profile = json.loads(args.layout_profile.read_text(encoding="utf-8"))
        if not isinstance(layout_profile, dict):
            raise ValueError("Invalid MCUboot layout profile")
    custom = []
    if args.boot_bin:
        boot = args.boot_bin.read_bytes()
        metadata.update(boot_size=len(boot), boot_sha256=hashlib.sha256(boot).hexdigest(),
                        trailer_size=args.trailer_size, layout=args.layout)
        custom = ["--custom-tlv", "0xA0", _layout_value(metadata, layout_profile)]
    description = (json.dumps(metadata, indent=2) + "\n").encode("ascii")
    raw = args.input.read_bytes()
    if not raw or len(raw) + args.header_size >= args.slot_size:
        raise ValueError("Empty MCUboot input or insufficient slot capacity")
    # ECDSA signatures can vary. Share the same exact signed bytes across
    # independently invoked release targets if all inputs still match.
    if args.output.is_file() and args.metadata.is_file() and args.metadata.read_bytes() == description:
        if verify_image(args.output.read_bytes(), metadata, layout_profile) == raw:
            return
    with TemporaryDirectory(dir=args.output.parent) as folder:
        image = Path(folder) / "signed.bin"
        record = Path(folder) / "metadata.json"
        _imgtool("sign", "-k", key, "--version", args.version, "--header-size", str(args.header_size),
                 "--pad-header", "--slot-size", str(args.slot_size), "--align", str(args.align),
                 *custom, args.input, image)
        if verify_image(image.read_bytes(), metadata, layout_profile) != raw:
            raise ValueError("MCUboot signed payload differs from the input BIN")
        record.write_bytes(description)
        image.replace(args.output)
        record.replace(args.metadata)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("input", "output", "metadata"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--trusted-public-key", type=Path)
    parser.add_argument("--layout")
    parser.add_argument("--layout-profile", type=Path)
    parser.add_argument("--boot-bin", type=Path)
    parser.add_argument("--trailer-size", type=lambda value: int(value, 0))
    for name in ("header-size", "slot-size", "align"):
        parser.add_argument("--" + name, type=lambda value: int(value, 0), required=True)
    try:
        sign(parser.parse_args())
    except (OSError, ValueError) as error:
        sys.exit(f"MCUboot: {error}")


if __name__ == "__main__":
    main()
