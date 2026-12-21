"""Exercise aggregate, selected and transitive components on one generated FRDM application."""

from pathlib import Path
from tempfile import TemporaryDirectory

from check_standalone_projects import FRDM_BOARD, entrypoint, run


def main():
    sdk = Path(__file__).resolve().parents[2]
    with TemporaryDirectory(prefix="fly component links ") as directory:
        project = Path(directory) / "component-test"
        run(entrypoint(sdk, "fly", "new", project.name, "--board", FRDM_BOARD, "--output", str(project),
                       "--template", "freertos-nanosig", "--pack", "support/mcuboot-shell", "--pack", "tool/jlink"), sdk)
        def components():
            output = run(entrypoint(project, "build", "components"), project)
            return {line.strip() for line in output.splitlines() if line.strip().startswith("fly::")}

        expected = {"fly::board", "fly::packages", "fly::freertos", "fly::nanosig",
                    "fly::rtt", "fly::nsshell", "fly::mcuboot-shell", "fly::mcuboot-app"}
        registered = components()
        if not expected <= registered or (project / "image/Release/manifest.json").exists():
            raise RuntimeError(f"Unexpected component query result: {registered}")

        cmake = project / "app/CMakeLists.txt"
        original = cmake.read_text(encoding="utf-8")
        if original.count("fly::packages") != 1:
            raise RuntimeError("Expected an explicit component selection in app/CMakeLists.txt")

        cmake.write_text(original.replace("fly::mcuboot-app", ""), encoding="utf-8")
        try:
            components()
        except RuntimeError as error:
            if "link fly::mcuboot-app" not in str(error):
                raise
        else:
            raise RuntimeError("Missing MCUboot APP dependency was accepted")

        # 增删用户注册的组件，查询不能沿用上一次配置的结果。
        cmake.write_text(original + "\nadd_library(extra INTERFACE)\nfly_register_package_library(extra)\n",
                         encoding="utf-8")
        if components() != registered | {"fly::extra"}:
            raise RuntimeError("Missing application component")
        cmake.write_text(original, encoding="utf-8")
        if components() != registered:
            raise RuntimeError("Stale application component")

        # 固定 Kconfig，仅改变 APP 链接的组件。fw 命令通过注册段生效，业务源码不直接引用它。
        for selection, expect_fw in (
                ("fly::packages", True),
                ("fly::freertos fly::nanosig fly::rtt fly::nsshell", False),
                ("fly::mcuboot-shell", True)):
            cmake.write_text(original.replace("fly::packages", selection), encoding="utf-8")
            run(entrypoint(project, "build", "make-img", "--build-type", "MinSizeRel", "--no-export"), project)
            image = (project / "image/MinSizeRel/APP.signed.bin").read_bytes()
            if (b"@FW " in image) != expect_fw:
                raise RuntimeError(f"{selection}: incorrect MCUboot shell registration in signed APP")
            print(f"{selection}: signed APP link and shell registration PASS", flush=True)


if __name__ == "__main__":
    main()
