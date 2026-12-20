"""Exercise signed releases with the official imgtool, ARM GNU tools and no probe."""

from contextlib import redirect_stdout
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

if __package__:
    from .test_jlink_export import provider
else:
    from test_jlink_export import provider

import firmware_payload as payload
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "packages/mcuboot"))
from mcuboot_layouts import layout_profile


SDK = Path(__file__).resolve().parents[2]
IMGTOOL = os.environ.get("FLY_MCUBOOT_IMGTOOL") or shutil.which("imgtool")
ARM = {name: shutil.which(f"arm-none-eabi-{name}") for name in ("gcc", "objcopy", "objdump", "size")}

# This BOOT is only a package member. Never execute or flash the fixture.
CMAKE = """
cmake_minimum_required(VERSION 3.21)
project(signed_fixture C)
include("${FLY_SDK_DIR}/cmake/tool-chain-general.cmake")
include("${FLY_SDK_DIR}/cmake/firmware-image.cmake")
add_executable(fly_app main.c)
target_compile_options(fly_app PRIVATE -mcpu=cortex-m4 -mthumb -g)
target_link_options(fly_app PRIVATE -mcpu=cortex-m4 -mthumb -nostdlib "-T${CMAKE_SOURCE_DIR}/app.ld")
fly_add_target_bin(fly_app)

if(PLAIN)
    fly_add_firmware_image(default IMAGE_NAME example CHIP fixture
        FIRMWARE_TARGETS "APP:1.2.3:0x10400:0x2fc00:fly_app")
    return()
endif()
include("${FLY_SDK_DIR}/packages/mcuboot/mcuboot.cmake")
fly_add_mcuboot_image(signed_app TARGET fly_app VERSION 1.2.3+4
    HEADER_SIZE 0x400 SLOT_SIZE ${SLOT_SIZE} ALIGN 8)
fly_add_firmware_image(default IMAGE_NAME example CHIP fixture
    FIRMWARE_TARGETS "APP:${SLOT_ADDRESS}:signed_app"
    FIRMWARE_LIST "BOOT:1.0.0:0x0:0x10000:${CMAKE_SOURCE_DIR}/boot.bin")
fly_add_firmware_image(app-release IMAGE_NAME example CHIP fixture
    FIRMWARE_TARGETS "APP:${SLOT_ADDRESS}:signed_app")
"""


class BoardProfileTests(unittest.TestCase):
    def test_signed_capacity_and_boot_placement(self):
        base = "fly:frdm-mcxn947-core0:offset"
        for suffix, boot in (("", 64), (":boot-80", 80)):
            profile = layout_profile(base + suffix, 512 * 1024)
            self.assertEqual(profile["primary_address"], boot * 1024)
            self.assertEqual(profile["slot_size"], 512 * 1024)
        for suffix in (":boot-080", ":boot-64", ":boot-0", ":boot-81"):
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                layout_profile(base + suffix, 512 * 1024)
        for slot in (0, 8192, 512 * 1024 + 1, 952 * 1024):
            with self.subTest(slot=slot), self.assertRaises(ValueError):
                layout_profile(base + ":boot-80", slot)

    def test_duplicate_layout_id_cannot_override_another_board(self):
        with TemporaryDirectory() as root, patch("mcuboot_layouts._BOARDS", Path(root)):
            for board in ("one", "two"):
                profile = Path(root) / board / "mcuboot/layout.json"
                profile.parent.mkdir(parents=True)
                profile.write_text(json.dumps({"id": "test:shared", "tlv_format": "geometry-v1"}))
            with self.assertRaisesRegex(ValueError, "Duplicate MCUboot layout ID"):
                layout_profile("test:shared")

    def test_board_profile_requires_the_declared_tlv_format(self):
        with TemporaryDirectory() as root, patch("mcuboot_layouts._BOARDS", Path(root)):
            profile = Path(root) / "other/mcuboot/layout.json"
            profile.parent.mkdir(parents=True)
            profile.write_text(json.dumps({"id": "test:second", "tlv_format": "legacy-id"}))
            with self.assertRaisesRegex(ValueError, "tlv_format"):
                layout_profile("test:second")


