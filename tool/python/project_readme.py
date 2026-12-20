"""按生成工程的实际选包、动作和 SDK 锁定信息渲染 README。"""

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
        f"**Configuration at creation** · {composition.board.label} (`{core['id']}` / `{core['architecture']}`) "
        f"· {composition.app.label} (`{composition.app.id}`) · `{board['toolchain']}`",
    ]
    if tools:
        result.append(f"**Selected tools** · {', '.join(map(tool_name, tools))}")
    if host:
        result.append("This project builds and runs as a native program.")
    elif not any(name == "flash-run" for name, _ in composition.actions):
        result.append("This project builds and packages firmware. No run tool is selected.")
    return result


def action_defaults(composition):
    """说明生成时的提供者选择，保留多个提供者并存时的显式选择命令。"""
    statuses = []
    for action in dict.fromkeys(name for name, _ in composition.actions):
        providers = [provider for name, provider in composition.actions if name == action]
        if action == "export":
            commands = " or ".join(f"`{action_args(action, provider)}`" for provider in providers)
            default = composition.defaults.get(action) or (providers[0] if len(providers) == 1 else None)
            if default:
                status = f"`make-img` also exports the offline package via `{default}`."
            else:
                status = f"Choose an export tool with {commands}."
            statuses.append(f"- {status} Use `make-img --no-export` for the common package only.")
            continue
        if action in composition.defaults:
            status = f"explicit default `{composition.defaults[action]}`"
        elif len(providers) == 1:
            status = f"automatic selection of the only provider, `{providers[0]}`"
        else:
            choices = " or ".join(f"`--via {provider}`" for provider in providers)
            status = f"no default. Choose {choices}"
        statuses.append(f"- `{action_command(action)}` — {status}")
    return "\n".join(statuses)


def setup(shells, lock):
    """只有锁文件同时记录地址和提交时才给出可执行的安装命令。"""
    result = ["## Set up a fresh clone"]
    if lock["url"] and lock["commit"]:
        result.extend((
            "Install the SDK commit recorded in [`fly.lock`](fly.lock), then return to the build commands above.",
            *blocks(shells, "$build setup"),
        ))
    else:
        result.append("The SDK lock was created without a repository URL or full commit.")
    result.append(
        "If the URL or commit is missing, or the commit cannot be fetched, ask the maintainer for the matching "
        "SDK or a corrected `fly.lock`. Set `FLY_ROOT` to use a matching local checkout. "
        f"[SDK installation and recovery]({FLY_GUIDES}/sdk-setup-upgrade.md)"
    )
    return result


def quick_start(composition, host_system, shells):
    """按宿主、仅打包和可运行固件分别生成首轮命令。"""
    runs = [action for (name, _), action in composition.actions.items() if name == "flash-run"]
    result = [
        "## Build and run" if host_system or runs else "## Build and package",
        "Just created here with a matching SDK? Run these commands in the application directory. "
        "For a new checkout, [set up the SDK first](#set-up-a-fresh-clone).",
        f"[Build requirements]({FLY_GUIDES}/first-run-environment.md) include Git, Python 3.8+ with venv and pip, "
        "CMake 3.21+, Ninja or Make, and the selected toolchain.",
    ]
    for pack in composition.packs:
        for item in pack.data["files"]:
            if "before_build" in item:
                result.append(f"> {item['before_build']} See {path_link(item['destination'])}.")
    if host_system:
        target = composition.app.data["app"]["firmware_target"]
        executable = f"build\\cmake\\{target}.exe" if host_system == "Windows" else f"./build/cmake/{target}"
        result.extend(blocks(shells, f"$build build && {executable}"))
        return result

    for pack in composition.packs:
        if "readme" in pack.data and any(action in runs for action in pack.data.get("actions", [])):
            result.append(pack.data["readme"]["prerequisites"])
    exports = [provider for name, provider in composition.actions if name == "export"]
    package = "make-img --no-export" if len(exports) > 1 and "export" not in composition.defaults else "make-img"
    package_help = "`make-img` compiles when needed and publishes the common firmware package."
    if exports and package == "make-img":
        package_help += " Use `make-img --no-export` to skip the additional offline package."
    if not runs:
        package_help += " For compilation only, use `build`."
    result.append(package_help)
    archive = ("Check `image/<build-type>/` for the final BIN, ZIPs, `symbols/` "
               "and `manifest.json`. Named packages use a subdirectory under the build type. "
               "Edit `FLY_APP_VERSION` in the root `CMakeLists.txt` and rerun `make-img` to publish a new version.")
    combined = len(runs) == 1 and "duration_ms" in runs[0].get("run_hint", {})
    if not combined:
        result.extend((*blocks(shells, f"$build {package}"), archive))
    for action in runs:
        provider = action["provider"]
        hint = action.get("run_hint", {})
        args = action_args("flash-run", provider)
        result.append(f"**{hint.get('label', provider)}**")
        if hint.get("duration_ms"):
            duration = hint["duration_ms"]
            result.append(f"The example runs for {duration} ms of virtual time.")
            if combined:
                command = f"$build {package} && $build {args} --duration-ms {duration}"
            else:
                command = f"$build {args} --duration-ms {duration}"
        else:
            command = f"$build {args}"
        result.extend(blocks(shells, command))
    if combined:
        result.append(archive)
    return result


