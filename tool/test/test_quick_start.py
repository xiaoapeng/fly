import json
from pathlib import Path
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from check_quick_start import (
    EnvironmentUnavailable,
    SmokeFailure,
    check_arm_toolchain,
    check_environment,
    check_run,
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
            "extra Bash fence": readme.replace("<!-- /quick-start:create -->",
                                               "```bash\n./fly.sh typo\n```\n<!-- /quick-start:create -->", 1),
        }
        for scenario, changed in changes.items():
            with self.subTest(scenario=scenario), self.assertRaises(SmokeFailure):
                self.assertNotEqual(changed, readme)
                published_steps(changed)

    def test_readme_rejects_extra_gfm_fences(self):
        readme = README.read_text(encoding="utf-8")
        for delimiter in ("`", "~"):
            for count in (3, 4):
                with self.subTest(delimiter=delimiter, closing=count), self.assertRaisesRegex(
                        SmokeFailure, "unexpected command blocks"):
                    extra = f"{delimiter * 3}sh\n./fly.sh typo\n{delimiter * count}\n"
                    changed = readme.replace("<!-- /quick-start:create -->",
                                             f"{extra}<!-- /quick-start:create -->", 1)
                    published_steps(changed)

    def test_readme_rejects_quoted_and_indented_command_blocks(self):
        readme = README.read_text(encoding="utf-8")
        for extra in ("> ```sh\n> ./fly.sh typo\n> ```\n", "    ./fly.sh typo\n", "\t./fly.sh typo\n"):
            with self.subTest(extra=extra), self.assertRaisesRegex(SmokeFailure, "quoted or indented blocks"):
                changed = readme.replace("<!-- /quick-start:create -->",
                                         f"\n{extra}\n<!-- /quick-start:create -->", 1)
                published_steps(changed)

    def test_readme_accepts_documented_command_with_longer_closing_fence(self):
        readme = README.read_text(encoding="utf-8")
        changed = readme.replace("&& cd fly\n```", "&& cd fly\n````", 1)
        self.assertEqual(published_steps(changed), published_steps(readme))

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
            "first heartbeat slightly early": (valid.replace(heartbeat(.5), heartbeat(.479600)),) * 2,
            "fractionally excessive interval": (valid.replace(heartbeat(1), heartbeat(1.020400)),) * 2,
            "sequence differs below rounding precision": (valid, valid.replace(heartbeat(1), heartbeat(1.000001))),
            "terminal and RTT differ": (valid + heartbeat(6), valid),
            "old heartbeat interval": (CRC + heartbeat(1, 2, 3, 4, 5),) * 2,
        }
        for scenario, (terminal, rtt) in examples.items():
            with self.subTest(scenario=scenario), self.assertRaises(SmokeFailure):
                heartbeat_times(terminal, rtt, 500, "0x0123abcd")

    def test_accepts_exact_heartbeat_boundaries(self):
        for start in (.480, .520):
            with self.subTest(start=start):
                timestamps = [start + n * .5 for n in range(11)]
                log = CRC + heartbeat(*timestamps)
                self.assertEqual(heartbeat_times(log, log, 500, "0x0123abcd")[-1], round(timestamps[-1] * 1000))

    def test_wall_time_comes_from_the_renode_process_and_enforces_48_seconds(self):
        with TemporaryDirectory() as temporary:
            directory = Path(temporary).resolve()
            manifest_path = directory / "current-id/manifest.json"
            record_path = directory / "record.json"
            sha = "a" * 64
            partition = {"name": "APP", "address": "0x0", "sha256": sha}
            manifest = {"artifact_id": "current-id", "partitions": [
                {"name": "APP", "address": "0x0", "bin": {"sha256": sha}, "trailer": {"crc32": "0x0123abcd"}}]}
            observed = {"address": "0x0", "final": {"size": 16, "sha256": sha}}
            boot = CRC + heartbeat(*(stamp / 1000 for stamp in range(500, 6000, 500)))
            result = {"record_path": str(record_path), "artifact_id": "current-id", "virtual_ms": 6000,
                      "partitions": [partition]}
            record = {"manifest_path": str(manifest_path), "artifact_id": "current-id", "status": "ok",
                      "exit_code": 0, "provider": "renode", "target": "default", "build_type": "Release",
                      "virtual_ms": 6000, "requested_virtual_ms": 6000, "partitions": [partition]}
            (directory / "run.complete").write_text("6000")
            (directory / "console.log").write_text(f"FLY_BIN_READBACK 0 16 {sha}\n")
            (directory / "rtt.log").write_text(boot)
            terminal = boot + json.dumps(result)
            for passed in (3, 48):
                with self.subTest(seconds=passed):
                    record_path.write_text(json.dumps(dict(record, simulator_wall_seconds=passed)))
                    detail = check_run(terminal, record_path, directory, manifest_path, manifest, observed, 500, 55)
                    self.assertEqual(detail["simulator_wall_seconds"], passed)
            for failed in (None, 48.000001, 49):
                with self.subTest(seconds=failed), self.assertRaisesRegex(SmokeFailure, "at most 48"):
                    record_path.write_text(json.dumps(dict(record, simulator_wall_seconds=failed)))
                    check_run(terminal, record_path, directory, manifest_path, manifest, observed, 500, 55)
            self.assertTrue((directory / "readback.json").is_file())
            self.assertTrue((directory / "rtt.log").is_file())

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
    def test_arm_probe_recognizes_linker_fallback_to_incompatible_newlib(self):
        output = ("/bin/ld: error: arm-check.elf uses VFP register arguments, "
                  "/arm-none-eabi/lib/libc_nano.a(libc_a-atoi.o) does not\n")
        with TemporaryDirectory() as temporary, patch("check_quick_start.command", return_value=(1, output, 0)):
            with self.assertRaisesRegex(EnvironmentUnavailable, "ARM target headers or libraries"):
                check_arm_toolchain("bash", README.parent, Path(temporary), {})

    def test_arm_probe_distinguishes_empty_header_path_from_source_error(self):
        diagnostic = "no include path in which to search for stdint.h"
        for message, expected in ((diagnostic, EnvironmentUnavailable), (f"#error {diagnostic}", SmokeFailure)):
            with self.subTest(message=message), TemporaryDirectory() as temporary:
                output = f"arm-check.c:1:20: error: {message}\n"
                with patch("check_quick_start.command", return_value=(1, output, 0)):
                    with self.assertRaises(expected) as raised:
                        check_arm_toolchain("bash", README.parent, Path(temporary), {})
                self.assertIs(type(raised.exception), expected)

    def test_captured_pip_certificate_diagnostic_distinguishes_fallback_and_build_failures(self):
        install = "Installing Python dependencies in /tmp/fly/.venv\n"
        no_match = ("ERROR: Could not find a version that satisfies the requirement kconfiglib (from versions: none)\n"
                    "ERROR: No matching distribution found for kconfiglib\n")
        tls = ("Could not fetch URL https://127.0.0.1:60580/simple/kconfiglib/: "
               "There was a problem confirming the ssl certificate: ('“127.0.0.1”证书不受信任',) - skipping\n")
        failure = install + tls + no_match
        with self.assertRaisesRegex(EnvironmentUnavailable, "problem confirming the ssl certificate"):
            require_success(1, failure, "package.log", downloads_dependencies=True)
        require_success(0, failure, "package.log", downloads_dependencies=True)
        for output in (install + no_match,
                       failure + "Collecting kconfiglib\nmain.c:1:2: error: syntax error\n",
                       failure + "Could not prepare the SDK Python environment. Using /usr/bin/python3.\n"
                       "CMake Error: Application configuration failed\n"):
            with self.subTest(output=output), self.assertRaises(SmokeFailure) as raised:
                require_success(1, output, "package.log", downloads_dependencies=True)
            self.assertIs(type(raised.exception), SmokeFailure)

    def test_network_failure_requires_dependency_diagnostics(self):
        pip_retry = ("Installing Python dependencies in /tmp/fly/.venv\n"
                     "WARNING: Retrying (Retry(total=4, connect=None)) after connection broken by "
                     "SSLCertVerificationError('[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed')\n")
        pip_failed = pip_retry + "ERROR: No matching distribution found for kconfiglib\n"
        git_connection_failed = ("[fly_fetch_git_project] nanosig: fatal: unable to access 'https://github.com/example/': "
                                 "Failed to connect to github.com port 443 after 0 ms: Could not connect to server")
        compile_error = "main.c:1:2: error: #error Failed to connect to github.com: Could not connect to server"
        for output in ("fatal: Could not resolve host: github.com",
                       git_connection_failed,
                       "[fly_fetch_git_project] nanosig: fatal: unable to access 'https://example.com/': "
                       "SSL certificate problem: unable to get local issuer certificate",
                       pip_failed):
            with self.subTest(output=output), self.assertRaises(EnvironmentUnavailable):
                require_success(1, output, "package.log", downloads_dependencies=True)
        for output in ("ERROR: No matching distribution found for kconfiglib",
                       compile_error,
                       git_connection_failed + "\n" + compile_error,
                       git_connection_failed + "\ncollect2: error: ld returned 1 exit status",
                       "main.c:1:2: error: #error certificate verify failed",
                       "main.c:1:2: error: #error could not resolve host",
                       pip_retry + "main.c:1:2: error: #error certificate verify failed",
                       pip_failed + "Could not prepare the SDK Python environment. Using /usr/bin/python3.\n"
                       "main.c:1:2: error: #error certificate verify failed"):
            with self.subTest(output=output), self.assertRaises(SmokeFailure) as raised:
                require_success(1, output, "package.log", downloads_dependencies=True)
            self.assertNotIsInstance(raised.exception, EnvironmentUnavailable)
