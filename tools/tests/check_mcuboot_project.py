"""Build the generated MCUboot projects and check their release artifacts without a probe."""

import argparse
import json
import os
import re
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from check_compile_options import check_mcuboot_warnings


SDK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SDK / "tools/python"))
import firmware_payload as payload
from doctor import check_offline
from project_actions import Dispatcher


BOARD = "frdm-mcxn947-core0"
TEMPLATES = ("baremetal-nanosig", "freertos-nanosig")
BUILD_TYPE = "Release"
PRIVATE_MARKER = b"PRIVATE KEY-----"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run(command, *, cwd, env, expected_failure=False):
    command = [str(argument) for argument in command]
    print(" + " + " ".join(command), flush=True)
    result = subprocess.run(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=900)
    require(PRIVATE_MARKER not in result.stdout, "A command printed private PEM material")
    output = result.stdout.decode(errors="replace")
    require((result.returncode != 0) == expected_failure,
            f"Unexpected exit code {result.returncode}: {output[-12000:]}")
    return output


def build(project, env, *arguments, expected_failure=False):
    return run(["./build.sh", "make-img", *arguments, "--build-type", BUILD_TYPE],
               cwd=project, env=env, expected_failure=expected_failure)


def generate(root, env, template, *, enabled, no_tools=False):
    name = template + ("-signed" if enabled else "-plain")
    project = root / name
    arguments = [SDK / "fly.sh", "new", name, "--board", BOARD, "--template", template, "--output", project]
    if enabled:
        arguments.append("--mcuboot")
    if no_tools:
        arguments.append("--no-tools")
    run(arguments, cwd=root, env=env)
    return project


def current(project, target):
    path = payload.find_artifact(project, target, BUILD_TYPE)
    manifest = payload.load_artifact(path)
    archive = payload.find_payload_zip(path, manifest)
    require(archive is not None, f"{target} did not publish a valid common archive")
    return path, manifest, archive


def verify_zip(path, manifest_path, partitions, secret):
    with ZipFile(path) as archive:
        require(archive.testzip() is None, f"Invalid ZIP CRC: {path.name}")
        members = archive.namelist()
        require(len(set(members)) == len(members), f"Duplicate ZIP member: {path.name}")
        require(json.loads(archive.read("manifest.json")) == json.loads(manifest_path.read_bytes()),
                "Manifest changed during export")
        expected_bins = {part["bin"]["path"] for part in partitions.values()}
        require({name for name in members if name.endswith(".bin")} == expected_bins,
                f"Wrong image members in {path.name}")
        for part in partitions.values():
            for record in (part["bin"], *part["symbols"].values()):
                require(archive.read(record["path"]) == payload.manifest_file(manifest_path, record).read_bytes(),
                        f"Archived bytes changed: {record['path']}")
        for name in members:
            data = archive.read(name)
            require(Path(name).name != "private.pem" and PRIVATE_MARKER not in data and secret not in data,
                    f"Private signing material in {name}")


def verify_boot_vectors(binary):
    # Match startup_MCXN947_cm33_core0.S. Renode skips the on-chip ROM.
    require(len(binary) >= 64, "Truncated MCXN947 BOOT vector table")
    for offset in (0x20, 0x24, 0x28, 0x34):
        require(struct.unpack_from("<I", binary, offset)[0] == 0,
                f"MCXN947 BOOT reserved vector at {offset:#x} must be zero")


