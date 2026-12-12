"""Contract and round-trip tests for the common firmware artifact."""

from hashlib import sha256
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

import firmware_payload as payload


ARM_GCC = shutil.which("arm-none-eabi-gcc")
ARM_OBJCOPY = shutil.which("arm-none-eabi-objcopy")


class PayloadTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory(prefix="firmware payload ")
        self.addCleanup(scratch.cleanup)
        self.project = Path(scratch.name)
        self.raw = self.project / "linked image.bin"
        self.raw.write_bytes(b"FIRMWARE\0")

    def package(self, *parts, **changes):
        options = {
            "target": "default", "build_type": "Release", "board_id": "board/model", "chip": "CHIP",
            "core_id": "core0", "firmware_name": "test", "firmware_parts": parts or (self.part(),),
        }
        options.update(changes)
        return payload.create_payload(self.project, **options)

    def part(self, name="APP", address="0x1000", capacity=160, path=None):
        return f"{name}:0.1.0:{address}:{capacity}:{path or self.raw}"

    def test_archive_round_trip_with_two_external_partitions(self):
        created = self.package(self.part(), self.part("BOOT", "0x2000"))
        manifest_path = Path(created["manifest_path"])
        self.assertEqual(payload.find_artifact(self.project, "default", "Release"), manifest_path)
        manifest = payload.load_artifact(manifest_path, artifact_id=created["artifact_id"])
        with ZipFile(manifest_path.parent.with_suffix(".zip")) as archive:
            extracted = self.project / "published archive"
            archive.extractall(extracted)
        self.raw.unlink()
        self.assertEqual(payload.load_artifact(extracted / "manifest.json"), manifest)
        self.assertEqual([part["name"] for part in manifest["partitions"]], ["APP", "BOOT"])
        for part in manifest["partitions"]:
            self.assertEqual(part["origin"], "external")
            self.assertIsNone(part["symbols"])
            self.assertEqual(part["bin"]["size"], 160)
            trailer = part["trailer"]
            final = payload.manifest_file(manifest_path, part["bin"]).read_bytes()
            position = trailer["offset"] + 16
            end = trailer["offset"] + trailer["size"]
            self.assertEqual(zlib.crc32(final[:position] + b"\xff" * 4 + final[position + 4:end]),
                             int(trailer["crc32"], 16))

    def test_trailer_layout_at_eight_and_sixteen_byte_boundaries(self):
        for raw_size, trailer_offset, final_size in (
            (1, 8, 144), (7, 8, 144), (8, 8, 144), (9, 16, 160),
            (15, 16, 160), (16, 16, 160), (17, 24, 160),
        ):
            with self.subTest(raw_size=raw_size):
                raw = bytes(range(raw_size))
                self.raw.write_bytes(raw)
                spec = f"APP:1.2.3:0x1000:{final_size}:{self.raw}"
                result = self.package(spec)
                path = Path(result["manifest_path"])
                part, = payload.load_artifact(path)["partitions"]
                binary = payload.manifest_file(path, part["bin"]).read_bytes()
                trailer = part["trailer"]
                end = trailer_offset + 132
                self.assertEqual(trailer["offset"], trailer_offset)
                self.assertEqual(trailer["size"], 132)
                self.assertEqual(len(binary), final_size)
                self.assertEqual(binary[:trailer_offset], raw + b"\xff" * (trailer_offset - raw_size))
                self.assertEqual(binary[end:], b"\xff" * (final_size - end))
                magic_a, magic_b, offset, length, crc, version = struct.unpack_from("<6I", binary, trailer_offset)
                self.assertEqual((magic_a, magic_b, offset, length, version),
                                 (0xAA5555AA, 0x88777788, trailer_offset, 132, 0x030201))
                crc_field = trailer_offset + 16
                expected = zlib.crc32(binary[:crc_field] + b"\xff" * 4 + binary[crc_field + 4:end])
                self.assertEqual(crc, expected)
                self.assertEqual(trailer["crc32"], f"0x{crc:08x}")

    def test_consumer_rechecks_trailer_when_manifest_matches_changed_bin(self):
        created = self.package()
        path = Path(created["manifest_path"])
        manifest = payload.load_artifact(path)
        part, = manifest["partitions"]
        binary_path = payload.manifest_file(path, part["bin"])
        original = binary_path.read_bytes()
        offset = part["trailer"]["offset"]
        end = offset + part["trailer"]["size"]
        for position, diagnostic in (
            (part["raw"]["size"], "trailer alignment or padding"),
            (offset, "trailer header"),
            (offset + 16, "trailer CRC"),
            (end, "trailer alignment or padding"),
        ):
            with self.subTest(position=position):
                updated = bytearray(original)
                updated[position] ^= 1
                binary_path.write_bytes(updated)
                part["bin"]["sha256"] = sha256(updated).hexdigest()
                manifest["artifact_id"] = payload._artifact_id(manifest)
                path.write_text(json.dumps(manifest), encoding="utf-8")
                with self.assertRaisesRegex(payload.ArtifactError, diagnostic):
                    payload.load_artifact(path)

    def test_firmware_name_uses_the_full_utf8_byte_field(self):
        name = "飞" * 10 + "01"
        result = self.package(firmware_name=name)
        path = Path(result["manifest_path"])
        manifest = payload.load_artifact(path)
        part, = manifest["partitions"]
        binary = payload.manifest_file(path, part["bin"]).read_bytes()
        name_offset = part["trailer"]["offset"] + 24 + 12
        self.assertEqual(binary[name_offset:name_offset + 32], name.encode("utf-8"))
        self.assertEqual(manifest["firmware_name"], name)
        with self.assertRaisesRegex(payload.ArtifactError, "firmware name must fit in 32 UTF-8 bytes"):
            self.package(firmware_name="飞" * 11)
        self.assertEqual(payload.find_artifact(self.project, "default", "Release"), path)

    def test_existing_artifact_survives_invalid_size_overlap_and_failed_publication(self):
        initial = self.package()
        expected = Path(initial["manifest_path"])
        with self.assertRaises(payload.ArtifactError) as over:
            self.package(self.part(capacity=159))
        self.assertEqual(over.exception.code, "CAPACITY_EXCEEDED")
        with self.assertRaisesRegex(payload.ArtifactError, "overlap"):
            self.package(self.part(), self.part("BOOT", "0x1008"))

        self.raw.write_bytes(b"CHANGED\x00")
        with patch.object(payload, "_atomic_json", side_effect=OSError("publish interrupted")):
            with self.assertRaisesRegex(OSError, "publish interrupted"):
                self.package()
        self.assertEqual(payload.find_artifact(self.project, "default", "Release"), expected)
        self.assertEqual([path for path in expected.parent.parent.glob("*.zip")],
                         [expected.parent.with_suffix(".zip")])
        payload.load_artifact(expected)

    def test_partition_address_must_be_aligned_for_factory_data(self):
        with self.assertRaisesRegex(payload.ArtifactError, "APP.*0x1004.*8-byte aligned"):
            self.package(self.part(address="0x1004"))

        created = self.package(self.part(address="0x1008"))
        path = Path(created["manifest_path"])
        manifest = payload.load_artifact(path)
        manifest["partitions"][0]["address"] = "0x1004"
        manifest["artifact_id"] = payload._artifact_id(manifest)
        path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(payload.ArtifactError, "APP.*0x1004.*8-byte aligned"):
            payload.load_artifact(path)

    def test_cache_hits_then_detects_missing_file_and_corrupt_zip(self):
        first = self.package()
        self.assertEqual(self.package(), first)
        old = Path(first["manifest_path"])
        (old.parent / "APP.bin").unlink()
        repaired = self.package()
        self.assertNotEqual(first, repaired)
        current = Path(repaired["manifest_path"])
        archive = current.parent.with_suffix(".zip")
        archive.write_bytes(b"bad zip")
        self.assertNotEqual(self.package(), repaired)
        self.assertEqual(payload.load_artifact(current)["artifact_id"], repaired["artifact_id"])

    def test_consumer_rejects_invalid_references_and_schema(self):
        result = self.package()
        path = Path(result["manifest_path"])
        manifest = payload.load_artifact(path)
        with self.assertRaises(payload.ArtifactError) as wrong:
            payload.load_artifact(path, core_id="core1")
        self.assertEqual(wrong.exception.code, "ARTIFACT_MISMATCH")
        manifest["partitions"][0]["bin"]["path"] = "../APP.bin"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(payload.ArtifactError, "Unsafe archive path"):
            payload.load_artifact(path)
        path.write_text('{"schema_version":1,"schema_version":1}', encoding="utf-8")
        with self.assertRaisesRegex(payload.ArtifactError, "Repeated JSON key"):
            payload.load_artifact(path)

    def test_declared_board_flash_range_is_enforced_on_both_ends(self):
        regions = [{"kind": "flash", "address": 0x1000, "size": 160}]
        original = self.package(memories=regions)
        manifest = payload.load_artifact(original["manifest_path"], memories=regions)
        self.assertEqual(manifest["partitions"][0]["capacity"], 160)
        with self.assertRaisesRegex(payload.ArtifactError, "exceeds board flash"):
            self.package(self.part(address="0x2000"), memories=regions)
        other = self.package(self.part(address="0x2000"))
        with self.assertRaisesRegex(payload.ArtifactError, "exceeds board flash"):
            payload.load_artifact(other["manifest_path"], memories=regions)

    def test_adjacent_partitions_fit_exactly_within_one_flash_region(self):
        regions = [{"kind": "flash", "address": 0x1000, "size": 320}]
        app = self.part(address="0x1000")
        boot = self.part("BOOT", "0x10a0")
        result = self.package(boot, app, memories=regions)
        path = Path(result["manifest_path"])
        manifest = payload.load_artifact(path, memories=regions)
        bounds = [(int(part["address"], 16), part["capacity"]) for part in manifest["partitions"]]
        self.assertCountEqual(bounds, [(0x1000, 160), (0x10A0, 160)])

        for changed_app, changed_boot, diagnostic in (
            (self.part(address="0xff8"), boot, "exceeds board flash"),
            (app, self.part("BOOT", "0x10a8"), "exceeds board flash"),
            (app, self.part("BOOT", "0x1098"), "overlap"),
        ):
            with self.subTest(app=changed_app, boot=changed_boot):
                with self.assertRaisesRegex(payload.ArtifactError, diagnostic):
                    self.package(changed_boot, changed_app, memories=regions)
        self.assertEqual(payload.find_artifact(self.project, "default", "Release"), path)

    def test_ram_image_requires_explicit_loadable_region(self):
        ram = {"kind": "ram", "address": 0x1000, "size": 160}
        with self.assertRaisesRegex(payload.ArtifactError, "loadable RAM"):
            self.package(memories=[ram])
        regions = [dict(ram, loadable=True)]
        created = self.package(memories=regions)
        manifest = payload.load_artifact(created["manifest_path"], memories=regions)
        self.assertEqual(int(manifest["partitions"][0]["address"], 16), ram["address"])
        with self.assertRaisesRegex(payload.ArtifactError, "loadable RAM"):
            payload.load_artifact(created["manifest_path"], memories=[ram])

    def test_target_and_type_are_distinct_and_current_is_pinned(self):
        release = self.package()
        debug = self.package(build_type="Debug")
        boot = self.package(target="recovery")
        for result, target, build_type in ((release, "default", "Release"), (debug, "default", "Debug"),
                                           (boot, "recovery", "Release")):
            self.assertEqual(payload.find_artifact(self.project, target, build_type),
                             Path(result["manifest_path"]))
        self.assertEqual(self.package(), release)

    def test_concurrent_publication_reuses_one_complete_pair(self):
        command = [
            sys.executable, str(Path(payload.__file__)), "--project-root", str(self.project),
            "--target", "default", "--build-type", "Release", "--board-id", "board/model",
            "--chip", "CHIP", "--core-id", "core0", "--firmware-name", "test", "--firmware-parts", self.part(),
        ]
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as a:
            with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as b:
                first, first_error = a.communicate(timeout=30)
                second, second_error = b.communicate(timeout=30)
                self.assertEqual(a.returncode, 0, first_error)
                self.assertEqual(b.returncode, 0, second_error)
        self.assertEqual(json.loads(first), json.loads(second))
        current = payload.find_artifact(self.project, "default", "Release")
        self.assertEqual(len(list(current.parent.parent.glob("*.zip"))), 1)

    def build_arm_elf(self):
        source = self.project / "firmware.c"
        source.write_text("volatile unsigned initialized = 123;\n"
                          "void entry(void) {for (;;) { initialized++; }}\n", encoding="utf-8")
        linker = self.project / "firmware.ld"
        linker.write_text("ENTRY(entry)\n"
                          "SECTIONS { .text 0x1000 : { *(.text*) }\n"
                          " .data 0x20000000 : AT(0x1100) { *(.data*) } }\n", encoding="utf-8")
        elf = self.project / "firmware.elf"
        debug = self.project / "firmware.debug"
        commands = [
            [ARM_GCC, "-mcpu=cortex-m3", "-mthumb", "-g", "-nostdlib", "-T", linker, source, "-o", elf],
            [ARM_OBJCOPY, "--only-keep-debug", elf, debug],
            [ARM_OBJCOPY, "--strip-debug", elf],
            [ARM_OBJCOPY, f"--add-gnu-debuglink={debug}", elf],
            [ARM_OBJCOPY, *payload.OBJCOPY_ARGS, elf, self.raw],
        ]
        for command in commands:
            subprocess.run(command, check=True, capture_output=True, text=True)
        return elf, debug

    @unittest.skipUnless(ARM_GCC and ARM_OBJCOPY, "ARM GNU toolchain unavailable")
    def test_real_elf_pairs_raw_image_on_both_ends_and_uses_flash_lma(self):
        elf, debug = self.build_arm_elf()
        kwargs = {"symbols": {"APP": (elf, debug)}, "objcopy": ARM_OBJCOPY}
        original = self.package(self.part(capacity=2048), **kwargs)
        with self.assertRaisesRegex(payload.ArtifactError, "load address 0x1000 differs from partition address 0x4000"):
            self.package(self.part(address="0x4000", capacity=2048), **kwargs)
        path = Path(original["manifest_path"])
        manifest = payload.load_artifact(path)
        self.assertEqual(manifest["partitions"][0]["objcopy"]["load_address"], "0x1000")
        packaged_debug = payload.manifest_file(path, manifest["partitions"][0]["symbols"]["debug_file"])
        self.assertEqual(packaged_debug.name, debug.name)
        self.assertEqual(packaged_debug.read_bytes(), debug.read_bytes())
        self.assertIn(b".debug_info", packaged_debug.read_bytes())

        # Recompute the manifest ID so the consumer must inspect ELF LMAs.
        manifest["partitions"][0]["address"] = "0x4000"
        manifest["partitions"][0]["objcopy"]["load_address"] = "0x4000"
        manifest["artifact_id"] = payload._artifact_id(manifest)
        path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaises(payload.ArtifactError) as mismatch:
            payload.load_artifact(path)
        self.assertEqual(mismatch.exception.code, "ARTIFACT_MISMATCH")
        self.assertIn("0x1000", str(mismatch.exception))

    @unittest.skipUnless(ARM_GCC and ARM_OBJCOPY, "ARM GNU toolchain unavailable")
    def test_elf_debuglink_rejects_replaced_symbols_even_with_updated_manifest_hash(self):
        elf, debug = self.build_arm_elf()
        kwargs = {"symbols": {"APP": (elf, debug)}, "objcopy": ARM_OBJCOPY}
        spec = self.part(capacity=2048)
        result = self.package(spec, **kwargs)
        path = Path(result["manifest_path"])
        manifest = payload.load_artifact(path)
        part, = manifest["partitions"]

        replaced = debug.read_bytes() + b"changed after linking"
        debug.write_bytes(replaced)
        with self.assertRaisesRegex(payload.ArtifactError, r"debug CRC.*\.gnu_debuglink") as producer:
            self.package(spec, **kwargs)
        self.assertEqual(producer.exception.code, "ARTIFACT_MISMATCH")
        self.assertEqual(payload.find_artifact(self.project, "default", "Release"), path)

        record = part["symbols"]["debug_file"]
        payload.manifest_file(path, record).write_bytes(replaced)
        record.update(size=len(replaced), sha256=sha256(replaced).hexdigest())
        manifest["artifact_id"] = payload._artifact_id(manifest)
        path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(payload.ArtifactError, r"debug CRC.*\.gnu_debuglink") as consumer:
            payload.load_artifact(path)
        self.assertEqual(consumer.exception.code, "ARTIFACT_MISMATCH")


if __name__ == "__main__":
    unittest.main()
