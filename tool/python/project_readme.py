"""Render the creation-time README from a resolved template composition."""

from urllib.parse import quote

from project_actions import action_command
from user_guidance import command_line


FLY_GUIDES = "https://github.com/xiaoapeng/fly/blob/master/docs/guides"
SHELLS = {
    "sh": ("Linux / macOS", "./build.sh"),
    "bat": ("Windows Command Prompt", "build.bat"),
}


def path_link(path):
    return f"[`{path}`]({quote(path)})"


def tool_name(pack):
    return pack.data.get("readme", {}).get("name", pack.label)


def action_args(action, provider):
    return f"{action_command(action)} --via {provider}"


def blocks(shells, *commands):
    parts = []
    for shell in shells:
        label, launcher = SHELLS[shell]
        lines = "\n".join(line.replace("$build", launcher) for line in commands)
        if len(shells) > 1:
            parts.append(label)
        parts.append(f"```{shell}\n{lines}\n```")
    return parts


def introduction(composition, tools, host):
    board = composition.board.data["board"]
    core = board["core"]
    result = [
        "**Configuration at creation.** Run `capabilities` using the launcher below for current actions and tool status.",
        f"**Target:** {composition.board.label} · `{core['id']}` / `{core['architecture']}`  \n"
        f"**Application:** {composition.app.label} (`{composition.app.id}`)  \n"
        f"**Toolchain:** `{board['toolchain']}`  \n"
        f"**Selected tools:** {', '.join(map(tool_name, tools)) or 'None'}",
    ]
    statuses = []
    for action in dict.fromkeys(name for name, _ in composition.actions):
        providers = [provider for name, provider in composition.actions if name == action]
        if action == "export":
            commands = " or ".join(f"`{action_args(action, provider)}`" for provider in providers)
            default = composition.defaults.get(action) or (providers[0] if len(providers) == 1 else None)
            if default:
                status = f"`make_img` also exports the offline package via `{default}`."
            else:
                status = f"Choose an export tool with {commands}."
            statuses.append(f"- {status} Use `make_img --no-export` for the common package only.")
            continue
        if action in composition.defaults:
            status = f"explicit default `{composition.defaults[action]}`"
        elif len(providers) == 1:
            status = f"automatic selection of the only provider, `{providers[0]}`"
        else:
            choices = " or ".join(f"`--via {provider}`" for provider in providers)
            status = f"no default. Choose {choices}"
        statuses.append(f"- `{action_command(action)}` — {status}")
    if statuses:
        result.append("\n".join(statuses))
    if host:
        result.append("This project builds and runs as a native program.")
    elif not any(name == "flash-run" for name, _ in composition.actions):
        result.append("This project builds and packages firmware. No run tool is selected.")
    return result


def quick_start(composition, host_system, shells, lock):
    result = [
        "## Build and run from the application directory",
        f"Install Git, Python 3.8+ with venv and pip, CMake 3.21+, Ninja or Make, and the target's "
        f"`{composition.board.data['board']['toolchain']}` toolchain. FLY can prepare its Python "
        f"dependencies and fetch source dependencies during the first build. "
        f"[Environment and troubleshooting]({FLY_GUIDES}/first-run-environment.md)",
        "**Just created here with a matching SDK:** start with the build commands below.",
    ]
    if lock["url"] and lock["commit"]:
        result.extend((
            "**Fresh clone:** If the locked commit is accessible from the URL in "
            "[`fly.lock`](fly.lock), install it once with the launcher below. Then build.",
            *blocks(shells, "$build setup"),
        ))
    else:
        result.append("**Fresh clone:** The SDK lock was created without a repository URL or full commit.")
    result.append(
        "**SDK lock or download problem:** If the URL or full commit is missing, or the commit cannot be fetched, "
        "ask the maintainer for the matching SDK or a corrected `fly.lock`. Use `FLY_ROOT` to select a matching "
        f"local SDK. [SDK installation and recovery]({FLY_GUIDES}/sdk-setup-upgrade.md)"
    )
    if host_system:
        target = composition.app.data["app"]["firmware_target"]
        executable = f"build\\cmake\\{target}.exe" if host_system == "Windows" else f"./build/cmake/{target}"
        result.extend(blocks(shells, f"$build build && {executable}"))
        return result

    runs = [action for (name, _), action in composition.actions.items() if name == "flash-run"]
    if not runs:
        result.extend(("Compile without packaging.", *blocks(shells, "$build build")))
    exports = [provider for name, provider in composition.actions if name == "export"]
    package = "make_img --no-export" if len(exports) > 1 and "export" not in composition.defaults else "make_img"
    result.append("`make_img` compiles when needed and publishes the common firmware package.")
    if exports and package == "make_img":
        result.append("It also creates the provider's offline package. Use `make_img --no-export` to skip that export.")
    if len(runs) != 1 or not runs[0].get("run_hint", {}).get("duration_ms"):
        result.extend(blocks(shells, f"$build {package}"))
    result.append("A successful package contains the final BIN, ELF, debug file and `manifest.json` "
                  "under `image/<target>/<build-type>/<artifact-id>/`. Repackage after changing the "
                  "firmware before running it again.")
    for action in runs:
        provider = action["provider"]
        hint = action.get("run_hint", {})
        args = action_args("flash-run", provider)
        result.append(f"**{hint.get('label', provider)}**")
        owner = next(pack for pack in composition.packs if action in pack.data.get("actions", []))
        tool = owner.data.get("readme", {})
        if tool:
            result.append(tool["prerequisites"])
        if hint.get("duration_ms"):
            duration = hint["duration_ms"]
            result.append(f"The example runs for {duration} ms of virtual time.")
            if len(runs) == 1:
                command = f"$build {package} && $build {args} --duration-ms {duration}"
            else:
                command = f"$build {args} --duration-ms {duration}"
        else:
            command = f"$build {args}"
        result.extend(blocks(shells, command))
    return result