def signed_release(project, target, version, secret, env, *, boot_kib=64, slot_kib=960):
    path, manifest, archive = current(project, target)
    parts = {part["name"]: part for part in manifest["partitions"]}
    require(set(parts) == ({"APP", "BOOT"} if target == "default" else {"APP"}),
            f"Unexpected partitions for {target}: {sorted(parts)}")
    app = parts["APP"]
    primary = boot_kib * 1024
    require(int(app["address"], 16) == primary and int(app["objcopy"]["load_address"], 16) == primary + 0x400,
            "Signed APP slot or ELF load address changed")
    require(app["bin"]["path"] == "APP.signed.bin"
            and app["mcuboot"]["slot_size"] == app["capacity"] == slot_kib * 1024,
            "The signed APP is missing or has the wrong slot capacity")
    require(app["version"] == f"v{version[0]}.{version[1]}.{version[2]}+{version[3]}",
            f"Wrong APP manifest version: {app['version']}")
    public = project / "boot/public.pem"
    require(app["mcuboot"]["public_key"].strip() == public.read_text().strip(),
            "Archive trust key differs from the generated BOOT trust key")
    signed = payload.manifest_file(path, app["bin"])
    run([env["FLY_MCUBOOT_IMGTOOL"], "verify", "-k", public, signed], cwd=project, env=env)
    image = signed.read_bytes()
    require(struct.unpack_from("<I", image)[0] == 0x96F3B83D, "Wrong MCUboot image magic")
    require(struct.unpack_from("<BBHI", image, 20) == version, "Wrong MCUboot header version")
    header_size, _, body_size = struct.unpack_from("<HHI", image, 8)
    build_dir = project / "build/cmake"
    require(header_size == 0x400 and image[header_size:header_size + body_size] ==
            (build_dir / "fly_app.bin").read_bytes(), "Signed payload differs from the built APP")
    require(image == (build_dir / "app_signed.signed.bin").read_bytes(), "Packaging modified the signed image")
    if "BOOT" in parts:
        boot = parts["BOOT"]
        boot_image = payload.manifest_file(path, boot["bin"]).read_bytes()
        verify_boot_vectors(boot_image)
        require(int(boot["address"], 16) == 0 and boot["capacity"] == primary and "mcuboot" not in boot
                and boot_image == (build_dir / "boot/fly_boot.bin").read_bytes(),
                "Factory BOOT differs from the unmodified linked bootloader")
    require(all({"elf", "debug_file"} <= set(part["symbols"]) for part in parts.values()),
            "BOOT or APP debug symbols are missing")
    verify_zip(archive, path, parts, secret)
    return path, parts, image


def verify_offline_archive(archive_path, manifest_path, partitions, secret):
    verify_zip(archive_path, manifest_path, partitions, secret)
    with ZipFile(archive_path) as archive:
        lines = archive.read("download.jlink").decode().splitlines()
        require([line for line in lines if line.startswith("loadfile ")] ==
                [f'loadfile "{part["bin"]["path"]}" {part["address"]}' for part in partitions.values()],
                "Offline export uses the wrong signed APP or BOOT addresses")
        if "BOOT" not in partitions:
            meta = partitions["APP"]["mcuboot"]
            require(f'// BOOT 0x0 {meta["boot_size"]} {meta["boot_sha256"]}' in lines,
                    "APP-only export did not require the matching installed BOOT")


def write_layout(project, *, boot="64K", slot="auto", storage=None):
    layout = dict(boot=boot, slot=slot, storage=storage or [])
    (project / "partitions.json").write_text(json.dumps(layout), encoding="utf-8")


def verify_layout_overrides(project, env, secret):
    config = project / "partitions.json"
    original = config.read_text(encoding="utf-8")
    write_layout(project, boot="80K")
    build(project, env, "--no-export")
    signed_release(project, "default", (1, 0, 0, 0), secret, env, boot_kib=80, slot_kib=944)

    storage = [{"name": "params", "size": "64K"}, {"name": "logs", "size": "128K"}]
    write_layout(project, storage=storage)
    build(project, env, "--no-export")
    # Bank 1 has 1024 KiB minus the offset sector and 192 KiB user data.
    signed_release(project, "default", (1, 0, 0, 0), secret, env, slot_kib=824)

    write_layout(project, boot="80K", slot="512K", storage=storage)
    for target in ("default", "app-only"):
        result = json.loads(build(project, env, target, "--via", "jlink").strip().splitlines()[-1])
        path, parts, _ = signed_release(project, target, (1, 0, 0, 0), secret, env, boot_kib=80, slot_kib=512)
        verify_offline_archive(Path(result["archive_path"]), path, parts, secret)

    for setting in ({"boot": "81K"}, {"slot": "513K"}, {"slot": "968K"},
                    {"slot": "832K", "storage": storage}, {"storage": [{"name": "params", "size": "1K"}]}):
        write_layout(project, **setting)
        output = run(["cmake", "-S", ".", "-B", "build/cmake"], cwd=project, env=env, expected_failure=True)
        require("partitions.json" in output, f"Unexpected failure rejecting {setting}")
    config.write_text(original, encoding="utf-8")
    build(project, env, "--no-export")
    signed_release(project, "default", (1, 0, 0, 0), secret, env)
    print("MCUboot: automatic and explicit slot size, offline exports, invalid layouts and reset PASS", flush=True)


