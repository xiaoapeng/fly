"""按生成工程的实际选包、动作和 SDK 锁定信息渲染 README。"""

from urllib.parse import quote

from project_actions import action_command
from user_guidance import command_line


FLY_GUIDES = "https://github.com/xiaoapeng/fly/blob/master/docs/guides"
SHELLS = {
    "sh": ("Linux / macOS", "./build.sh"),
    "bat": ("Windows 命令提示符", "build.bat"),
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
        launcher = SHELLS[shell][1]
        lines = "\n".join(line.replace("$build", launcher) for line in commands)
        parts.append(f"```{shell}\n{lines}\n```")
    return parts


def introduction(composition, tools, host):
    board = composition.board.data["board"]
    core = board["core"]
    result = [
        f"**创建时配置** · {composition.board.label} (`{core['id']}` / `{core['architecture']}`) "
        f"· {composition.app.label} (`{composition.app.id}`) · `{board['toolchain']}`",
    ]
    if tools:
        result.append(f"**所选工具** · {', '.join(map(tool_name, tools))}")
    if host:
        result.append("本工程在宿主机上编译和运行。")
    elif not any(name == "flash-run" for name, _ in composition.actions):
        result.append("本工程只编译和打包固件，未选择运行工具。")
    return result


def action_defaults(composition):
    """说明生成时的提供者选择，保留多个提供者并存时的显式选择命令。"""
    statuses = []
    for action in dict.fromkeys(name for name, _ in composition.actions):
        providers = [provider for name, provider in composition.actions if name == action]
        if action == "export":
            commands = " 或 ".join(f"`{action_args(action, provider)}`" for provider in providers)
            default = composition.defaults.get(action) or (providers[0] if len(providers) == 1 else None)
            if default:
                status = f"`make-img` 同时通过 `{default}` 导出离线包。"
            else:
                status = f"用 {commands} 选择导出工具。"
            statuses.append(f"- {status}用 `make-img --no-export` 仅发布通用包。")
            continue
        if action in composition.defaults:
            status = f"指定默认工具 `{composition.defaults[action]}`"
        elif len(providers) == 1:
            status = f"自动选择唯一工具 `{providers[0]}`"
        else:
            choices = " 或 ".join(f"`--via {provider}`" for provider in providers)
            status = f"无默认工具，请指定 {choices}"
        statuses.append(f"- `{action_command(action)}` — {status}")
    return "\n".join(statuses)


def setup(shells, lock):
    """只有锁文件同时记录地址和提交时才给出可执行的安装命令。"""
    result = ["## 克隆与恢复"]
    if lock["url"] and lock["commit"]:
        result.extend((
            "克隆应用后，先安装 [`fly.lock`](fly.lock) 记录的 SDK，再回到本文开头构建。",
            *blocks(shells, "$build setup"),
        ))
    else:
        result.append("[`fly.lock`](fly.lock) 缺少仓库地址或完整提交号，无法自动安装 SDK。")
    result.append(
        "若锁文件不完整或无法获取指定提交，请向维护者索取匹配的 SDK 或修正后的锁文件。"
        f"使用本地副本时，将 `FLY_ROOT` 指向该提交的检出目录。参见 [SDK 安装与恢复]({FLY_GUIDES}/sdk-setup-upgrade.md)。"
    )
    return result


def quick_start(composition, host_system, shells):
    """按宿主、仅打包和可运行固件分别生成首轮命令。"""
    runs = [action for (name, _), action in composition.actions.items() if name == "flash-run"]
    result = [
        "## 编译与运行" if host_system or runs else "## 编译与打包",
        "本机新建工程可直接在工程根目录执行下列命令。刚克隆的工程请先[安装 SDK](#克隆与恢复)。",
        f"[构建环境]({FLY_GUIDES}/first-run-environment.md)需要 Git、Python 3.8+（含 venv 和 pip）、"
        "CMake 3.21+、Ninja 或 Make，以及上列工具链。",
    ]
    if len(shells) > 1:
        result.append("每组命令先列 Linux / macOS，再列 Windows 命令提示符。按所在平台选择一组。")
    for pack in composition.packs:
        for item in pack.data["files"]:
            if "before_build" in item:
                result.append(f"> {item['before_build']} 详见 {path_link(item['destination'])}。")
    if host_system:
        target = "fly_app"
        executable = f"build\\cmake\\{target}.exe" if host_system == "Windows" else f"./build/cmake/{target}"
        result.extend(blocks(shells, f"$build build && {executable}"))
        return result

    for pack in composition.packs:
        if "readme" in pack.data and any(action in runs for action in pack.data.get("actions", [])):
            result.append(pack.data["readme"]["prerequisites"])
    exports = [provider for name, provider in composition.actions if name == "export"]
    package = "make-img --no-export" if len(exports) > 1 and "export" not in composition.defaults else "make-img"
    result.append("`make-img` 按需编译并发布通用固件包。仅编译时使用 `build`。")
    combined = len(runs) == 1 and "duration_ms" in runs[0].get("run_hint", {})
    if not combined:
        result.extend(blocks(shells, f"$build {package}"))
    if len(runs) > 1:
        result.append("打包成功后，从以下运行方式中任选一种。")
    for action in runs:
        provider = action["provider"]
        hint = action.get("run_hint", {})
        args = action_args("flash-run", provider)
        label = hint.get("label", provider)
        if hint.get("duration_ms"):
            duration = hint["duration_ms"]
            label += f"（虚拟时间 {duration} 毫秒）"
            if combined:
                command = f"$build {package} && $build {args} --duration-ms {duration}"
            else:
                command = f"$build {args} --duration-ms {duration}"
        else:
            command = f"$build {args}"
        result.append(f"**{label}**")
        result.extend(blocks(shells, command))
    return result


def application(composition, project, host):
    """入口归 APP，宿主板卡只提供本机运行说明。"""
    result = ["## 常用修改入口"]
    readme = composition.app.data.get("readme", {})
    entry = readme.get("entry", "app/main.c")
    description = composition.board.data.get("readme", {}) if host else readme
    paths = []
    if (project / entry).is_file():
        paths.append(f"{path_link(entry)} — {description.get('description', '应用入口。')}")
    if not host and (project / "app/biz").is_dir():
        paths.append(f"{path_link('app/biz/')} — 在此添加业务模块。")
    version = "" if host else "在 `fly_target_partition` 中修改 APP 的 `VERSION`。"
    paths.append(f"{path_link('app/CMakeLists.txt')} — 用 `target_sources(fly_app PRIVATE ...)` 注册源码，"
                 f"用 `target_link_libraries` 链接组件。{version}")
    release = "" if host else "用 `fly_add_firmware_image` 声明发布包。"
    paths.append(f"{path_link('CMakeLists.txt')} — 调整编译优化、LTO 和警告选项。{release}")
    if composition.board.data.get("cmake"):
        paths.append(f"{path_link(composition.board.data['cmake'])} — 配置板卡目标。")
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
        result.append(f"终端应输出 {expected}。")
    elif (any(name == "log" for name, _ in composition.actions)
          and any("log_sink" in pack.data for pack in composition.packs)):
        readers = [f"`{action_args(name, provider)}`" for (name, provider), action in composition.actions.items()
                   if name == "log" and action["inputs"] == ["none"]]
        if readers:
            result.append("烧录后，用构建脚本执行 " + " 或 ".join(readers) + " 查看实时日志。")
        docs = (pack.data.get("readme", {}) for pack in composition.packs)
        examples = [doc for doc in docs if doc.get("example_log") in logs]
        example_logs = {doc["example_log"] for doc in examples}
        expected = ", ".join(f"`{line}`" for line in logs if line not in example_logs)
        if expected:
            result.append(f"启用固件日志和对应的读取工具后，应看到 {expected}。")
        for doc in examples:
            source = path_link(doc["example_source"])
            result.append(doc["example_description"].replace("{source}", source))
    return result


def tool_sections(composition, shells):
    """按工具包列出使用条件与已注册的动作。没有专用示例时显示动作帮助。"""
    if not composition.actions:
        return []
    result = ["# 工具操作", "在[工程根目录](../README.md)运行命令。", action_defaults(composition)]
    queries = dict.fromkeys(f"`{action_command(action)} --list`" for action, _ in composition.actions)
    result.append("用构建脚本查询工具和状态：" + "、".join(queries) + "。")
    checks = [f"`doctor --action flash-run --via {provider}`"
              for action, provider in composition.actions if action == "flash-run"]
    if checks:
        result.append("用构建脚本执行 " + " 或 ".join(checks) + " 检查本机运行环境。")
    for pack in composition.packs:
        if "log_sink" not in pack.data:
            continue
        symbol = pack.data["log_sink"]["enabled_by"]
        state = "默认启用" if f"{symbol}=y" in pack.data.get("config_defaults", ()) else "由 Kconfig 控制"
        result.append(f"{pack.label} {state}。查看日志时请确认固件配置保留 `{symbol}=y`。")
    for pack in composition.packs:
        actions = pack.data.get("actions", [])
        if not actions:
            continue
        readme = pack.data.get("readme", {})
        result.append(f"## {tool_name(pack)}")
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
                result.append(f"板卡模型 {path_link('../' + model['path'])} (`{model['level']}`).")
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
                    result.append(f"用 `{query}` 查询该动作。示例参数无法直接复制到 {label}。")
                    continue
                result.append(f"```{shell}\n{line}\n```")
    return result


def release(composition, mcuboot):
    """区分交付文件、烧录内容和调试符号。"""
    binaries = ("`BOOT.bin` 和 `APP.signed.bin` 分别是引导程序和签名应用" if mcuboot
                else "`APP.bin` 是应用镜像")
    result = [
        "## 发布与交付",
        "修改版本后重新执行 `make-img`。默认包位于 `image/<构建类型>/`，首次默认 `Release`。"
        "其他包放在对应的包名子目录。",
        f"- {binaries}，按 `manifest.json` 中的分区地址烧录。\n"
        "- `manifest.json` 记录版本、地址和文件摘要，`symbols/` 保存 ELF 和独立调试符号。\n"
        "- `*_firmware.zip` 用于交付整套固件。文件名在版本和短哈希之间标注本地时间 "
        "`YYYYMMDD-HHMMSS`，取自通用包首次生成时的 `created_at`。",
    ]
    if any(name == "export" for name, _ in composition.actions):
        result.append("工具导出的离线包与通用 ZIP 同级。执行 `make-img --no-export` 可跳过导出。")
    if mcuboot:
        result.append("已有匹配 BOOT 时，用 `make-img app-only --no-export` 生成仅含签名 APP 的升级包。"
                      "首次烧录使用默认完整包。")
    if any("artifact" in action["inputs"] for action in composition.actions.values()):
        result.append("对支持归档的命令，用 `--artifact` 指定该包的 `manifest.json`。")
    return result


def maintenance(composition, host, shells):
    """只显示当前工程支持的命令与配置。"""
    result = ["## 配置与查询",
              "用 `menuconfig` 调整配置，执行 `saveconfig` 写回 [`defconfig`](defconfig)。"
              "若直接编辑了默认配置，先核对本地差异，再用 `loadconfig defconfig` 替换当前配置。"
              "在 [`fly.project.json`](fly.project.json) 查看选包和默认工具。"]
    queries = ["$build doctor", "$build components", "$build capabilities"]
    if not host:
        queries.append("$build make-img --list")
    result.extend(blocks(shells, *queries))
    result.append("依次检查构建环境、查看可链接组件和所选包的能力。" +
                  ("" if host else "最后一条命令列出固件包目标和导出工具。"))
    if any(item["destination"] == "partitions.json" for item in composition.board.data["files"]):
        result.append(f"在 [`partitions.json`](partitions.json) 的 `storage` 末尾追加[存储区]({FLY_GUIDES}/application-workflow.md#配置应用存储分区)"
                      "可保持已有分区地址。重新排序可能移动数据。")
    elif not host:
        result.append(f"调整固件布局请参见[分区指南]({FLY_GUIDES}/application-workflow.md#配置固件分区)。")
    if any("vscode_fragment" in profile for action in composition.actions.values()
           for profile in action.get("debug_profiles", [])):
        result.append("在 VS Code 中运行 **FLY: Configure** 生成调试配置，"
                      "用 `vscode --artifact` 指定清单以调试归档 ELF。")
    return result


def render_agents(template, project, composition, host_system):
    """从工程实际安装的 Markdown 文件复用各包的任务指引。"""
    context = f"创建时选用 {composition.board.label} · {composition.app.label}"
    guides = []
    for pack in composition.packs:
        for item in pack.data["files"]:
            path = item["destination"]
            if path.endswith(".md") and "readme" in item and (project / path).is_file():
                guides.append(f"- {path_link(path)} — {item['readme']}")
    if (project / "docs/tools.md").is_file():
        guides.append("- 运行、日志与调试先查[工具操作](docs/tools.md)，按当前工程支持的动作验证。")
    if not host_system:
        guides.append("- 发布固件时核对清单中的分区、版本和文件摘要。分开报告构建、打包、仿真与实板结果。")
    return template.replace("@TASK_GUIDES@", "\n".join(guides)).replace("@PROJECT_CONTEXT@", context)


def render(template, project, name, composition, host_system, lock, mcuboot):
    """将骨架中的占位行替换为本工程适用的段落，省略空章节。"""
    shells = ("bat",) if host_system == "Windows" else ("sh",) if host_system else ("sh", "bat")
    tools = [pack for pack in composition.packs if pack.kind == "tool"]
    guide = "\n\n".join(tool_sections(composition, shells))
    sections = {
        "@PROJECT_TITLE@": f"# {name}",
        "@IDENTITY@": "\n\n".join(introduction(composition, tools, bool(host_system))),
        "@QUICK_START@": "\n\n".join(quick_start(composition, host_system, shells)),
        "@EXPECTED_OUTPUT@": "\n\n".join(expected_output(composition, bool(host_system))),
        "@APPLICATION@": "\n\n".join(application(composition, project, bool(host_system))),
        "@TOOLS@": "更多示例见[工具操作](docs/tools.md)。" if guide else "",
        "@RELEASE@": "" if host_system else "\n\n".join(release(composition, mcuboot)),
        "@SETUP@": "\n\n".join(setup(shells, lock)),
        "@MAINTENANCE@": "\n\n".join(maintenance(composition, bool(host_system), shells)),
    }
    overview = "\n\n".join(sections.get(line, line) for line in template.splitlines() if sections.get(line, line)) + "\n"
    return overview, guide
