"""Contract and round-trip tests for the common firmware artifact."""

from datetime import datetime, timezone
import errno
from hashlib import sha256
import json
import os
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
import firmware_zip


ARM_GCC = shutil.which("arm-none-eabi-gcc")
ARM_OBJCOPY = shutil.which("arm-none-eabi-objcopy")
# Produced by the schema-1 packager at 841796d, with external APP and BOOT binaries.
LEGACY_ZIP = Path(__file__).with_name("fixtures") / "firmware-schema-v1.zip"
LEGACY_ZIP_SHA = "83321d320de2c77b28d1586422b226073d4e5b7ad29bcae6a3c6867461016847"
LEGACY_ID = "dd6469c7544fc1e50b3ce361a6318c20a9bdfab19f904829d3e22ed022c39508"


class PayloadTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory(prefix="firmware payload ")
        self.addCleanup(scratch.cleanup)
        self.project = Path(scratch.name)
        self.raw = self.project / "linked image.bin"
        self.raw.write_bytes(b"FIRMWARE\0")

    def package(self, *parts, **changes):
        options = {
            "target": "default", "build_type": "Release", "chip": "CHIP",
            "firmware_name": "test", "firmware_parts": parts or (self.part(),),
        }
        options.update(changes)
        return payload.create_payload(self.project, **options)

    def part(self, name="APP", address="0x1000", capacity=160, path=None):
        return f"{name}:0.1.0:{address}:{capacity}:{path or self.raw}"

    def archive(self, result):
        path = Path(result["manifest_path"])
        archive = payload.find_payload_zip(path, payload.load_artifact(path))
        self.assertIsNotNone(archive)
        return archive

    def test_archive_round_trip_with_two_external_partitions(self):
        created = self.package(self.part(), self.part("BOOT", "0x2000"))
        manifest_path = Path(created["manifest_path"])
        self.assertEqual(payload.find_artifact(self.project, "default", "Release"), manifest_path)
        manifest = payload.load_artifact(manifest_path, artifact_id=created["artifact_id"], chip="CHIP",
                                         board_id="board/unrelated", core_id="other",
                                         memories=[{"kind": "flash", "address": 0, "size": 32}])
        self.assertEqual(manifest["schema_version"], 2)
        self.assertTrue({"board_id", "core_id"}.isdisjoint(manifest))
        zip_path = self.archive(created)
        prefix = created["artifact_id"][:12]
        self.assertEqual(zip_path.name, f"test_firmware_Release_default_APP-v0.1.0_BOOT-v0.1.0_{prefix}.zip")
        self.assertEqual(self.package(self.part("BOOT", "0x2000"), self.part()), created)
        with ZipFile(zip_path) as archive:
            extracted = self.project / "published archive"
            archive.extractall(extracted)
        self.raw.unlink()
        self.assertEqual(payload.load_artifact(extracted / "manifest.json"), manifest)
        self.assertEqual([part["name"] for part in manifest["partitions"]], ["APP", "BOOT"])
        for part in manifest["partitions"]:
            self.assertTrue({"board_id", "core_id"}.isdisjoint(part))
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
        archive = self.archive(initial)
        pointer = archive.with_name("CURRENT.json")
        previous = pointer.read_bytes(), archive.read_bytes()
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
        self.assertEqual(list(expected.parent.parent.glob("*.zip")), [archive])
        self.assertEqual((pointer.read_bytes(), archive.read_bytes()), previous)
        payload.load_artifact(expected)

    @unittest.skipIf(os.name == "nt", "The Windows publisher does not try hard links")
    def test_zip_failure_on_no_link_filesystem_keeps_current_artifact(self):
        original = self.package()
        archive = self.archive(original)
        pointer = archive.with_name("CURRENT.json")
        index = self.project / "image" / "CURRENT.json"
        original_bytes = {path: path.read_bytes() for path in (archive, pointer, index)}
        initial_dirs = {path for path in archive.parent.iterdir() if path.is_dir()}
        outside_zip = []

        def copy_claims_name(_staged, destination):
            with ZipFile(destination, "x") as other:
                other.writestr("unrelated.txt", "copied by another program")
            outside_zip.append(destination)
            raise OSError(errno.ENOTSUP, "hard links unavailable")

        self.raw.write_bytes(b"NEW FIRMWARE")
        with patch.object(firmware_zip.os, "link", side_effect=copy_claims_name):
            with self.assertRaises(OSError):
                self.package()

        occupied, = outside_zip
        with ZipFile(occupied) as other:
            self.assertEqual(other.namelist(), ["unrelated.txt"])
        self.assertEqual({path: path.read_bytes() for path in original_bytes}, original_bytes)
        self.assertEqual({path for path in archive.parent.iterdir() if path.is_dir()}, initial_dirs)
        self.assertEqual(payload.find_artifact(self.project, "default", "Release"), Path(original["manifest_path"]))

    def test_same_name_and_versions_keep_different_firmware_zip_files(self):
        first = self.package()
        first_archive = self.archive(first)
        first_contents = first_archive.read_bytes()
        self.raw.write_bytes(b"CHANGED\0")
        second = self.package()
        second_archive = self.archive(second)
        self.assertNotEqual(second["artifact_id"], first["artifact_id"])
        self.assertNotEqual(second_archive, first_archive)
        self.assertTrue(second_archive.name.startswith("test_firmware_Release_default_APP-v0.1.0_"))
        self.assertEqual(first_archive.read_bytes(), first_contents)
        self.assertEqual(self.package(), second)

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
        manifest = current.read_bytes()
        archive = self.archive(repaired)
        archive.unlink()
        os.utime(current.with_name("APP.bin"), (0, 0))
        extra_file = current.with_name("unverified.txt")
        extra_file.write_bytes(b"not part of the firmware artifact")
        self.assertEqual(self.package(), repaired)
        self.assertEqual(self.archive(repaired), archive)
        with ZipFile(archive) as restored:
            self.assertCountEqual(restored.namelist(), ["APP.bin", "manifest.json"])
        archive.write_bytes(b"bad zip")
        pointer = archive.with_name("CURRENT.json")
        before = pointer.read_bytes()
        with patch.object(payload, "_atomic_json", side_effect=OSError("repair interrupted")):
            with self.assertRaisesRegex(OSError, "repair interrupted"):
                self.package()
        self.assertEqual(pointer.read_bytes(), before)
        self.assertEqual(list(archive.parent.glob(f"test*{repaired['artifact_id'][:12]}*.zip")), [archive])
        self.assertEqual(self.package(), repaired)
        self.assertNotEqual(self.archive(repaired), archive)
        self.assertEqual(archive.read_bytes(), b"bad zip")
        self.assertEqual(current.read_bytes(), manifest)
        self.assertEqual(payload.load_artifact(current)["artifact_id"], repaired["artifact_id"])

    def test_repair_rejects_source_changed_after_archive_validation(self):
        first = self.package(self.part(), self.part("BOOT", "0x2000"))
        archive = self.archive(first)
        manifest_path = Path(first["manifest_path"])
        pointer = archive.with_name("CURRENT.json")
        original_pointer = pointer.read_bytes()
        original_manifest = manifest_path.read_bytes()
        archive.unlink()
        zip_write = ZipFile.write
        member_path = manifest_path.with_name("BOOT.bin")
        original_member = member_path.read_bytes()

        def change_during_write(handle, path, arcname):
            if arcname == "BOOT.bin":
                path.write_bytes(bytes([original_member[0] ^ 1]) + original_member[1:])
            return zip_write(handle, path, arcname)

        with patch.object(ZipFile, "write", change_during_write):
            with self.assertRaisesRegex(payload.ArtifactError, "Staged firmware ZIP does not match"):
                self.package(self.part(), self.part("BOOT", "0x2000"))
        self.assertEqual(pointer.read_bytes(), original_pointer)
        self.assertEqual(manifest_path.read_bytes(), original_manifest)
        self.assertFalse(list(archive.parent.glob("*.zip")))
        member_path.write_bytes(original_member)
        self.assertEqual(self.package(self.part(), self.part("BOOT", "0x2000")), first)
        self.assertEqual(self.archive(first), archive)

    def test_legacy_zip_migrates_to_readable_name_without_rewriting_original(self):
        first = self.package()
        path = Path(first["manifest_path"])
        archive = self.archive(first)
        legacy_zip = path.parent.with_suffix(".zip")
        archive.rename(legacy_zip)
        pointer = legacy_zip.with_name("CURRENT.json")
        state = json.loads(pointer.read_bytes())
        state["key"] = "0" * 64
        pointer.write_text(json.dumps(state), encoding="utf-8")
        receipt = self.project / "receipt.json"
        previous = pointer.read_bytes(), legacy_zip.read_bytes(), path.read_bytes()

        self.assertEqual(self.package(receipt=receipt), first)
        machine = json.loads(receipt.read_bytes())
        self.assertEqual(machine, {"artifact_id": first["artifact_id"], "reused": True,
                                   "archive_path": str(archive)})
        upgraded_pointer = json.loads(pointer.read_bytes())
        self.assertNotEqual(upgraded_pointer["key"], state["key"])
        self.assertEqual(upgraded_pointer["zip_sha256"], sha256(archive.read_bytes()).hexdigest())
        self.assertEqual((legacy_zip.read_bytes(), path.read_bytes()), previous[1:])
        archive.unlink()
        self.assertEqual(self.package(receipt=receipt), first)
        self.assertEqual(Path(json.loads(receipt.read_bytes())["archive_path"]), archive)
        self.assertEqual(path.read_bytes(), previous[-1])

    def test_production_change_invalidates_zip_reuse_even_when_raw_inputs_match(self):
        first = self.package()
        old_zip = self.archive(first)
        old_bytes = old_zip.read_bytes()
        pointer = old_zip.with_name("CURRENT.json")
        state = json.loads(pointer.read_bytes())
        state["key"] = "0" * 64
        pointer.write_text(json.dumps(state), encoding="utf-8")
        write_trailer = payload.append_factory_data_to_bin

        def updated_rule(binary, version, name, firmware_name, description):
            write_trailer(binary, version, name, firmware_name, description + " rule2")

        with patch.object(payload, "append_factory_data_to_bin", updated_rule):
            second = self.package()
        self.assertNotEqual(first["artifact_id"], second["artifact_id"])
        source = payload.load_artifact(first["manifest_path"])["partitions"][0]
        updated = payload.load_artifact(second["manifest_path"])["partitions"][0]
        self.assertEqual(source["raw"], updated["raw"])
        self.assertNotEqual(source["bin"]["sha256"], updated["bin"]["sha256"])
        with ZipFile(self.archive(second)) as archive:
            self.assertIn(b" rule2", archive.read("APP.bin"))
        self.assertEqual(old_zip.read_bytes(), old_bytes)

    def test_missing_zip_does_not_repair_through_a_linked_current_directory(self):
        first = self.package()
        archive = self.archive(first)
        manifest = Path(first["manifest_path"])
        relocated = self.project / "relocated"
        manifest.parent.rename(relocated)
        try:
            manifest.parent.symlink_to(relocated, target_is_directory=True)
        except OSError as error:
            self.skipTest(f"Directory symlinks unavailable: {error}")
        archive.unlink()
        second = self.package()
        self.assertNotEqual(second["artifact_id"], first["artifact_id"])
        self.assertEqual(Path(second["manifest_path"]), payload.find_artifact(self.project, "default", "Release"))
        self.assertFalse(archive.exists())
        self.assertEqual(payload.load_artifact(relocated / "manifest.json")["artifact_id"], first["artifact_id"])

    def test_case_only_zip_collision_preserves_other_file(self):
        first = self.package()
        archive = self.archive(first)
        archive.unlink()
        other = archive.with_name(archive.name.upper())
        other.write_bytes(b"other zip")
        self.assertEqual(self.package(), first)
        restored = self.archive(first)
        self.assertNotEqual(restored.name.casefold(), other.name.casefold())
        self.assertIn(first["artifact_id"][:16], restored.name)
        self.assertEqual(other.read_bytes(), b"other zip")
        other.unlink()
        self.assertEqual(self.package(), first)
        self.assertEqual(self.archive(first), restored)

    def test_publish_reuses_matching_unindexed_zip(self):
        fixed_time = datetime(2026, 1, 1, tzinfo=timezone.utc)
        with patch.object(payload, "datetime", wraps=datetime) as clock:
            clock.now.return_value = fixed_time
            first = self.package()
            archive = self.archive(first)
            pointer = archive.with_name("CURRENT.json")
            pointer.unlink()
            shutil.rmtree(Path(first["manifest_path"]).parent)
            digest = sha256(archive.read_bytes()).hexdigest()
            self.assertEqual(self.package(), first)
        self.assertEqual(self.archive(first), archive)
        self.assertEqual(json.loads(pointer.read_bytes())["zip_sha256"], digest)

    def test_consumer_rejects_invalid_references_and_schema(self):
        result = self.package()
        path = Path(result["manifest_path"])
        manifest = payload.load_artifact(path)
        for field, value in (("chip", "other"), ("target", "other"), ("build_type", "Debug")):
            with self.subTest(field=field), self.assertRaises(payload.ArtifactError) as wrong:
                payload.load_artifact(path, **{field: value})
            self.assertEqual(wrong.exception.code, "ARTIFACT_MISMATCH")
        manifest["partitions"][0]["bin"]["path"] = "../APP.bin"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(payload.ArtifactError, "Unsafe archive path"):
            payload.load_artifact(path)
        path.write_text('{"schema_version":1,"schema_version":1}', encoding="utf-8")
        with self.assertRaisesRegex(payload.ArtifactError, "Repeated JSON key"):
            payload.load_artifact(path)

    def test_schema_2_rejects_legacy_fields_and_unknown_versions(self):
        path = Path(self.package()["manifest_path"])
        original = path.read_text(encoding="utf-8")
        for partition, field, value in (
            (False, "board_id", "board/model"),
            (False, "core_id", "core0"),
            (True, "core_id", "core0"),
            (True, "board_id", "board/model"),
            (False, "schema_version", 3),
        ):
            with self.subTest(partition=partition, field=field):
                manifest = json.loads(original)
                item = manifest["partitions"][0] if partition else manifest
                item[field] = value
                manifest["artifact_id"] = payload._artifact_id(manifest)
                path.write_text(json.dumps(manifest), encoding="utf-8")
                with self.assertRaises(payload.ArtifactError):
                    payload.load_artifact(path)

    def extract_legacy(self):
        with ZipFile(LEGACY_ZIP) as archive:
            archive.extractall(self.project)
        return self.project / "manifest.json"

    def test_schema_1_archive_keeps_the_original_id_and_bytes(self):
        path = self.extract_legacy()
        original = path.read_bytes()
        self.assertEqual(sha256(LEGACY_ZIP.read_bytes()).hexdigest(), LEGACY_ZIP_SHA)
        manifest = payload.load_artifact(path, artifact_id=LEGACY_ID, chip="fixture", target="default",
                                         build_type="Release", board_id="board/recipient", core_id="core1",
                                         memories=[{"kind": "flash", "address": 0, "size": 16}])
        self.assertEqual(manifest, json.loads(original))
        self.assertEqual(manifest["schema_version"], 1)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(sha256(LEGACY_ZIP.read_bytes()).hexdigest(), LEGACY_ZIP_SHA)

    def test_schema_1_board_and_core_values_are_opaque_and_part_of_its_id(self):
        path = self.extract_legacy()
        manifest = json.loads(path.read_bytes())
        manifest["board_id"] = "Legacy board nickname"
        manifest["core_id"] = "Legacy image core"
        manifest["partitions"][0]["core_id"] = "Different partition core"

        path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(payload.ArtifactError, "Artifact ID differs"):
            payload.load_artifact(path)

        data = {key: value for key, value in manifest.items() if key != "artifact_id"}
        data["partitions"] = sorted(data["partitions"], key=lambda part: part["name"])
        canonical = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        manifest["artifact_id"] = sha256(canonical).hexdigest()
        path.write_text(json.dumps(manifest), encoding="utf-8")
        self.assertEqual(payload.load_artifact(path), manifest)

        valid = path.read_bytes()
        for partition, key in ((False, "board_id"), (False, "core_id"), (True, "core_id")):
            with self.subTest(partition=partition, key=key):
                data = json.loads(valid)
                fields = data["partitions"][0] if partition else data
                del fields[key]
                data["artifact_id"] = payload._artifact_id(data)
                path.write_text(json.dumps(data), encoding="utf-8")
                with self.assertRaisesRegex(payload.ArtifactError, "expected only the fields"):
                    payload.load_artifact(path)

    def test_schema_1_still_validates_regions_and_binary_hash(self):
        path = self.extract_legacy()
        original = path.read_bytes()
        for index, key, value, diagnostic in (
            (0, "address", "0x90000004", "8-byte aligned"),
            (0, "capacity", 159, "exceeds capacity"),
            (1, "address", "0x90000080", "overlap"),
        ):
            with self.subTest(key=key, value=value):
                manifest = json.loads(original)
                manifest["partitions"][index][key] = value
                manifest["artifact_id"] = payload._artifact_id(manifest)
                path.write_text(json.dumps(manifest), encoding="utf-8")
                with self.assertRaisesRegex(payload.ArtifactError, diagnostic):
                    payload.load_artifact(path)
        path.write_bytes(original)
        part = payload.load_artifact(path)["partitions"][0]
        binary = payload.manifest_file(path, part["bin"])
        binary.write_bytes(binary.read_bytes()[:-1] + b"X")
        with self.assertRaisesRegex(payload.ArtifactError, "hash"):
            payload.load_artifact(path)

    def test_adjacent_partitions_fit_without_overlap(self):
        app = self.part(address="0x1000")
        boot = self.part("BOOT", "0x10a0")
        result = self.package(boot, app)
        path = Path(result["manifest_path"])
        manifest = payload.load_artifact(path)
        bounds = [(int(part["address"], 16), part["capacity"]) for part in manifest["partitions"]]
        self.assertCountEqual(bounds, [(0x1000, 160), (0x10A0, 160)])

        with self.assertRaisesRegex(payload.ArtifactError, "overlap"):
            self.package(app, self.part("BOOT", "0x1098"))
        with self.assertRaisesRegex(ValueError, "was specified more than once"):
            self.package(app, self.part("app", "0x2000"))
        self.assertEqual(payload.find_artifact(self.project, "default", "Release"), path)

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
            "--target", "default", "--build-type", "Release", "--chip", "CHIP",
            "--firmware-name", "test", "--firmware-parts", self.part(),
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