def verify_generated_signed_project(root, env, template):
    project = generate(root, env, template, enabled=True)
    key = project / ".fly-dev-keys/private.pem"
    secret = key.read_bytes()
    require(PRIVATE_MARKER in secret, "Expected a generated development private key")
    run(["git", "check-ignore", ".fly-dev-keys/private.pem"], cwd=project, env=env)

    (project / "boot/product.c").write_text("int product_revision(void) { return 1; }\n", encoding="utf-8")
    with (project / "boot/CMakeLists.txt").open("a", encoding="utf-8") as boot:
        boot.write('\ntarget_sources(fly_boot PRIVATE product.c)\n')
    entry = project / "boot/main.c"
    source = entry.read_text(encoding="utf-8")
    require("board_boot_run();" in source, "Missing BOOT entry")
    entry.write_text(source.replace("board_boot_run();",
                                    "extern int product_revision(void);\n"
                                    "    if (product_revision() != 1) return 1;\n"
                                    "    board_boot_run();"), encoding="utf-8")
    automatic = json.loads(build(project, env).strip().splitlines()[-1])
    check_mcuboot_warnings(project)
    historical, historical_parts, first_image = signed_release(project, "default", (1, 0, 0, 0), secret, env)
    require(automatic["artifact_id"] == payload.load_artifact(historical)["artifact_id"],
            "Default export did not report the factory artifact")
    exports = project / "image" / BUILD_TYPE
    auto_zip, = exports.glob("*_jlink.zip")
    factory_zip, = exports.glob("*_firmware.zip")
    verify_offline_archive(auto_zip, historical, historical_parts, secret)
    historical_manifest = historical.read_bytes()
    build(project, env, "app-only", "--no-export")
    _, _, app_only = signed_release(project, "app-only", (1, 0, 0, 0), secret, env)
    require(first_image == app_only, "Factory and APP-only archives did not reuse the same signature")

    build(project, dict(env, FLY_APP_VERSION="2.3.4+5"), "--no-export")
    with ZipFile(factory_zip) as archive:
        archive.extractall(root / (template + "-history"))
    historical = root / (template + "-history") / "manifest.json"
    newest, _, next_image = signed_release(project, "default", (2, 3, 4, 5), secret, env)
    require(historical != newest and first_image != next_image and historical.read_bytes() == historical_manifest,
            "The new release replaced or reused the previous signed archive")

    build(project, env, "--no-export")
    retained, _, retained_image = signed_release(project, "default", (2, 3, 4, 5), secret, env)
    require((retained, retained_image) == (newest, next_image),
            "Withdrawing the environment override changed the configured release")
    run(["cmake", "-S", ".", "-B", "build/cmake", "-U", "FLY_APP_VERSION"], cwd=project, env=env)
    build(project, env, "--no-export")
    signed_release(project, "default", (1, 0, 0, 0), secret, env)
    if template == TEMPLATES[0]:
        cmake = project / "CMakeLists.txt"
        original = cmake.read_text(encoding="utf-8")
        raw = original.replace("TARGETS fly_boot app_signed", "TARGETS fly_boot fly_app")
        cmake.write_text(raw, encoding="utf-8")
        failure = run(["cmake", "-S", ".", "-B", "build/cmake"], cwd=project, env=env, expected_failure=True)
        require("requires transformation" in failure, "Unsigned APP was not rejected")
        conflicting = original.replace("BOOT_TARGET fly_boot", "BOOT_TARGET fly_boot SLOT_SIZE 0x1234")
        cmake.write_text(conflicting, encoding="utf-8")
        failure = run(["cmake", "-S", ".", "-B", "build/cmake"], cwd=project, env=env, expected_failure=True)
        require("SLOT_SIZE is provided by BOOT target" in failure, "Ambiguous layout was not diagnosed")
        cmake.write_text(original, encoding="utf-8")
        app_file = project / "app/CMakeLists.txt"
        boot_file = project / "boot/CMakeLists.txt"
        app_original = app_file.read_text(encoding="utf-8")
        boot_original = boot_file.read_text(encoding="utf-8")
        app_file.write_text(app_original.replace('VERSION "1.0.0+0"', 'VERSION "1.2.3+4"'), encoding="utf-8")
        build(project, env, "--no-export")
        _, parts, signed = signed_release(project, "default", (1, 2, 3, 4), secret, env)
        require(parts["BOOT"]["version"] == "v1.0.0", "APP version changed BOOT metadata")
        boot_file.write_text(boot_original.replace('VERSION "1.0.0"', 'VERSION "1.0.1"'), encoding="utf-8")
        build(project, env, "--no-export")
        _, parts, again = signed_release(project, "default", (1, 2, 3, 4), secret, env)
        require(parts["BOOT"]["version"] == "v1.0.1" and signed == again,
                "BOOT version edit changed the signed APP or failed to update BOOT metadata")
        build(project, env, "app-only", "--no-export")
        _, _, app_only = signed_release(project, "app-only", (1, 2, 3, 4), secret, env)
        require(app_only == signed, "APP-only package ignored project version")
        app_file.write_text(app_original, encoding="utf-8")
        boot_file.write_text(boot_original, encoding="utf-8")
        verify_layout_overrides(project, env, secret)

    # Force historical export to recreate the provider ZIP without the private key.
    auto_zip.unlink()
    key.unlink()
    output = build(project, env, "--via", "jlink", "--artifact", historical)
    result = json.loads(output.strip().splitlines()[-1])
    require(result["artifact_id"] == automatic["artifact_id"], "Provider exported a different release")
    require(Path(result["archive_path"]).name == auto_zip.name, "Historical export changed the original ZIP name")
    verify_offline_archive(Path(result["archive_path"]), historical, historical_parts, secret)

    corrupt = root / (template + "-corrupt")
    shutil.copytree(historical.parent, corrupt)
    image = bytearray(first_image)
    image[0x400] ^= 1
    (corrupt / "APP.signed.bin").write_bytes(image)
    output = build(project, env, "--via", "jlink", "--artifact", corrupt / "manifest.json", expected_failure=True)
    require("APP" in output and ("hash" in output.lower() or "sha256" in output.lower()),
            "Corrupt APP was not rejected for its binary digest")
    print(f"{template}: signed BOOT+APP, automatic export, APP-only, cached version and reset, keyless historical export PASS",
          flush=True)