def application(composition, project, host):
    result = ["## Application source"]
    app = composition.app.data["app"]
    owner = composition.board if host else composition.app
    readme = owner.data.get("readme", {})
    entry = readme.get("entry", "board/app_main.c" if host else "app/main.c")
    board_cmake = composition.board.data.get("cmake")
    paths = [f"Entry: {path_link(entry)}" if (project / entry).is_file() else None,
             f"Application sources: {path_link('app/CMakeLists.txt')}",
             f"Target setup: {path_link(board_cmake)}" if board_cmake else None]
    if (project / "app/biz").is_dir() and not host:
        paths.append(f"Business modules: {path_link('app/biz/')}")
    result.append("\n".join(f"- {path}" for path in paths if path))
    if readme:
        result.append(readme["description"])
    logs = app["expected_log"]
    if host and logs:
        expected = ", ".join(f"`{line}`" for line in logs)
        result.append(f"In the terminal, expect {expected}.")
    elif (any(name == "log" for name, _ in composition.actions)
          and any("log_sink" in pack.data for pack in composition.packs)):
        docs = (pack.data.get("readme", {}) for pack in composition.packs)
        examples = [doc for doc in docs if doc.get("example_log") in logs]
        example_logs = {doc["example_log"] for doc in examples}
        expected = ", ".join(f"`{line}`" for line in logs if line not in example_logs)
        if expected:
            result.append(f"With firmware logging and a compatible reader enabled, expect {expected}.")
        for doc in examples:
            source = path_link(doc["example_source"])
            result.append(doc["example_description"].replace("{source}", source))
    return result


def tool_sections(composition, shells):
    if not composition.actions:
        return []
    result = ["## Tool operations"]
    queries = dict.fromkeys(f"$build {action_command(action)} --list" for action, _ in composition.actions)
    result.extend(("Check the configured providers and tool requirements.", *blocks(shells, *queries)))
    checks = [f"$build doctor --action flash-run --via {provider}"
              for action, provider in composition.actions if action == "flash-run"]
    if checks:
        result.extend(("Check local prerequisites for your run tool with `doctor`.", *blocks(shells, *checks)))
    for pack in composition.packs:
        if "log_sink" not in pack.data:
            continue
        symbol = pack.data["log_sink"]["enabled_by"]
        state = "enabled by default" if f"{symbol}=y" in pack.data.get("config_defaults", ()) else "controlled by Kconfig"
        result.append(f"The shared {pack.label} is {state}. Keep `{symbol}=y` in the firmware "
                      "configuration to see its log output.")
    for pack in composition.packs:
        actions = pack.data.get("actions", [])
        if not actions:
            continue
        readme = pack.data.get("readme", {})
        result.append(f"### {tool_name(pack)}")
        if readme and not any(action["name"] == "flash-run" for action in actions):
            result.append(readme["prerequisites"])
        result.append("\n".join(
            f"- `{action_args(action['name'], action['provider'])}` — {action['help']}" for action in actions
        ))
        for model in pack.data.get("models", []):
            if model["board"] == composition.board.id and composition.app.id in model["apps"]:
                result.append(f"Board model: {path_link(model['path'])} (`{model['level']}`).")
                result.append("\n".join(f"- {limit}" for limit in model["limitations"]))
        examples = readme.get("examples", [])
        for example in examples:
            args = (action_command(example["action"]), "--via", example["provider"], *example.get("args", []))
            result.append(example["description"])
            for shell in shells:
                label, launcher = SHELLS[shell]
                if len(shells) > 1:
                    result.append(label)
                try:
                    line = command_line((launcher, *args), windows=shell == "bat")
                except ValueError:
                    query = f"{launcher} {args[0]} --list"
                    result.append(f"Use `{query}` to check this action. This example's arguments cannot be "
                                  f"shown as a copyable {label} command.")
                    continue
                result.append(f"```{shell}\n{line}\n```")
    return result


