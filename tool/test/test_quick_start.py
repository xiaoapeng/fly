from pathlib import Path
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from check_quick_start import (
    EnvironmentUnavailable,
    SmokeFailure,
    check_environment,
    command,
    heartbeat_times,
    published_steps,
    require_success,
    verify_run_record,
)


README = Path(__file__).resolve().parents[2] / "README.md"
CRC = "CRC32 0x0123ABCD (OK)\n"


def heartbeat(*timestamps):
    return "".join(f"[ {stamp:.6f}] [ SYS] heartbeat\n" for stamp in timestamps)


class QuickStartTest(unittest.TestCase):
    def test_documented_steps(self):
        create, rounds, file, old, new = published_steps(README.read_text(encoding="utf-8"))
        self.assertIn("--pack tool/renode && cd", create)
        self.assertEqual(rounds[0], rounds[1])
        self.assertEqual(file, "app/biz/heartbeat.c")
        self.assertEqual(old.replace("1000000u", "500000u"), new)

    def test_readme_only_regressions(self):
        readme = README.read_text(encoding="utf-8")
        changes = {
            "broken command": readme.replace("./fly.sh new quick-demo", "./fly.sh make quick-demo", 1),
            "missing pack": readme.replace(" --pack tool/renode && cd ../", " && cd ../", 1),
            "second packaging omitted": readme.replace(
                "<!-- quick-start:rerun -->\nLinux / macOS\n\n```sh\n./build.sh make_img && ",
                "<!-- quick-start:rerun -->\nLinux / macOS\n\n```sh\n", 1),
            "wrong edit path": readme.replace("`app/biz/heartbeat.c`", "`app/main.c`", 1),
        }
        for scenario, changed in changes.items():
            with self.subTest(scenario=scenario), self.assertRaises(SmokeFailure):
                self.assertNotEqual(changed, readme)
                published_steps(changed)

    def test_accepts_complete_heartbeat_sequences(self):
        for period, times in [(1000, range(1000, 6000, 1000)), (500, range(500, 6000, 500))]:
            boot = CRC + heartbeat(*(stamp / 1000 for stamp in times))
            self.assertEqual(heartbeat_times(boot, boot, period, "0x0123abcd"), list(times))

    def test_rejects_partial_or_inconsistent_boot(self):
        valid = CRC + heartbeat(.5, 1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5, 5.5)
        examples = {
            "missing CRC": (valid.replace(CRC, ""), valid),
            "stops after three heartbeats": (CRC + heartbeat(.5, 1, 1.5),) * 2,
            "starts late": (CRC + heartbeat(1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5, 5.5),) * 2,
            "gap before the end": (valid.replace(heartbeat(3), ""),) * 2,
            "terminal and RTT differ": (valid + heartbeat(6), valid),
            "old heartbeat interval": (CRC + heartbeat(1, 2, 3, 4, 5),) * 2,
        }
        for scenario, (terminal, rtt) in examples.items():
            with self.subTest(scenario=scenario), self.assertRaises(SmokeFailure):
                heartbeat_times(terminal, rtt, 500, "0x0123abcd")

    def test_rejects_old_package_and_unfinished_run(self):
        path = Path("/package/current-id/manifest.json")
        source = Path("/run/record.json")
        result = {"record_path": str(source.resolve()), "artifact_id": "current-id", "virtual_ms": 6000}
        record = {"manifest_path": str(path.resolve()), "artifact_id": "current-id", "status": "ok",
                  "exit_code": 0, "provider": "renode", "target": "default", "build_type": "Release",
                  "virtual_ms": 6000, "requested_virtual_ms": 6000}
        verify_run_record(result, record, path.resolve(), source.resolve())
        with self.assertRaisesRegex(SmokeFailure, "Ran old-id"):
            verify_run_record(dict(result, artifact_id="old-id"), dict(record, artifact_id="old-id"),
                              path.resolve(), source.resolve())
        with self.assertRaisesRegex(SmokeFailure, "completion"):
            verify_run_record(result, dict(record, virtual_ms=None), path.resolve(), source.resolve())

    def test_timeout_and_unavailable_environment(self):
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            with patch("check_quick_start.subprocess.run", side_effect=TimeoutExpired("renode", 65)):
                with self.assertRaisesRegex(SmokeFailure, "65 wall-clock seconds"):
                    command("bash", "./build.sh flash-run", directory, directory / "terminal.log", 65)
            with patch("check_quick_start.shutil.which", return_value=None):
                with patch("check_quick_start.subprocess.run", side_effect=FileNotFoundError):
                    with self.assertRaisesRegex(EnvironmentUnavailable, "renode unavailable"):
                        check_environment("bash", directory, directory)
            self.assertTrue((directory / "environment.json").is_file())
        with self.assertRaises(EnvironmentUnavailable):
            require_success(1, "fatal: Could not resolve host", "package.log", downloads_dependencies=True)
        with self.assertRaises(SmokeFailure) as raised:
            require_success(1, "kconfiglib has no matching distribution", "package.log", downloads_dependencies=True)
        self.assertNotIsInstance(raised.exception, EnvironmentUnavailable)
