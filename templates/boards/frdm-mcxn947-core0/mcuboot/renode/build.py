"""Build the read-only MCXN947 Core 0 Renode reference bootloader."""

import argparse
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory


HERE = Path(__file__).resolve().parent
SDK = HERE.parents[4]
MCUBOOT_REV = "725d63c9d5bc1bb572d802e7a768daf504186daf"
BOOTUTIL = (
    "bootutil_public", "bootutil_misc", "bootutil_img_hash", "bootutil_find_key",
    "image_validate", "image_ecdsa", "tlv", "fault_injection_hardening", "bootutil_area",
)
TINYCRYPT = ("utils", "sha256", "ecc", "ecc_dsa", "ecc_platform_specific")


def check_sources(mcuboot, rtt):
    git = ["git", "--no-optional-locks", "-C", mcuboot]
    revision = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
    if revision != MCUBOOT_REV or subprocess.check_output([
            *git, "status", "--porcelain", "--", "boot", "ext", "sim/mcuboot-sys/csupport"]):
        raise ValueError(f"Use a clean MCUboot v2.5.0 checkout at {MCUBOOT_REV}")
    if not (mcuboot / "ext/mbedtls-3.6.0/library/asn1parse.c").is_file():
        raise ValueError("In the MCUboot checkout run "
                         "git submodule update --init --depth 1 -- ext/mbedtls-3.6.0")
    if (not (rtt / "SEGGER_RTT.c").is_file() or not (rtt / "inc/SEGGER_RTT.h").is_file()
            or (rtt / "inc/SEGGER_RTT_Conf.h").exists()):
        raise ValueError("Pass the patched SDK dl/segger-rtt-*/package/segger-rtt directory to --rtt")


def build(mcuboot, rtt, public_key, output):
    check_sources(mcuboot, rtt)
    decode = runpy.run_path(str(SDK / "packages/mcuboot/mcuboot_image.py"))["public_key_der"]
    der = decode(public_key.read_text(encoding="ascii"))
    bootutil = mcuboot / "boot/bootutil"
    tinycrypt = mcuboot / "ext/tinycrypt/lib"
    mbedtls = mcuboot / "ext/mbedtls-3.6.0"
    includes = [HERE, HERE.parent, bootutil / "include", bootutil / "src", mcuboot / "sim/mcuboot-sys/csupport",
                tinycrypt / "include", mbedtls / "include", SDK / "packages/segger-rtt/inc", rtt / "inc"]
    sources = [
        rtt / "SEGGER_RTT.c", HERE / "main.c", HERE.parent / "boot_log.c", mcuboot / "boot/zephyr/single_loader.c",
        *(bootutil / "src" / (name + ".c") for name in BOOTUTIL),
        *(tinycrypt / "source" / (name + ".c") for name in TINYCRYPT),
        mbedtls / "library/asn1parse.c", mbedtls / "library/platform_util.c",
    ]
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temp:
        work = Path(temp)
        (work / "key.inc").write_text(", ".join(f"0x{x:02x}" for x in der), encoding="ascii")
        subprocess.run([
            "arm-none-eabi-gcc", "-mcpu=cortex-m33", "-mthumb", "-mfloat-abi=soft", "-Os", "-g",
            "-ffunction-sections", "-fdata-sections", "-I.", *(f"-I{path}" for path in includes),
            '-DMBEDTLS_CONFIG_FILE="config-asn1.h"', *sources, "-nostartfiles", "--specs=nosys.specs",
            "-Wl,--wrap=bootutil_tlv_iter_next",
            "-Wl,--wrap=boot_fih_memequal,--wrap=bootutil_find_key,--wrap=bootutil_verify_sig",
            "-T", HERE / "boot.ld", "-Wl,--gc-sections", "-o", "boot.elf",
        ], cwd=work, check=True)
        for args in [
            ["--only-keep-debug", "boot.elf", "boot.debug"],
            ["--strip-debug", "--add-gnu-debuglink=boot.debug", "boot.elf"],
            ["--strip-debug", "--strip-unneeded", "-O", "binary", "boot.elf", "boot.bin"],
        ]:
            subprocess.run(["arm-none-eabi-objcopy", *args], cwd=work, check=True)
        for name in ("boot.debug", "boot.elf", "boot.bin"):
            (work / name).replace(output / name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mcuboot", required=True, type=Path, help="MCUboot v2.5.0 Git checkout")
    parser.add_argument("--rtt", required=True, type=Path, help="patched FLY SEGGER RTT source directory")
    parser.add_argument("--public-key", required=True, type=Path, help="trusted P-256 public PEM")
    parser.add_argument("--output", required=True, type=Path, help="directory for boot.bin, boot.elf and boot.debug")
    options = parser.parse_args()
    try:
        build(options.mcuboot.resolve(), options.rtt.resolve(), options.public_key, options.output.resolve())
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Bootloader build failed: {error}\n")
