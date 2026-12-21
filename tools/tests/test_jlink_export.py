"""Verify offline ZIP contents, identity and collision-safe J-Link publication."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from datetime import datetime
from hashlib import sha256
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZIP_STORED, ZipFile, ZipInfo


SDK = Path(__file__).resolve().parents[2]
JLINK = SDK / "templates/tools/jlink"
sys.path.insert(0, str(SDK / "tools/python"))

from firmware_payload import OBJCOPY_ARGS, ArtifactError, boot_requirement, create_payload, load_artifact
from provider_runtime import ProviderError


def _load_provider():
    spec = importlib.util.spec_from_file_location("jlink_flash_actions", JLINK / "flash_actions.py")
    module = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, {"FLY_SDK_DIR": str(SDK)}), patch.object(sys, "path", [str(JLINK), *sys.path]):
        spec.loader.exec_module(module)
    return module


provider = _load_provider()
ARM_GCC = shutil.which("arm-none-eabi-gcc")
ARM_OBJCOPY = shutil.which("arm-none-eabi-objcopy")


class JLinkExportTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="fly jlink ZIP ")
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name).resolve()
        self.request = {"project_root": str(self.project), "target": "default",
                        "build_type": "Release", "sdk_root": str(self.project / "sdk")}
        raw = self.project / "input.bin"
        raw.write_bytes(b"integration fixture")
        result = create_payload(self.project, target="default", build_type="Release", chip="fixture",
                                firmware_name="quick-demo", firmware_parts=[
                                    f"BOOT:1.0.0:0x0:0x1000:{raw}",
                                    f"APP:1.2.3:0x4000:0x1000:{raw}",
                                ])
        self.manifest_path = Path(result["manifest_path"])
        self.manifest = load_artifact(self.manifest_path)
        self.settings = ("MCXN947", "SWD", "4000", "-1,-1")
        self.assets = provider.offline_assets(self.request)
        shutil.copytree(JLINK / "offline", self.assets[0][0].parents[2] / "offline")
        for index, (source, name) in enumerate(self.assets):
            source.parent.mkdir(parents=True, exist_ok=True)
            source.write_text(f"fixture asset {index}: {name}", encoding="utf-8")
            source.chmod(0o755 if source.name == "rtt-shell" else 0o644)

    def export(self, *, settings=None, manifest_path=None, request=None):
        with redirect_stdout(io.StringIO()):
            return provider.export(request or self.request, manifest_path or self.manifest_path,
                                   self.manifest, settings or self.settings)

    def assert_archive(self, result):
        self.assertEqual(set(result), {"artifact_id", "archive_path", "sha256"})
        self.assertEqual(result["artifact_id"], self.manifest["artifact_id"])
        archive = Path(result["archive_path"])
        self.assertTrue(archive.is_absolute())
        self.assertEqual(result["sha256"], sha256(archive.read_bytes()).hexdigest())
        return archive

    def test_export_name_uses_the_selected_manifest_and_has_all_entries(self):
        result = self.export()
        archive = self.assert_archive(result)
        created = datetime.fromisoformat(self.manifest["created_at"].replace("Z", "+00:00"))
        prefix = f"quick-demo_Release_APP-v1.2.3_BOOT-v1.0.0_{created.astimezone():%Y%m%d-%H%M%S}_{self.manifest['artifact_id'][:8]}"
        self.assertEqual(archive, self.manifest_path.with_name(f"{prefix}_jlink.zip"))
        self.assertTrue(self.manifest_path.with_name(f"{prefix}_firmware.zip").is_file())

        with ZipFile(archive) as zipped:
            self.assertIsNone(zipped.testzip())
            expected = {"manifest.json", "APP.bin", "BOOT.bin", "download.jlink",
                        "burn.sh", "log.sh", "burn.bat", "log.bat", "jlink-offline.ps1",
                        "jlink-settings.tsv", "rtt-addresses.tsv"}
            self.assertEqual(set(zipped.namelist()), expected | {name for _, name in self.assets})
            for record in self.manifest["partitions"]:
                member = record["bin"]
                data = zipped.read(member["path"])
                self.assertEqual(data, (self.project / "input.bin").read_bytes())
                self.assertEqual(sha256(data).hexdigest(), member["sha256"])
            self.assertEqual(zipped.read("manifest.json"), self.manifest_path.read_bytes())
            self.assertEqual(zipped.read("rtt-addresses.tsv"), b"")
            digest = sha256(zipped.read("download.jlink")).hexdigest()
            self.assertEqual(zipped.read("jlink-settings.tsv"),
                             b"device\tMCXN947\ninterface\tSWD\nspeed\t4000\nscan_chain\t-1,-1\n"
                             + f"download_sha256\t{digest}\n".encode())
            self.assertIn(b"\r\n", zipped.read("burn.bat"))
            self.assertEqual((zipped.getinfo("burn.sh").external_attr >> 16) & 0o777, 0o755)
            self.assertEqual((zipped.getinfo("burn.bat").external_attr >> 16) & 0o777, 0o644)

        relocated = self.project / "renamed project" / "selected archive"
        shutil.copytree(self.manifest_path.parent, relocated)
        request = dict(self.request, project_root=str(relocated.parent))
        other = self.assert_archive(self.export(manifest_path=relocated / "manifest.json", request=request))
        self.assertEqual(other.name, archive.name)
        self.assertEqual(other.read_bytes(), archive.read_bytes())

    def test_export_omits_attachments_and_preserves_a_valid_offline_manifest(self):
        ota = self.project / "update.ota"
        ota.write_bytes(b"server format")
        create_payload(self.project, target="default", build_type="Release", chip="fixture",
                       firmware_name="quick-demo", files=[ota],
                       firmware_parts=[f"APP:1.2.3:0x4000:0x1000:{self.project / 'input.bin'}"])
        self.manifest = load_artifact(self.manifest_path)
        archive = self.assert_archive(self.export())
        destination = self.project / "offline"
        with ZipFile(archive) as zipped:
            self.assertNotIn(ota.name, zipped.namelist())
            self.assertNotIn(ota.name.encode(), zipped.read("download.jlink"))
            zipped.extractall(destination)
        self.assertIn(b'\n  "partitions": [', (destination / "manifest.json").read_bytes())
        offline = load_artifact(destination / "manifest.json")
        self.assertNotIn("files", offline)
        self.assertEqual(offline["partitions"], self.manifest["partitions"])
        self.assertNotEqual(offline["artifact_id"], self.manifest["artifact_id"])
        self.assertEqual(load_artifact(self.manifest_path)["files"][0]["path"], ota.name)

    def _commander(self):
        fake = self.project / "探针 替身"
        fake.write_text(r"""#!/bin/sh