@unittest.skipUnless(shutil.which("cmake") and all(ARM.values()), "CMake and ARM GNU tools required")
class ArmFixture(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory(prefix="fly signed release ")
        self.addCleanup(scratch.cleanup)
        self.directory = Path(scratch.name).resolve()
        self.project = self.directory / "app"
        self.project.mkdir()
        self.build = self.project / "build"
        self.env = dict(os.environ)
        self.env.pop("FLY_MCUBOOT_SIGNING_KEY", None)
        self.env["FLY_MCUBOOT_IMGTOOL"] = str(self.directory / "missing-imgtool")
        (self.project / "CMakeLists.txt").write_text(CMAKE)
        (self.project / "main.c").write_text("volatile int _SEGGER_RTT; int main(void) { return _SEGGER_RTT; }\n")
        (self.project / "app.ld").write_text(
            "ENTRY(main)\nSECTIONS { .text 0x10400 : { *(.text*) *(.rodata*) }\n"
            "  .bss 0x20001000 (NOLOAD) : { *(.bss*) } }\n")
        (self.project / "boot.bin").write_bytes(b"BOOT packaging fixture")

    def invoke(self, *args, failed=False):
        result = subprocess.run(args, cwd=self.project, env=self.env, text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=60)
        self.assertEqual(result.returncode != 0, failed, result.stdout)
        self.assertNotIn("BEGIN PRIVATE KEY", result.stdout)
        self.assertNotIn("BEGIN EC PRIVATE KEY", result.stdout)
        return result.stdout

    def configure(self, *options):
        self.invoke("cmake", "-S", self.project, "-B", self.build, "-DCMAKE_BUILD_TYPE=Release",
                    "-DCMAKE_SYSTEM_NAME=Generic", "-DCMAKE_TRY_COMPILE_TARGET_TYPE=STATIC_LIBRARY",
                    f"-DCMAKE_C_COMPILER={ARM['gcc']}", f"-DCMAKE_OBJCOPY={ARM['objcopy']}",
                    f"-DCMAKE_OBJDUMP={ARM['objdump']}", f"-DCMAKE_SIZE={ARM['size']}",
                    f"-DPython3_EXECUTABLE={sys.executable}", f"-DFLY_SDK_DIR={SDK}",
                    "-DSLOT_SIZE=0x30000", "-DSLOT_ADDRESS=0x10000", *options)

    def package(self, target="default", failed=False):
        return self.invoke("cmake", "--build", self.build, "--target", target + "_make_img", failed=failed)

    def current(self, target="default"):
        path = payload.find_artifact(self.project, target, "Release")
        return path, payload.load_artifact(path)


class PlainFirmwareTests(ArmFixture):
    def test_unselected_signing_needs_neither_key_nor_imgtool(self):
        self.configure("-DPLAIN=ON")
        self.package()
        path, manifest = self.current()
        part, = manifest["partitions"]
        self.assertNotIn("mcuboot", part)
        self.assertEqual((path.parent / "APP.bin").read_bytes(), (self.build / "fly_app.bin").read_bytes())


@unittest.skipUnless(IMGTOOL, "Install official imgtool 2.5.0 or set FLY_MCUBOOT_IMGTOOL")
class SignedFirmwareTests(ArmFixture):
    def make_key(self, name):
        key = self.directory / (name + ".pem")
        public = self.directory / (name + ".pub")
        self.invoke(IMGTOOL, "keygen", "-k", key, "-t", "ecdsa-p256")
        self.invoke(IMGTOOL, "getpub", "-k", key, "-e", "pem", "-o", public)
        return key, public

    def setUp(self):
        super().setUp()
        self.assertEqual(self.invoke(IMGTOOL, "version").strip(), "2.5.0")
        self.key, self.public = self.make_key("test only")
        self.env.update(FLY_MCUBOOT_SIGNING_KEY=str(self.key), FLY_MCUBOOT_IMGTOOL=IMGTOOL)

    def test_bound_layout_tlv_and_boot_target_fallback(self):
        verify = runpy.run_path(str(SDK / "packages/mcuboot/mcuboot_image.py"))["verify_image"]
        frdm = "fly:frdm-mcxn947-core0:offset"
        fixture = CMAKE.split("fly_add_mcuboot_image(")[0] + """
add_custom_target(boot)
set_target_properties(boot PROPERTIES FLY_FIRMWARE_IMAGES_TARGET boot
    FLY_FIRMWARE_BIN_FILE "${CMAKE_SOURCE_DIR}/boot.bin")
if(BOOT_LAYOUT)
    set_target_properties(boot PROPERTIES FLY_MCUBOOT_LAYOUT "${BOOT_LAYOUT}"
        FLY_MCUBOOT_LAYOUT_PROFILE "${FLY_SDK_DIR}/templates/boards/frdm-mcxn947-core0/mcuboot/layout.json")
endif()
fly_add_mcuboot_image(signed_app TARGET fly_app VERSION 1.2.3+4
    HEADER_SIZE 0x400 SLOT_SIZE ${SLOT_SIZE} ALIGN 16 TRAILER_SIZE 8192
    TRUSTED_PUBLIC_KEY "${PUBLIC_KEY}" BOOT_TARGET boot ${LAYOUT_ARGS})
"""
        (self.project / "CMakeLists.txt").write_text(fixture)
        second = self.directory / "other/mcuboot/layout.json"
        second.parent.mkdir(parents=True)
        second.write_text(json.dumps(dict(id="test:second", tlv_format="geometry-v1", chip="fixture",
                                          header_size=1024, slot_size=262144, align=16, trailer_size=8192,
                                          boot_address=0x8000, boot_capacity=0x8000, primary_address=0x10000)))
        for layout, slot, expected in (
            (frdm, 983040, f"v1|{frdm}|1024|983040|16|8192".encode("ascii")),
            ("test:second", 262144, b"v1|test:second|1024|262144|16|8192"),
        ):
            with self.subTest(layout=layout):
                self.configure(f"-DPUBLIC_KEY={self.public}", f"-DSLOT_SIZE={slot}",
                               f"-DBOOT_LAYOUT={frdm}" if layout == frdm else "-DBOOT_LAYOUT=",
                               "-DLAYOUT_ARGS=" if layout == frdm else f"-DLAYOUT_ARGS=LAYOUT;{layout};LAYOUT_PROFILE;{second}")
                self.invoke("cmake", "--build", self.build, "--target", "signed_app")
                data = (self.build / "signed_app.signed.bin").read_bytes()
                metadata = json.loads((self.build / "signed_app.mcuboot.json").read_text())
                raw = (self.build / "fly_app.bin").read_bytes()
                start = 1024 + len(raw)
                tlv = struct.pack("<HHHH", 0x6908, 8 + len(expected), 0xA0, len(expected)) + expected
                self.assertEqual(data[start:start + len(tlv)], tlv)
                with patch.dict(os.environ, FLY_MCUBOOT_IMGTOOL=IMGTOOL):
                    profile = layout_profile(layout)
                    self.assertEqual(verify(data, metadata, profile), raw)
                    part = dict(address="0x10000", version="v1.2.3+4", capacity=slot, mcuboot=metadata)
                    self.assertEqual(payload._symbol_input(part, data), (raw, 0x10400))
                    if layout == frdm:
                        self.assertEqual(verify(data, metadata), raw)
                    else:
                        self.assertIsNone(profile)
                        with patch.object(Path, "glob", return_value=[second]):
                            registered = layout_profile(layout)
                            self.assertEqual(registered["boot_address"], 0x8000)
                            self.assertEqual(payload._symbol_input(part, data), (raw, 0x10400))
                            with self.assertRaisesRegex(ValueError, "layout profile"):
                                verify(data, metadata, {**registered, "align": 8})
                            second.write_text(json.dumps(dict(registered, align=8)))
                            with self.assertRaisesRegex(ValueError, "layout profile"):
                                payload._symbol_input(part, data)
                        with self.assertRaisesRegex(ValueError, "layout profile"):
                            verify(data, metadata, layout_profile(frdm))
                    for change in (dict(layout="test:other"), dict(slot_size=slot + 16),
                                   dict(trailer_size=8208), dict(align=8), dict(layout="bad|id")):
                        with self.assertRaisesRegex(ValueError, "layout"):
                            verify(data, {**metadata, **change}, profile)
        result = self.invoke("cmake", "-S", self.project, "-B", self.build,
                             f"-DBOOT_LAYOUT={frdm}", failed=True)
        self.assertIn("LAYOUT conflicts", result)
        result = self.invoke("cmake", "-S", self.project, "-B", self.build,
                             f"-DLAYOUT_ARGS=LAYOUT_PROFILE;{self.project / 'other.json'}", failed=True)
        self.assertIn("LAYOUT_PROFILE conflicts", result)

    def publish(self):
        self.configure()
        self.package()
        path, manifest = self.current()
        app = next(p for p in manifest["partitions"] if p["name"] == "APP")
        return path, manifest, app

    def test_signed_payload_and_symbols_use_the_actual_flash_load_address(self):
        path, _, app = self.publish()
        self.assertEqual(app["version"], "v1.2.3+4")
        self.assertEqual(app["address"], "0x10000")
        self.assertEqual(app["capacity"], 0x30000)
        self.assertEqual(app["objcopy"]["load_address"], "0x10400")
        self.assertEqual(app["bin"]["path"], "APP.signed.bin")
        self.assertEqual(app["mcuboot"]["public_key"].strip(), self.public.read_text().strip())
        signed = path.parent / app["bin"]["path"]
        self.invoke(IMGTOOL, "verify", "-k", self.public, signed)
        data = signed.read_bytes()
        self.assertEqual(struct.unpack_from("<I", data)[0], 0x96F3B83D)
        self.assertEqual(struct.unpack_from("<BBHI", data, 20), (1, 2, 3, 4))
        header, _, length = struct.unpack_from("<HHI", data, 8)
        self.assertEqual(header, 0x400)
        self.assertEqual(data[header:header + length], (self.build / "fly_app.bin").read_bytes())
        published_elf = payload.manifest_file(path, app["symbols"]["elf"])
        published_debug = payload.manifest_file(path, app["symbols"]["debug_file"])
        self.assertIn(b"APP.debug\0", published_elf.read_bytes())
        self.assertEqual(published_debug.read_bytes(), (self.build / "fly_app.debug").read_bytes())
        self.assertIn(b".gnu_debuglink", (self.build / "fly_app").read_bytes())
        self.assertIn(b".debug_info", (self.build / "fly_app.debug").read_bytes())

    def test_missing_key_fails_before_publishing(self):
        self.configure()
        del self.env["FLY_MCUBOOT_SIGNING_KEY"]
        self.assertIn("FLY_MCUBOOT_SIGNING_KEY", self.package(failed=True))
        self.assertFalse((self.project / "image/Release/manifest.json").exists())

    def test_public_key_cannot_be_used_to_sign_or_leak_its_path(self):
        self.configure()
        self.env["FLY_MCUBOOT_SIGNING_KEY"] = str(self.public)
        output = self.package(failed=True)
        self.assertIn("FLY_MCUBOOT_SIGNING_KEY", output)
        self.assertNotIn(str(self.public), output)
        self.assertFalse((self.project / "image/Release/manifest.json").exists())

    def test_slot_size_includes_header_and_signature(self):
        self.configure("-DSLOT_SIZE=0x410")
        self.assertRegex(self.package(failed=True).lower(), "slot|capacity|too large")
        self.assertFalse((self.project / "image/Release/manifest.json").exists())

    def test_reindexed_archive_must_leave_space_for_swap_status(self):
        path, manifest, app = self.publish()
        # imgtool 2.5.0 Image.check_trailer, unencrypted, default 128 sectors.
        # Keep the signed bytes fixed: a fresh ECDSA signature may differ in length.
        for align, reserved in ((1, 0x1B0), (2, 0x330), (4, 0x630), (8, 0xC30), (16, 0x1850), (32, 0x30A0)):
            with self.subTest(align=align):
                app["mcuboot"]["align"] = align
                minimum = (app["bin"]["size"] + reserved + align - 1) // align * align
                app["capacity"] = app["mcuboot"]["slot_size"] = minimum
                manifest["artifact_id"] = payload._artifact_id(manifest)
                path.write_text(json.dumps(manifest))
                self.assertEqual(payload.load_artifact(path), manifest)

                app["capacity"] = app["mcuboot"]["slot_size"] = minimum - align
                self.assert_invalid_release(path, manifest, "slot capacity|swap status")

    def test_slot_start_must_match_elf_minus_header(self):
        self.configure("-DSLOT_ADDRESS=0x10400")
        self.assertRegex(self.package(failed=True).lower(), "load address|0x10800")
        self.assertFalse((self.project / "image/Release/manifest.json").exists())

    def test_same_signed_file_for_app_release_and_keyless_jlink_export(self):
        path, manifest, app = self.publish()
        self.package("app-release")
        single_path, single = self.current("app-release")
        self.assertEqual([p["name"] for p in single["partitions"]], ["APP"])
        expected = (self.build / "signed_app.signed.bin").read_bytes()
        self.assertEqual(sha256(expected).hexdigest(), app["bin"]["sha256"])
        self.assertEqual((single_path.parent / "APP.signed.bin").read_bytes(), expected)
        common = payload.find_payload_zip(path, manifest)
        self.assertIn("APP-v1.2.3+4", common.name)
        unpacked = self.directory / "imported"
        with ZipFile(common) as archive:
            self.assertEqual(archive.read("APP.signed.bin"), expected)
            self.assertEqual(archive.read("BOOT.bin"), b"BOOT packaging fixture")
            archive.extractall(unpacked)

        # A recipient has only the exported archive and public verification tool.
        self.key.unlink()
        shutil.rmtree(self.project)
        path = unpacked / "manifest.json"
        request = {"project_root": str(self.directory / "recipient"), "target": "default",
                   "build_type": "Release", "sdk_root": str(self.directory / "sdk")}
        tools = Path(request["sdk_root"]) / "templates/tools/jlink"
        shutil.copytree(SDK / "templates/tools/jlink/offline", tools / "offline")
        for source, _ in provider.offline_assets(request):
            source.parent.mkdir(parents=True, exist_ok=True)
            source.write_bytes(b"test placeholder")
        with patch.dict(os.environ, FLY_MCUBOOT_IMGTOOL=IMGTOOL), redirect_stdout(io.StringIO()):
            os.environ.pop("FLY_MCUBOOT_SIGNING_KEY", None)
            verified = payload.load_artifact(path)
            result = provider.export(request, path, verified, ("fixture", "SWD", "4000", "-1,-1"))
        offline = Path(result["archive_path"])
        self.assertIn("APP-v1.2.3+4", offline.name)
        with ZipFile(offline) as archive:
            self.assertEqual(archive.read("APP.signed.bin"), expected)
            self.assertEqual(archive.read("BOOT.bin"), b"BOOT packaging fixture")
            self.assertIn(b'loadfile "APP.signed.bin" 0x10000', archive.read("download.jlink"))
            self.assertIn(b'loadfile "BOOT.bin" 0x0', archive.read("download.jlink"))
            self.assertEqual(archive.read("rtt-addresses.tsv"), b"APP\tv1.2.3+4\t0x20001000\n")
            for record in app["symbols"].values():
                self.assertEqual(archive.read(record["path"]), (unpacked / record["path"]).read_bytes())
            for name in archive.namelist():
                self.assertNotIn(b"PRIVATE KEY", archive.read(name))
                self.assertNotIn(os.fsencode(self.key), archive.read(name))

    def test_verifier_tool_failures_preserve_actionable_errors(self):
        path, _, _ = self.publish()
        with patch.dict(os.environ, FLY_MCUBOOT_IMGTOOL=str(self.directory / "missing-imgtool")):
            with self.assertRaisesRegex(payload.ArtifactError, "FLY_MCUBOOT_IMGTOOL") as error:
                payload.load_artifact(path)
            self.assertEqual(error.exception.code, "TOOL_MISSING")

        current = subprocess.CompletedProcess([], 0, b"2.5.0")
        for cause, responses in (
            ("not executable", [PermissionError()]),
            ("wrong version", [subprocess.CompletedProcess([], 0, b"2.4.0")]),
            ("version failed", [subprocess.CompletedProcess([], 1)]),
            ("verify timeout", [current, subprocess.TimeoutExpired("verify", 60)]),
            ("verify crashed", [current, subprocess.CompletedProcess([], -9)]),
        ):
            with self.subTest(cause=cause), patch("subprocess.run", side_effect=responses):
                with self.assertRaisesRegex(payload.ArtifactError, "imgtool==2.5.0") as error:
                    payload.load_artifact(path)
                self.assertEqual(error.exception.code, "TOOL_FAILED")

    def test_rejects_wrong_public_key_even_after_reindexing(self):
        path, manifest, app = self.publish()
        _, other = self.make_key("unrelated")
        app["mcuboot"]["public_key"] = other.read_text()
        self.assert_invalid_release(path, manifest, "key")

    def test_rejects_damaged_signature_even_after_reindexing(self):
        path, manifest, app = self.publish()
        image = payload.manifest_file(path, app["bin"])
        data = image.read_bytes()
        self.replace_record(path, app["bin"], data[:-1] + bytes([data[-1] ^ 1]))
        self.assert_invalid_release(path, manifest, "signature|verify")

    def test_valid_signature_cannot_cover_different_elf_payload(self):
        path, manifest, app = self.publish()
        other = self.directory / "other.bin"
        raw = (self.build / "fly_app.bin").read_bytes()
        other.write_bytes(bytes([raw[0] ^ 1]) + raw[1:])
        signed = self.directory / "other.signed.bin"
        self.invoke(IMGTOOL, "sign", "-k", self.key, "-v", "1.2.3+4", "--pad-header",
                    "-H", "0x400", "-S", "0x30000", "--align", "8", other, signed)
        self.invoke(IMGTOOL, "verify", "-k", self.public, signed)
        self.replace_record(path, app["bin"], signed.read_bytes())
        self.assert_invalid_release(path, manifest, "ELF")

    def test_rejects_changed_debug_file_even_after_reindexing(self):
        path, manifest, app = self.publish()
        debug = app["symbols"]["debug_file"]
        self.replace_record(path, debug, payload.manifest_file(path, debug).read_bytes() + b"changed")
        self.assert_invalid_release(path, manifest, "debuglink")

    @staticmethod
    def replace_record(path, record, data):
        payload.manifest_file(path, record).write_bytes(data)
        record.update(size=len(data), sha256=sha256(data).hexdigest())

    def assert_invalid_release(self, path, manifest, reason):
        # Recompute outer identity so a stale digest cannot mask the specific failure.
        manifest["artifact_id"] = payload._artifact_id(manifest)
        path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(payload.ArtifactError, reason) as error:
            payload.load_artifact(path)
        self.assertEqual(error.exception.code, "ARTIFACT_MISMATCH")


if __name__ == "__main__":
    unittest.main()