def application(composition, project, host):
    """入口归 APP，宿主板卡只提供本机运行说明。"""
    result = ["## Where to make changes"]
    readme = composition.app.data.get("readme", {})
    entry = readme.get("entry", "app/main.c")
    description = composition.board.data.get("readme", {}) if host else readme
    paths = []
    if (project / entry).is_file():
        paths.append(f"{path_link(entry)} — {description.get('description', 'Application entry point.')}")
    if not host and (project / "app/biz").is_dir():
        paths.append(f"{path_link('app/biz/')} — Add business modules here.")
    paths.append(f"{path_link('app/CMakeLists.txt')} — Register new source files with "
                 '`target_sources("${FLY_PACK_TARGET}" PRIVATE ...)`.')
    if composition.board.data.get("cmake"):
        paths.append(f"{path_link(composition.board.data['cmake'])} — Configure the target.")
    for pack in composition.packs:
        for item in pack.data["files"]:
            if "readme" in item:
                paths.append(f"{path_link(item['destination'])} — {item['readme']}")
    result.append("\n".join(f"- {path}" for path in paths))
    return result


def expected_output(composition, host):
    """只展示当前工程能观察到的启动输出和练习。"""
    result = []
    app = composition.app.data["app"]
    logs = app["expected_log"]
    if host and logs:
        expected = ", ".join(f"`{line}`" for line in logs)
        result.append(f"In the terminal, expect {expected}.")
    elif (any(name == "log" for name, _ in composition.actions)
          and any("log_sink" in pack.data for pack in composition.packs)):
        readers = [f"`{action_args(name, provider)}`" for (name, provider), action in composition.actions.items()
                   if name == "log" and action["inputs"] == ["none"]]
        if readers:
            result.append("For live output after flashing, use " + " or ".join(readers) + " with the build launcher.")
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
    """按工具包列出使用条件与已注册的动作。没有专用示例时显示动作帮助。"""
    if not composition.actions:
        return []
    result = ["## Tool operations", "Pass these arguments to the build launcher shown above.", action_defaults(composition)]
    queries = dict.fromkeys(f"`{action_command(action)} --list`" for action, _ in composition.actions)
    result.append("List current providers with " + ", ".join(queries) + ".")
    checks = [f"`doctor --action flash-run --via {provider}`"
              for action, provider in composition.actions if action == "flash-run"]
    if checks:
        result.append("Check local prerequisites with " + " or ".join(checks) + ".")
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
        examples = readme.get("examples", [])
        documented = {(item["action"], item["provider"]) for item in examples}
        for action in actions:
            key = action["name"], action["provider"]
            if "run_hint" not in action and (key not in documented or action["name"] == "flash-run"):
                result.append(f"- `{action_args(*key)}` — {action['help']}")
        for model in pack.data.get("models", []):
            if model["board"] == composition.board.id and composition.app.id in model["apps"]:
                result.append(f"Board model: {path_link(model['path'])} (`{model['level']}`).")
                result.append("\n".join(f"- {limit}" for limit in model["limitations"]))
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


def maintenance(composition, host):
    """把配置文件与修改它的命令放在一起，平台专属操作只在可用时列出。"""
    result = [
        "## Maintain the project",
        "Edit components with `menuconfig` and save the result to [`defconfig`](defconfig) with `saveconfig`. "
        "Review pack selection and action defaults in [`fly.project.json`](fly.project.json).",
        "Use `capabilities` for the current configuration and `doctor` for local build requirements.",
        f"[Upgrade the SDK]({FLY_GUIDES}/sdk-setup-upgrade.md) · "
        f"[Build directly with CMake]({FLY_GUIDES}/application-workflow.md#直接运行-cmake)",
    ]
    if any(item["destination"] == "partitions.json" for item in composition.board.data["files"]):
        result.append(f"Edit [`partitions.json`](partitions.json) to allocate Flash. "
                      f"[Storage guide]({FLY_GUIDES}/application-workflow.md#配置应用存储分区). "
                      "Append new entries to keep existing addresses stable. Reordering entries can move data.")
    elif not host:
        result.append(f"To change the firmware layout, start in [`CMakeLists.txt`](CMakeLists.txt) "
                      f"and follow the [partition guide]({FLY_GUIDES}/application-workflow.md#配置固件分区).")
    if any("artifact" in action["inputs"] for action in composition.actions.values()):
        result.append("Use `--artifact` with an archive's `manifest.json` to select it for "
                      "tool operations that accept an archive.")
    if any("vscode_fragment" in profile for action in composition.actions.values()
           for profile in action.get("debug_profiles", [])):
        result.append("In VS Code, open this directory and run **FLY: Configure** to generate debug profiles. "
                      "Use `vscode --artifact` with a manifest path to bind a profile to an archived ELF.")
    return result


def render(template, project, name, composition, host_system, lock):
    """将骨架中的占位行替换为本工程适用的段落，省略空章节。"""
    shells = ("bat",) if host_system == "Windows" else ("sh",) if host_system else ("sh", "bat")
    tools = [pack for pack in composition.packs if pack.kind == "tool"]
    sections = {
        "@PROJECT_TITLE@": f"# {name}",
        "@IDENTITY@": "\n\n".join(introduction(composition, tools, bool(host_system))),
        "@QUICK_START@": "\n\n".join(quick_start(composition, host_system, shells)),
        "@EXPECTED_OUTPUT@": "\n\n".join(expected_output(composition, bool(host_system))),
        "@APPLICATION@": "\n\n".join(application(composition, project, bool(host_system))),
        "@TOOLS@": "\n\n".join(tool_sections(composition, shells)),
        "@SETUP@": "\n\n".join(setup(shells, lock)),
        "@MAINTENANCE@": "\n\n".join(maintenance(composition, bool(host_system))),
    }
    return "\n\n".join(sections.get(line, line) for line in template.splitlines() if sections.get(line, line)) + "\n"
