"""Upgrade a cloned, customized MCUboot application without regenerating it."""

import argparse
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from check_mcuboot_project import SDK, build, current, generate, require, signed_release, write_layout
from check_standalone_projects import commit, run


def sdk_revisions(origin):
    run(["git", "init", "-q", str(origin)], origin.parent)
    for name in ("fly.sh", "Kconfig", ".gitignore"):
        shutil.copy2(SDK / name, origin)
    for name in ("arch", "cmake", "packages", "templates", "tools/python"):
        shutil.copytree(SDK / name, origin / name, ignore=shutil.ignore_patterns("__pycache__", "assets"))
    first = commit(origin, "SDK A")
    with (origin / "cmake/application.cmake").open("a", encoding="utf-8") as cmake:
        cmake.write('\ntarget_compile_definitions(fly_board INTERFACE SDK_B)\n')
    return first, commit(origin, "SDK B changes how the application is compiled")


def customize(app):
    for folder, old, new in (("app", "1.0.0+0", "1.2.3+4"), ("boot", "1.0.0", "1.0.1")):
        cmake = app / folder / "CMakeLists.txt"
        cmake.write_text(cmake.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
    write_layout(app, boot="80K", slot="512K", storage=[{"name": "params", "size": "64K"}])
    with (app / "app/CMakeLists.txt").open("a", encoding="utf-8") as sources:
        sources.write('\ntarget_sources(fly_app PRIVATE "biz/product.c")\n')
    (app / "app/biz/product.c").write_text(
        '#ifdef SDK_B\nconst char product[] = "product-B";\n#else\nconst char product[] = "product-A";\n#endif\n',
        encoding="utf-8")
    main = app / "app/main.c"
    text = main.read_text(encoding="utf-8").replace(r'"boot ok\n"', "product")
    main.write_text("extern const char product[];\n" + text, encoding="utf-8")


def check_upgrade(root, env):
    origin = root / "sdk"
    first, second = sdk_revisions(origin)
    app = generate(root, env, "baremetal", enabled=True, no_tools=True)
    customize(app)
    lock = {"url": origin.as_uri(), "commit": first}
    (app / "fly.lock").write_text(json.dumps(lock), encoding="utf-8")
    commit(app, "Publish customized application")
    clone = root / "clone"
    run(["git", "clone", "-q", str(app), str(clone)], root)
    keys = ".fly-dev-keys"
    require(not any((clone / path).exists() for path in ("fly", ".fly-root", keys)), "Published local state")
    shutil.copytree(app / keys, clone / keys)
    secret = (clone / keys / "private.pem").read_bytes()
    run(["./build.sh", "setup"], clone, env)
    installed = clone / "fly"
    # Reuse downloaded dependencies without publishing them in the local SDK repository.
    if (SDK / "dl").is_dir():
        (installed / "dl").symlink_to((SDK / "dl").resolve(), target_is_directory=True)
        with (installed / ".git/info/exclude").open("a", encoding="utf-8") as exclude:
            exclude.write("\n/dl\n")

    def check_release(marker):
        require(run(["git", "rev-parse", "HEAD"], installed).strip() == lock["commit"], "Setup ignored fly.lock")
        build(clone, env, "--no-export")
        _, parts, image = signed_release(clone, "default", (1, 2, 3, 4), secret, env, boot_kib=80, slot_kib=512)
        require(parts["BOOT"]["version"] == "v1.0.1", "Wrong BOOT version")
        require(marker in image, f"Signed application does not contain {marker!r}")
        require((clone / keys / "private.pem").read_bytes() == secret, "Signing key changed")
        run(["git", "diff", "--exit-code", "HEAD", "--", ".", ":(exclude)fly.lock"], clone)

    check_release(b"product-A")
    archive = current(clone, "default")[2]
    original = archive.read_bytes()
    sentinel = clone / "build/cmake/keep"
    sentinel.touch()
    lock["commit"] = second
    (clone / "fly.lock").write_text(json.dumps(lock), encoding="utf-8")
    run(["./build.sh", "setup"], clone, env)
    check_release(b"product-B")
    require(sentinel.exists() and archive.read_bytes() == original, "Upgrade cleared build files or changed SDK A ZIP")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--imgtool", default=os.environ.get("FLY_MCUBOOT_IMGTOOL") or shutil.which("imgtool"))
    args = parser.parse_args()
    if not args.imgtool:
        parser.error("install imgtool==2.5.0 and pass --imgtool")
    os.environ["FLY_MCUBOOT_IMGTOOL"] = str(Path(args.imgtool).resolve())
    env = dict(os.environ, FLY_GUIDANCE="0", FLY_AUTO_SETUP_PY="0")
    for variable in ("FLY_ROOT", "FLY_SDK_DIR", "FLY_APP_VERSION", "FLY_BOOT_VERSION", "FLY_MCUBOOT_SIGNING_KEY"):
        env.pop(variable, None)
    with TemporaryDirectory(prefix="fly-upgrade-") as directory:
        check_upgrade(Path(directory).resolve(), env)
    print("SDK A to B: cloned application, incremental build and signed releases PASS")