def package_and_check_renode(dispatcher, env, target):
    output = build(dispatcher.project, env, target, "--no-export")
    artifact = json.loads(output.strip().splitlines()[-1])
    action = dispatcher.select("flash-run", "renode")
    return check_offline(dispatcher, action, target=target, input_kind="artifact",
                         input_data={key: artifact[key] for key in ("kind", "manifest_path", "artifact_id")})


def verify_renode_boot(root, env, renode):
    project = root / "signed-sim"
    run([SDK / "fly.sh", "new", project.name, "--board", BOARD, "--template", TEMPLATES[0],
         "--mcuboot", "--pack", "tool/renode", "--output", project], cwd=root, env=env)
    entry = project / "boot/main.c"
    source = entry.read_text(encoding="utf-8")
    entry.write_text('#include "boot_log.h"\n' + source.replace(
        "board_boot_run();", 'boot_log_write("[BOOT] Product startup\\n");\n    board_boot_run();'), encoding="utf-8")
    dispatcher = Dispatcher(project, SDK, build_type=BUILD_TYPE, tools={"renode": str(renode)})
    ready = package_and_check_renode(dispatcher, env, "default")
    require(ready["available"], f"Expected Renode to accept BOOT + APP: {ready}")
    secret = (project / ".fly-dev-keys/private.pem").read_bytes()
    manifest, _, _ = signed_release(project, "default", (1, 0, 0, 0), secret, env)
    options = ["--via", "renode", "--artifact", manifest]
    live = run(["./build.sh", "flash-run", *options, "--tool", f"renode={renode}", "--duration-ms", "4200"],
               cwd=project, env=env)
    replay = run(["./build.sh", "log", *options], cwd=project, env=env)
    for output in (live, replay):
        product = output.find("[BOOT] Product startup")
        verified = output.find("[BOOT] SHA-256 and ECDSA-P256 verified")
        jump = output.find("[BOOT] Jumping to APP at 0x00010400")
        beats = list(re.finditer(r"^\[\s*\d+\.\d+\]\s+\[\s*SYS\]\s+heartbeat$", output, re.MULTILINE))
        require(len(beats) >= 2 and 0 <= product < verified < jump < beats[0].start(),
                f"Expected custom BOOT entry, verification and jump followed by APP heartbeats:\n{output[-3000:]}")
    ready = package_and_check_renode(dispatcher, env, "app-only")
    require(not ready["available"] and any("no installed BOOT" in item["message"] for item in ready["missing"]),
            f"Expected Renode to reject APP-only before launch: {ready}")
    output = run(["./build.sh", "flash-run", "app-only", "--via", "renode", "--tool", f"renode={renode}",
                  "--duration-ms", "100"], cwd=project, env=env, expected_failure=True)
    require("no installed BOOT" in output, f"Unexpected APP-only diagnostic: {output[-1000:]}")
    print("Renode: signed BOOT+APP, verified jump, live and replayed APP heartbeats PASS", flush=True)