def maintenance(composition, shells, host):
    result = [
        "## Maintain the project",
        "Use `menuconfig` to edit components and `saveconfig` to save the result to `defconfig`. "
        "The selected packages and per-action defaults are recorded in [`fly.project.json`](fly.project.json).",
        *blocks(shells, "$build menuconfig", "$build saveconfig"),
        "Use `capabilities` to list the current packages, actions and provider status. "
        "Use `doctor` to check the local build environment before downloading anything.",
        *blocks(shells, "$build capabilities", "$build doctor"),
        "Run `add_path_env` with the path to a tool's bin directory to prepend it to FLY's search path. "
        "For actions offering tool overrides, pass `--tool ID=PATH` for the current invocation.",
        "For an SDK upgrade, save configuration and commit your application changes, then update `fly.lock` "
        "to an accessible SDK commit. Rerun setup for an SDK managed by the launcher, or select a matching "
        f"local checkout. [SDK upgrade guide]({FLY_GUIDES}/sdk-setup-upgrade.md)",
        "The launcher searches `FLY_ROOT`, the application's `fly/` directory or link, then `.fly-root`. "
        "Direct CMake also accepts an explicit `FLY_SDK_DIR` override. Move any unmanaged `fly/` aside "
        "and clear the applicable overrides before installing the lock in its place.",
        f"[Direct CMake builds]({FLY_GUIDES}/application-workflow.md#直接运行-cmake)",
    ]
    if not host and not any(pack.id == "support/mcuboot" for pack in composition.packs):
        result.extend((
            "The root [`CMakeLists.txt`](CMakeLists.txt) declares the `default` package and its `APP` partition. "
            "Use `FIRMWARE_TARGETS` with `NAME:VERSION:ADDRESS:CAPACITY:CMAKE_TARGET` for firmware built by this project. "
            "To add a bootloader, call `fly_add_target_bin(bootloader)` in the CMake directory that defines the "
            "executable and add `BOOT:1.2.3:${BOOT_FLASH_ADDRESS}:${BOOT_FLASH_SIZE}:bootloader` to `FIRMWARE_TARGETS`. "
            "Use the address and capacity from your partition layout. Packaging builds the target and collects its BIN, ELF, and `.debug`.",
            "Use `FIRMWARE_LIST` with `NAME:VERSION:ADDRESS:CAPACITY:BIN` for prebuilt BINs. Relative BIN paths "
            "use the CMake build directory of the package declaration. Add `EXTERNAL_SYMBOLS` to include an external "
            "partition's ELF and optional debug file. Existing declarations using `SYMBOLS` and `DEPENDS` still work.",
            "Use `make_img --artifact` with the path "
            "to an archive's `manifest.json` to validate it. Each target and build type has "
            "its own `CURRENT.json` pointer. Package archives persist after `distclean`.",
        ))
    if any("artifact" in action["inputs"] for action in composition.actions.values()):
        result.append("Use `--artifact` with an archive's `manifest.json` to select it for "
                      "tool operations that accept an archive.")
    if any("vscode_fragment" in profile for action in composition.actions.values()
           for profile in action.get("debug_profiles", [])):
        result.extend((
            "Open this application directory in VS Code. Use **FLY: Configure** or the launcher below "
            "to generate the available debug profiles. Pass `--artifact` to bind a profile to an archived ELF.",
            *blocks(shells, "$build vscode"),
        ))
    return result


def render(template, project, name, composition, selection, host_system, lock):
    shells = ("bat",) if host_system == "Windows" else ("sh",) if host_system else ("sh", "bat")
    tools = [pack for pack in composition.packs if pack.kind == "tool" and pack.id in selection]
    sections = {
        "@PROJECT_TITLE@": f"# {name}",
        "@IDENTITY@": "\n\n".join(introduction(composition, tools, bool(host_system))),
        "@QUICK_START@": "\n\n".join(quick_start(composition, host_system, shells, lock)),
        "@APPLICATION@": "\n\n".join(application(composition, project, bool(host_system))),
        "@TOOLS@": "\n\n".join(tool_sections(composition, shells)),
        "@MAINTENANCE@": "\n\n".join(maintenance(composition, shells, bool(host_system))),
    }
    if "support/mcuboot" in selection:
        guide = (project / "mcuboot/README.md").read_text(encoding="utf-8")
        sections["@QUICK_START@"] = guide + "\n" + sections["@QUICK_START@"]
    return "\n\n".join(sections.get(line, line) for line in template.splitlines() if sections.get(line, line)) + "\n"