set -eu
printf '%s\n' "$PWD" "$@" > "$TRACE/args"
printf 'Commander diagnostic\n' >&2
for file do :; done
cp "$file" "$TRACE/commands"
# Commander 8.96 after Ctrl+C during USB connect still reported completion.
echo 'J-Link Command File read successfully.'
echo 'Processing script file...'
echo 'J-Link>r'
echo 'Connecting to J-Link via USB...O.K.'
echo 'Cortex-M33 identified.'
if [ "$MODE" != early ]; then
    while IFS= read -r line; do
        case "$line" in
            loadfile*)
                echo "J-Link>$line"
                echo 'Contents already match'
                if [ "$MODE" = partial ]; then break; fi ;;
            [Ll][Oo][Gg]\ *)
                path=${line#*\"}
                path=${path%\"}
                : > "$path"
                if [ "$MODE" != empty ]; then echo 'log opened' > "$path"; fi ;;
        esac
    done < "$file"
fi
echo 'Script processing completed.'
if [ "$MODE" = interrupt ]; then kill -INT "$PPID"; fi
if [ "$MODE" = error ]; then exit 23; fi
exit 0
""", encoding="ascii")
        fake.chmod(0o755)
        return fake

    def _unpack(self):
        extracted = self.project / "解包 目录"
        with ZipFile(self.assert_archive(self.export())) as zipped:
            zipped.extractall(extracted)
        return extracted

    def _burn(self, extracted, mode):
        env = dict(os.environ, JLINK_EXE=str(self._commander()), TRACE=str(self.project), MODE=mode)
        return subprocess.run(["sh", extracted / "burn.sh"], cwd=self.project, env=env,
                              capture_output=True, text=True, timeout=10)

    def _assert_commands(self):
        lines = (self.project / "commands").read_text().splitlines()
        base = Path(lines[-2].split('"')[1]).parent
        self.assertFalse(base.exists())
        expected = [f'loadfile "{base / part["bin"]["path"]}" {part["address"]}'
                    for part in self.manifest["partitions"]]
        self.assertEqual(lines[:-2], ["r", "h", *expected, "r", "g"])
        self.assertRegex(lines[-2], r'(?i)^log ".+"$')
        self.assertEqual(lines[-1], "qc")

    @unittest.skipIf(os.name == "nt", "POSIX Commander launcher")
    def test_burn_rejects_zero_after_identification_without_loading_firmware(self):
        result = self._burn(self._unpack(), "early")
        self.assertIn("Script processing completed.", result.stdout)
        self.assertNotEqual(result.returncode, 0, (result.stdout, result.stderr))
        self.assertNotIn("verification completed", result.stdout)
        self.assertIn("not confirmed", result.stderr)

    @unittest.skipIf(os.name == "nt", "POSIX Commander launcher")
    def test_partial_empty_and_interrupted_burn_cannot_reuse_prior_success(self):
        extracted = self._unpack()
        self.assertEqual(self._burn(extracted, "ok").returncode, 0)
        (extracted / "completed.log").write_text("old success")
        for mode in ("partial", "empty", "interrupt"):
            with self.subTest(mode=mode):
                result = self._burn(extracted, mode)
                self.assertNotEqual(result.returncode, 0, (result.stdout, result.stderr))
                self.assertNotIn("verification completed", result.stdout)
                if mode == "partial":
                    self.assertEqual(result.stdout.count("J-Link>loadfile"), 1)
        self.assertEqual((extracted / "completed.log").read_text(), "old success")

    @unittest.skipIf(os.name == "nt", "POSIX Commander launcher")
    def test_tampered_download_is_rejected_before_commander(self):
        extracted = self._unpack()
        script = extracted / "download.jlink"
        script.write_bytes(script.read_bytes().replace(b"APP.bin", b"BAD.bin"))
        result = self._burn(extracted, "ok")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("download.jlink", result.stderr)
        self.assertFalse((self.project / "args").exists())

    @unittest.skipIf(os.name == "nt", "POSIX Commander stand-in")
    def test_project_flash_run_confirms_all_partitions_or_reports_failure(self):
        with patch.object(provider, "tool", return_value=self._commander()), redirect_stdout(io.StringIO()):
            for mode, code in (("ok", 0), ("early", 1), ("partial", 1), ("empty", 1), ("error", 23)):
                with self.subTest(mode=mode), patch.dict(os.environ, TRACE=str(self.project), MODE=mode):
                    args = self.request, self.manifest_path, self.manifest, self.settings
                    if code:
                        with self.assertRaises(ProviderError) as failure:
                            provider.flash_run(*args)
                        self.assertEqual(failure.exception.code, "TOOL_FAILED" if mode == "error" else "EXECUTION_ERROR")
                        self.assertEqual(failure.exception.exit_code, code)
                    else:
                        result = provider.flash_run(*args)
                        self.assertEqual(result["artifact_id"], self.manifest["artifact_id"])
                        self.assertEqual({p["name"] for p in result["partitions"]}, {"APP", "BOOT"})
                    self._assert_commands()

    @unittest.skipIf(os.name == "nt", "POSIX Commander launcher")
    def test_posix_burn_from_unicode_path_preserves_commander_result(self):
        extracted = self._unpack()
        launcher = extracted / "burn.sh"
        for code in (0, 23):
            completed = self._burn(extracted, "error" if code else "ok")
            self.assertEqual(completed.returncode, code, completed.stderr)
            args = (self.project / "args").read_text().splitlines()
            self.assertEqual(args[0], str(extracted))
            self.assertEqual(args[1:-1], ["-ExitOnError", "1", "-NoGui", "1", "-AutoConnect", "1",
                                          "-Device", "MCXN947", "-If", "SWD", "-Speed", "4000", "-JTAGConf",
                                          "-1,-1", "-CommandFile"])
            self._assert_commands()
            self.assertIn("Commander diagnostic", completed.stderr)
            self.assertIn("verification completed" if code == 0 else "failed (exit 23)",
                          completed.stdout if code == 0 else completed.stderr)
        missing = subprocess.run(["sh", launcher], cwd=self.project, capture_output=True, text=True,
                                 env=dict(os.environ, JLINK_EXE=str(extracted / "missing")), timeout=10)
        self.assertEqual(missing.returncode, 127)
        self.assertIn("install SEGGER J-Link Commander", missing.stderr)

    @unittest.skipIf(os.name == "nt", "POSIX Commander launcher")
    def test_offline_boot_check_posix_with_trailing_tmp_separator(self):
        if __package__:
            from .test_jlink_offline_windows import FIXTURE, check_offline_burn
        else:
            from test_jlink_offline_windows import FIXTURE, check_offline_burn
        compiler = shutil.which("gcc")
        if not compiler:
            self.skipTest("gcc required for Commander stand-in")
        commander = self.project / "jlink"
        subprocess.run([compiler, "-std=c11", "-x", "c", "-", "-o", commander],
                       input=FIXTURE, text=True, check=True)
        extracted = self._unpack()
        env = dict(os.environ, TMPDIR=str(self.project) + "/", JLINK_EXE=str(commander))
        check_offline_burn(self, extracted, lambda mode: subprocess.run(
            ["sh", extracted / "burn.sh"], cwd=self.project, env=dict(env, FLY_TEST_STOP=mode),
            capture_output=True, text=True, timeout=10))

    def test_signed_package_boot_binding(self):
        digest = sha256(b"BOOT").hexdigest()
        app = dict(name="APP", address="0x10000", bin=dict(size=4000),
                   mcuboot=dict(boot_size=4, boot_sha256=digest, layout="fly:frdm-mcxn947-core0:offset"))
        manifest = dict(chip="MCXN947", partitions=[app])
        self.assertEqual(boot_requirement(manifest), (0, 4, digest))
        with self.assertRaisesRegex(ArtifactError, "Incompatible MCUboot layout"):
            boot_requirement(dict(manifest, chip="other"))
        boot = dict(name="BOOT", address="0x0", bin=dict(size=4, sha256=digest))
        manifest["partitions"].append(boot)
        self.assertIsNone(boot_requirement(manifest))
        app["mcuboot"]["layout"] = "another-board"
        self.assertIsNone(boot_requirement(manifest))
        with self.assertRaisesRegex(ArtifactError, "permits only APP"):
            boot_requirement(dict(manifest, partitions=[app, boot, dict(name="DATA")]))
        boot["bin"]["size"] += 1
        with self.assertRaisesRegex(ArtifactError, "different BOOT"):
            boot_requirement(manifest)

    def test_unverifiable_app_only_is_exportable_without_programming_commands(self):
        for meta in ({"version": "1.0.0"}, dict(layout="unknown", boot_size=4, boot_sha256=sha256(b"BOOT").hexdigest())):
            with self.subTest(meta=meta), patch.object(provider, "run_child") as child:
                app = dict(name="APP", address="0x10000", mcuboot=meta,
                           bin=dict(path="APP.signed.bin", size=4, sha256=sha256(b"test").hexdigest()))
                manifest = dict(chip="MCXN947", partitions=[app])
                commands = provider._offline_commands([app], boot_requirement(manifest))
                self.assertTrue(commands.startswith("qc\n// BOOT unavailable\n"))
                self.assertNotIn("loadfile", commands)
                with self.assertRaisesRegex(ProviderError, "Cannot verify APP-only BOOT binding"):
                    provider.flash_run(self.request, self.manifest_path, manifest, self.settings)
                child.assert_not_called()

    def test_app_only_reads_boot_once_then_programs_verified_copy(self):
        app = next(part.copy() for part in self.manifest["partitions"] if part["name"] == "APP")
        app.update(address="0x10000", mcuboot=dict(boot_size=4, boot_sha256=sha256(b"BOOT").hexdigest(),
                                                 layout="fly:frdm-mcxn947-core0:offset"))
        manifest = dict(self.manifest, chip="MCXN947", partitions=[app])

        def commander(args, stdout=None):
            script = Path(args[-1])
            lines = script.read_text().splitlines()
            if stdout is not None:
                stdout.write(b"S/N: 1234\n")
                boot = script.parent / "installed-boot"
                self.assertEqual(lines, [f'SaveBin "{boot}", 0x0, 0x4', "qc"])
                boot.write_bytes(installed)
                (self.manifest_path.parent / "APP.bin").write_bytes(b"replaced")
                return 0
            self.assertEqual(args[args.index("-SelectEmuBySN") + 1], "1234")
            image = script.parent / "APP.bin"
            self.assertEqual(lines[:-2], ["r", "h", f'loadfile "{image}" 0x10000', "r", "g"])
            self.assertEqual(image.read_bytes(), b"integration fixture")
            (script.parent / "completed.log").write_text("ok")
            return 0

        for installed in (b"bad", b"oops", b"BOOT"):
            with self.subTest(installed=installed), patch.object(provider, "tool", return_value=Path(sys.executable)), \
                    patch.object(provider, "run_child", side_effect=commander) as child, redirect_stdout(io.StringIO()):
                (self.manifest_path.parent / "APP.bin").write_bytes(b"integration fixture")
                if installed == b"BOOT":
                    provider.flash_run(self.request, self.manifest_path, manifest, self.settings)
                    self.assertEqual(child.call_count, 2)
                else:
                    with self.assertRaisesRegex(ProviderError, "matching BOOT"):
                        provider.flash_run(self.request, self.manifest_path, manifest, self.settings)
                    self.assertEqual(child.call_count, 1)

    def test_mcx_reflashes_native_app_with_data_in_the_secondary_slot(self):
        native = struct.pack("<II", 0x2004e000, 0x47d)
        raw = self.project / "native.bin"
        raw.write_bytes(native + bytes(0x480 - len(native)))
        data = self.project / "data.bin"
        data.write_bytes(b"Z" * 0x2000)
        result = create_payload(
            self.project, target="default", build_type="Release", chip="MCXN947",
            firmware_name="native-app", firmware_parts=[
                f"APP:1.0.0:0x0:0xc0000:{raw}", f"DATA:1.0.0:0x130000:0x2000:{data}",
            ],
        )
        path = Path(result["manifest_path"])
        manifest = load_artifact(path)
        flash = bytearray(b"\xff" * 0x132000)
        loads = []

        def readback(address, length):
            if address < len(flash):
                return flash[address:address + length]
            return bytes(length)

        def commander(args, stdout=None):
            self.assertIsNone(stdout)
            self.assertNotRegex(Path(args[-1]).read_text(), "SaveBin|VerifyBin|erase")
            for line in Path(args[-1]).read_text().splitlines():
                if '"' not in line:
                    continue
                command, filename, suffix = line.split('"')
                file = Path(filename)
                fields = [int(field, 16) for field in suffix.lstrip(", ").split(",") if field.strip()]
                if command == "loadfile ":
                    address = fields[0]
                    data = file.read_bytes()
                    flash[address:address + len(data)] = data
                    loads.append(address)
                elif command == "Log ":
                    file.write_text("completed")
            return 0

        with patch.object(provider, "tool", return_value=Path(sys.executable)), patch.object(
                provider, "run_child", side_effect=commander), redirect_stdout(io.StringIO()):
            for _ in range(2):
                provider.flash_run(self.request, path, manifest, self.settings)
                for part in manifest["partitions"]:
                    address = int(part["address"], 16)
                    self.assertEqual(sha256(readback(address, part["bin"]["size"])).hexdigest(), part["bin"]["sha256"])
        self.assertEqual(loads, [0, 0x130000] * 2)

    def _build_rtt_elf(self, name, flash, rtt, *, strip_all=False, section_flags="aw"):
        build = self.project / "build"
        build.mkdir(exist_ok=True)
        source = build / f"{name}.s"
        source.write_text(".thumb\n.text\n.global entry\nentry: b .\n"
                          f'.section .rtt,"{section_flags}",%nobits\n.global _SEGGER_RTT\n'
                          ".type _SEGGER_RTT, %object\n_SEGGER_RTT: .space 32\n", encoding="utf-8")
        script = build / f"{name}.ld"
        script.write_text(f"ENTRY(entry)\nSECTIONS {{ .text {flash:#x} : {{ *(.text) }}\n"
                          f" .rtt {rtt:#x} (NOLOAD) : {{ *(.rtt) }} }}\n", encoding="utf-8")
        elf, debug, raw = (build / f"{name}.{suffix}" for suffix in ("elf", "debug", "bin"))
        commands = [
            [ARM_GCC, "-mcpu=cortex-m3", "-mthumb", "-g", "-nostdlib", "-T", script, source, "-o", elf],
            [ARM_OBJCOPY, "--only-keep-debug", elf, debug],
            [ARM_OBJCOPY, "--strip-all" if strip_all else "--strip-debug", elf],
            [ARM_OBJCOPY, f"--add-gnu-debuglink={debug}", elf],
            [ARM_OBJCOPY, *OBJCOPY_ARGS, elf, raw],
        ]
        for command in commands:
            subprocess.run(command, check=True, capture_output=True, text=True)
        return raw, elf, debug

    @unittest.skipUnless(ARM_GCC and ARM_OBJCOPY, "ARM GNU toolchain unavailable")
    def test_rtt_table_uses_only_selected_archived_elf_and_debug_pair(self):
        def package(app_rtt):
            raw_app, elf_app, debug_app = self._build_rtt_elf("app", 0, app_rtt)
            raw_boot, elf_boot, debug_boot = self._build_rtt_elf("boot", 0x4000, 0x20002100, strip_all=True)
            return create_payload(
                self.project, target="default", build_type="Release", chip="fixture",
                firmware_name="archived-rtt", firmware_parts=[
                    f"APP:1.2.3:0x0:0x2000:{raw_app}", f"BOOT:1.0.0:0x4000:0x2000:{raw_boot}"],
                symbols={"APP": (elf_app, debug_app), "BOOT": (elf_boot, debug_boot)}, objcopy=ARM_OBJCOPY)

        old = package(0x20001000)
        archived = self.project / "extracted"
        old_zip, = self.manifest_path.parent.glob("archived-rtt_*_firmware.zip")
        with ZipFile(old_zip) as zipped:
            zipped.extractall(archived)
        old["manifest_path"] = str(archived / "manifest.json")
        current = package(0x20001800)
        self.assertNotEqual(old["artifact_id"], current["artifact_id"])
        shutil.rmtree(self.project / "build")
        for result, app_rtt in ((current, b"0x20001800"), (old, b"0x20001000")):
            path = Path(result["manifest_path"])
            self.manifest = load_artifact(path)
            archive = self.assert_archive(self.export(manifest_path=path))
            with ZipFile(archive) as zipped:
                self.assertEqual(zipped.read("rtt-addresses.tsv"),
                                 b"APP\tv1.2.3\t" + app_rtt + b"\nBOOT\tv1.0.0\t0x20002100\n")

    @unittest.skipUnless(ARM_GCC and ARM_OBJCOPY, "ARM GNU toolchain unavailable")
    def test_rtt_table_skips_flash_and_read_only_symbols(self):
        raw_boot, elf_boot, debug_boot = self._build_rtt_elf(
            "boot", 0x08004000, 0x20004100, section_flags="a")
        for app_rtt, expected in ((0x08001000, b""), (0x20001000, b"APP\tv1.2.3\t0x20001000\n")):
            with self.subTest(app_rtt=hex(app_rtt)):
                raw_app, elf_app, debug_app = self._build_rtt_elf("app", 0x08000000, app_rtt)
                result = create_payload(
                    self.project, target="default", build_type="Release", chip="fixture",
                    firmware_name="segger-placements", firmware_parts=[
                        f"APP:1.2.3:0x08000000:0x2000:{raw_app}",
                        f"BOOT:1.0.0:0x08004000:0x2000:{raw_boot}"],
                    symbols={"APP": (elf_app, debug_app), "BOOT": (elf_boot, debug_boot)}, objcopy=ARM_OBJCOPY)
                manifest_path = Path(result["manifest_path"])
                self.manifest = load_artifact(manifest_path)
                archive = self.assert_archive(self.export(manifest_path=manifest_path))
                with ZipFile(archive) as zipped:
                    self.assertEqual(zipped.read("rtt-addresses.tsv"), expected)
                    self.assertIn(b"APP.bin", zipped.read("download.jlink"))
                    self.assertIn(b"BOOT.bin", zipped.read("download.jlink"))

    def test_reuse_ignores_timestamps_and_compression_without_replacing_zip(self):
        first = self.assert_archive(self.export())
        temporary = first.with_name("rewritten.zip")
        with ZipFile(first) as original, ZipFile(temporary, "w", ZIP_STORED) as rewritten:
            for member in reversed(original.infolist()):
                entry = ZipInfo(member.filename, date_time=(2020, 1, 1, 0, 0, 0))
                entry.create_system = member.create_system
                entry.external_attr = member.external_attr
                rewritten.writestr(entry, original.read(member))
        os.replace(temporary, first)
        source, _ = self.assets[0]
        os.utime(source, (1_600_000_000, 1_600_000_000))
        existing = first.read_bytes()
        self.assertEqual(self.assert_archive(self.export()), first)
        self.assertEqual(first.read_bytes(), existing)

    def test_script_and_asset_changes_create_separate_exports(self):
        original = self.assert_archive(self.export())
        original_bytes = original.read_bytes()
        new_settings = ("MCXN947", "SWD", "8000", "-1,-1")
        changed_settings = self.assert_archive(self.export(settings=new_settings))
        source, _ = self.assets[0]
        source.write_bytes(b"changed tool")
        changed_asset = self.assert_archive(self.export(settings=new_settings))
        self.assertEqual(len({original, changed_settings, changed_asset}), 3)
        self.assertEqual(original.read_bytes(), original_bytes)
        with ZipFile(changed_settings) as zipped:
            self.assertIn(b"speed\t8000", zipped.read("jlink-settings.tsv"))
        with ZipFile(changed_asset) as zipped:
            self.assertEqual(zipped.read(self.assets[0][1]), b"changed tool")

    @unittest.skipIf(os.name == "nt", "Windows does not report Unix execute bits")
    def test_asset_permission_changes_create_separate_exports(self):
        original = self.assert_archive(self.export())
        source, name = self.assets[0]
        source.chmod(0o644)
        changed = self.assert_archive(self.export())
        self.assertNotEqual(original, changed)
        with ZipFile(original) as first, ZipFile(changed) as second:
            self.assertEqual(first.read(name), second.read(name))
            self.assertEqual((first.getinfo(name).external_attr >> 16) & 0o777, 0o755)
            self.assertEqual((second.getinfo(name).external_attr >> 16) & 0o777, 0o644)

    @unittest.skipIf(os.name == "nt", "Portable ZIP comparison needs controlled POSIX chmod")
    def test_read_write_bits_and_windows_fallback_leave_export_identity_unchanged(self):
        for source, _ in self.assets:
            source.chmod(0o711 if source.name == "rtt-shell" else 0o700)
        with patch.object(provider, "system", return_value="Darwin"):
            original = self.assert_archive(self.export())
        with ZipFile(original) as zipped:
            for source, name in self.assets:
                self.assertEqual((zipped.getinfo(name).external_attr >> 16) & 0o777,
                                 0o755 if source.name == "rtt-shell" else 0o644)

        for source, _ in self.assets:
            source.chmod(0o666)
        second = dict(self.request, project_root=str(self.project / "windows export"))
        with patch.object(provider, "system", return_value="Windows"):
            windows = self.assert_archive(self.export(request=second))
        self.assertEqual(original.name, windows.name)
        self.assertEqual(original.read_bytes(), windows.read_bytes())

    def test_asset_turning_into_an_lfs_pointer_after_preflight_is_rejected(self):
        original = self.assert_archive(self.export())
        previous = original.read_bytes()
        current_manifest = self.manifest_path.read_bytes()
        victim, entry = self.assets[0]
        asset = victim.read_bytes()
        preflight = provider.materialized
        amended = ("MCXN947", "SWD", "8000", "-1,-1")

        def replace_after_check(source):
            ready = preflight(source)
            if source == victim and ready:
                victim.write_bytes(b"version https://git-lfs.github.com/spec/v1\n"
                                   b"oid sha256:" + b"a" * 64 + b"\nsize 9\n")
            return ready

        with patch.object(provider, "materialized", side_effect=replace_after_check):
            with self.assertRaisesRegex(ProviderError, "is empty or an LFS pointer") as failed:
                self.export(settings=amended)
        self.assertEqual(failed.exception.code, "TOOL_MISSING")
        self.assertEqual(list(original.parent.glob("*_jlink.zip")), [original])
        self.assertFalse(list(original.parent.glob(".export-*")))
        self.assertEqual(original.read_bytes(), previous)
        self.assertEqual(self.manifest_path.read_bytes(), current_manifest)

        victim.write_bytes(asset)
        restored = self.assert_archive(self.export(settings=amended))
        with ZipFile(restored) as zipped:
            self.assertEqual(zipped.read(entry), asset)
        self.assertEqual(original.read_bytes(), previous)

    def test_asset_truncated_after_opening_is_not_exported(self):
        victim, _ = self.assets[0]
        asset = b"A" * (2 * 1024 * 1024)
        victim.write_bytes(asset)
        original = self.assert_archive(self.export())
        previous = original.read_bytes()
        current_manifest = self.manifest_path.read_bytes()
        copy_file = provider.shutil.copyfileobj

        def truncate_then_copy(stream, destination):
            if Path(stream.name) == victim:
                self.assertEqual(stream.tell(), 80)  # The valid tool header was already read.
                with victim.open("r+b") as changing:
                    changing.truncate(128 * 1024)
            return copy_file(stream, destination)

        with patch.object(provider.shutil, "copyfileobj", side_effect=truncate_then_copy):
            with self.assertRaisesRegex(ProviderError, "rtt-shell changed") as failed:
                self.export()
        self.assertEqual(failed.exception.code, "ARTIFACT_MISMATCH")
        self.assertEqual(list(original.parent.glob("*_jlink.zip")), [original])
        self.assertFalse(list(original.parent.glob(".export-*")))
        self.assertEqual(original.read_bytes(), previous)
        self.assertEqual(self.manifest_path.read_bytes(), current_manifest)

        victim.write_bytes(asset)
        self.assertEqual(self.assert_archive(self.export()), original)
        self.assertEqual(original.read_bytes(), previous)

    def test_missing_zip_restores_original_name_and_corrupt_name_is_not_overwritten(self):
        first = self.assert_archive(self.export())
        first.unlink()
        self.assertEqual(self.assert_archive(self.export()), first)
        first.write_bytes(b"possibly another damaged export")
        recovered = self.assert_archive(self.export())
        self.assertNotEqual(first, recovered)
        self.assertEqual(self.assert_archive(self.export()), recovered)
        self.assertEqual(first.read_bytes(), b"possibly another damaged export")

    def test_encrypted_and_unsupported_occupied_zips_are_preserved(self):
        first = self.assert_archive(self.export())
        equivalent = first.read_bytes()
        for local_offset, central_offset, value, error in (
                (6, 8, 1, RuntimeError), (8, 10, 99, NotImplementedError)):
            with self.subTest(error=error):
                broken = bytearray(equivalent)
                local = broken.index(b"PK\x03\x04")
                central = broken.index(b"PK\x01\x02")
                struct.pack_into("<H", broken, local + local_offset, value)
                struct.pack_into("<H", broken, central + central_offset, value)
                first.write_bytes(broken)
                with ZipFile(first) as zipped, self.assertRaises(error):
                    zipped.read("manifest.json")

                recovered = self.assert_archive(self.export())
                self.assertNotEqual(first, recovered)
                self.assertEqual(first.read_bytes(), bytes(broken))

    def test_concurrent_exports_preserve_distinct_variants(self):
        first = self.settings
        second = ("MCXN947", "SWD", "8000", "-1,-1")
        with redirect_stdout(io.StringIO()), ThreadPoolExecutor(max_workers=4) as executor:
            outcomes = list(executor.map(lambda settings: provider.export(
                self.request, self.manifest_path, self.manifest, settings), [first, second] * 2))
        archives = [self.assert_archive(result) for result in outcomes]
        self.assertEqual(archives[0], archives[2])
        self.assertEqual(archives[1], archives[3])
        self.assertNotEqual(archives[0], archives[1])
        self.assertEqual(set(archives[0].parent.glob("*_jlink.zip")), set(archives))

    def test_failed_publication_preserves_previous_export_and_current_firmware(self):
        first = self.assert_archive(self.export())
        previous = first.read_bytes()
        current_manifest = self.manifest_path.read_bytes()
        amended = ("MCXN947", "SWD", "8000", "-1,-1")
        with patch.object(provider, "publish_new_zip", side_effect=OSError("export blocked")):
            with self.assertRaisesRegex(OSError, "export blocked"):
                self.export(settings=amended)
        self.assertEqual(list(first.parent.glob("*_jlink.zip")), [first])
        self.assertFalse(list(first.parent.glob(".export-*")))
        self.assertEqual(first.read_bytes(), previous)
        self.assertEqual(self.manifest_path.read_bytes(), current_manifest)
        self.assertNotEqual(self.assert_archive(self.export(settings=amended)), first)

    def test_zip_inserted_after_selection_is_not_reported_as_an_export(self):
        original = self.assert_archive(self.export())
        previous = original.read_bytes()
        selector = provider.select_zip_path
        occupied = {}
        amended = ("MCXN947", "SWD", "8000", "-1,-1")

        def insert_zip(*args, **kwargs):
            candidate = selector(*args, **kwargs)
            with ZipFile(candidate, "x") as zipped:
                zipped.writestr("unrelated.txt", "appeared after selection")
            occupied[candidate] = candidate.read_bytes()
            return candidate

        with patch.object(provider, "select_zip_path", side_effect=insert_zip):
            with self.assertRaises(FileExistsError):
                self.export(settings=amended)
        collision, = occupied
        self.assertEqual(original.read_bytes(), previous)
        self.assertEqual(collision.read_bytes(), occupied[collision])

        retried = self.assert_archive(self.export(settings=amended))
        self.assertNotIn(retried, {original, collision})
        self.assertEqual(collision.read_bytes(), occupied[collision])
        with ZipFile(retried) as zipped:
            self.assertNotIn("unrelated.txt", zipped.namelist())
            self.assertIn(b"speed\t8000", zipped.read("jlink-settings.tsv"))

    def test_manifest_changed_after_validation_is_not_exported(self):
        first = self.assert_archive(self.export())
        previous = first.read_bytes()
        verified = self.manifest_path.read_bytes()
        content = json.loads(verified)
        dirty = content["source"]["dirty"]
        content["source"]["dirty"] = int(dirty)

        for rewritten, expected_code in (
                (json.dumps(content).encode(), "ARTIFACT_MISMATCH"),
                (verified.replace(b'"dirty":', b'"dirty":0,"dirty":'), "ARTIFACT_INVALID")):
            with self.subTest(code=expected_code):
                self.assertNotEqual(rewritten, verified)
                self.manifest_path.write_bytes(rewritten)
                with self.assertRaises(ArtifactError) as failed:
                    self.export()
                self.assertEqual(failed.exception.code, expected_code)
                self.assertEqual(list(first.parent.glob("*_jlink.zip")), [first])
                self.assertEqual(first.read_bytes(), previous)
                self.assertFalse(list(first.parent.glob(".export-*")))

        self.manifest_path.write_bytes(verified)
        self.assertEqual(self.assert_archive(self.export()), first)
        self.assertEqual(first.read_bytes(), previous)

    def test_firmware_changed_after_validation_is_not_exported(self):
        first = self.assert_archive(self.export())
        previous = first.read_bytes()
        (self.manifest_path.parent / "APP.bin").write_bytes(b"wrong app")
        with self.assertRaisesRegex(ProviderError, "APP.bin changed") as failed:
            self.export()
        self.assertEqual(failed.exception.code, "ARTIFACT_MISMATCH")
        self.assertEqual(list(first.parent.glob("*_jlink.zip")), [first])
        self.assertEqual(first.read_bytes(), previous)


if __name__ == "__main__":
    unittest.main()