def verify_standalone_boot(root, env):
    project = generate(root, env, "baremetal", enabled=True, no_tools=True)
    run(["cmake", "-S", ".", "-B", "build/cmake", f"-DPython3_EXECUTABLE={sys.executable}"],
        cwd=project, env=env)
    # 直接构建 BOOT 不能绕过 SDK 锁定，也不应连带构建 APP。
    for target in ("fly_boot", "fly_app"):
        command = ["cmake", "--build", "build/cmake", "--target", target]
        output = run(command, cwd=project, env=dict(env, FLY_ROOT=str(root / "missing-sdk")),
                     expected_failure=True)
        require("missing-sdk" in output, f"{target} did not reject the changed SDK")
        run(command, cwd=project, env=env)
        if target == "fly_boot":
            require(not (project / "build/cmake/fly_app").exists(), "BOOT unexpectedly built APP")
    build(project, env)
    secret = (project / ".fly-dev-keys/private.pem").read_bytes()
    signed_release(project, "default", (1, 0, 0, 0), secret, env)
    require(not any((project / "image").rglob("*_jlink.zip")), "A tool-free build exported a provider archive")
    for target in ("fly_app", "boot/fly_boot"):
        symbols = run(["arm-none-eabi-objdump", "-t", "build/cmake/" + target], cwd=project, env=env)
        require("_SEGGER_RTT" not in symbols, f"{target} unexpectedly depends on RTT")
        if target == "fly_app":
            require("board_boot_confirm" in symbols and "ns_loop_run" not in symbols,
                    "Bare-metal confirmation must work without NanoSig")
    print("baremetal: signed BOOT+APP without a probe, RTT or NanoSig PASS", flush=True)


def verify_plain_project(root, env):
    env = dict(env, FLY_MCUBOOT_IMGTOOL=str(root / "unavailable-imgtool"))
    project = generate(root, env, TEMPLATES[0], enabled=False)
    build(project, env, "--no-export")
    path, manifest, _ = current(project, "default")
    app, = manifest["partitions"]
    require(app["name"] == "APP" and "mcuboot" not in app and not (project / ".fly-dev-keys").exists(),
            "A plain generated project unexpectedly requires MCUboot")
    require(payload.manifest_file(path, app["bin"]).read_bytes() ==
            (project / "build/cmake/fly_app.bin").read_bytes(), "Plain packaging modified the application BIN")
    with (project / "app/CMakeLists.txt").open("a", encoding="utf-8") as app_file:
        app_file.write('\nset_target_properties(fly_app PROPERTIES OUTPUT_NAME "sensor.$<CONFIG>" SUFFIX ".elf")\n')
    build(project, env, "--no-export")
    directory = project / "build/cmake"
    elf = directory / f"sensor.{BUILD_TYPE}.elf"
    index = json.loads((directory / "actions.json").read_text(encoding="utf-8"))
    require(elf.is_file() and Path(index["elf_path"]) == elf and
            elf.name in (project / ".vscode/launch.json").read_text(encoding="utf-8"),
            "Renamed ELF missing from action index or IDE")
    print("baremetal-nanosig: plain generated build without imgtool or key PASS", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--imgtool", default=os.environ.get("FLY_MCUBOOT_IMGTOOL") or shutil.which("imgtool"),
                        help="path to the official imgtool 2.5.0 executable")
    parser.add_argument("--renode-only", metavar="PATH", help="only test signed BOOT+APP startup with this Renode executable")
    args = parser.parse_args()
    if not args.imgtool:
        parser.error("install imgtool==2.5.0 and pass --imgtool")
    for tool in ("cmake", "git", "arm-none-eabi-gcc", "arm-none-eabi-objcopy", "arm-none-eabi-objdump"):
        require(shutil.which(tool), f"{tool} is required")
    imgtool = str(Path(args.imgtool).resolve())
    env = dict(os.environ, FLY_GUIDANCE="0", FLY_MCUBOOT_IMGTOOL=imgtool)
    env.pop("FLY_MCUBOOT_SIGNING_KEY", None)
    env.pop("FLY_APP_VERSION", None)
    os.environ["FLY_MCUBOOT_IMGTOOL"] = imgtool
    with TemporaryDirectory(prefix="fly-mcuboot-project-") as scratch:
        root = Path(scratch).resolve()
        require(run([imgtool, "version"], cwd=root, env=env).strip() == "2.5.0", "Expected imgtool 2.5.0")
        if args.renode_only:
            renode = shutil.which(args.renode_only)
            require(renode, f"Cannot find Renode executable: {args.renode_only}")
            return verify_renode_boot(root, env, Path(renode).absolute())
        for template in TEMPLATES:
            verify_generated_signed_project(root, env, template)
        verify_standalone_boot(root, env)
        verify_plain_project(root, env)


if __name__ == "__main__":
    main()
