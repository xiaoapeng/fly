"""Create FLY applications and manage SDK tools."""

from __future__ import annotations

import argparse
from itertools import combinations
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

from arch_registry import for_board
from build_environment import configure_cli_output, prepare_python
from project_readme import render, render_agents, tool_name
from template_packs import (
    ACTIONS, DEFCONFIG_TOKEN, WINDOWS_RESERVED, AvailablePacks, assignment, board_values,
    dependency_order, discover, from_registry, local_path, project_pack_path, require,
)
from vscode_project import write_vscode_scaffold
import user_guidance


MCUBOOT_PACK = "support/mcuboot"
PROJECT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
GIT_COMMIT = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
SSH_ORIGIN = re.compile(r"[\w.-]+@([\w.-]+):([^\s]+)")


def add_target_options(parser, registry):
    parser.add_argument("--board", choices=[p.id.split("/")[1] for p in registry.values() if p.kind == "board"])
    parser.add_argument("--template", choices=[p.id.split("/")[1] for p in registry.values() if p.kind == "app"])


def add_parser(subparsers, registry):
    parser = subparsers.add_parser("new", help="Generate an independent FLY project.")
    parser.add_argument("name", nargs="?", help="Project name. "
                        "Omit all selections to open the project menu.")
    add_target_options(parser, registry)
    parser.add_argument("--mcuboot", action="store_true",
                        help="Enable MCUboot. Defaults to J-Link unless a tool or --no-tools is specified. Use FLY_MCUBOOT_SIGNING_KEY or create a new test key.")
    parser.add_argument("--pack", action="append", choices=[p.id for p in registry.values() if p.selectable],
                        help="Choose a tool or selectable support pack. Repeat to select more.")
    parser.add_argument("--no-tools", action="store_true", help="Require the selection to include no tool packs.")
    parser.add_argument("--default", metavar="ACTION=PROVIDER", action="append", default=[],
                        help="Set an explicit provider default. Repeat for different actions.")
    parser.add_argument("--output", type=Path,
                        help="Destination directory (default: FLY's sibling fly-project directory). "
                             "In the interactive menu this is the initial project path.")
    catalog = subparsers.add_parser("packs", help="List discovered packs, capabilities and actions.")
    add_target_options(catalog, registry)


def parse_defaults(items):
    defaults = {}
    for item in items:
        action, sep, provider = item.partition("=")
        if not sep or action not in ACTIONS or not provider or action in defaults:
            raise ValueError(f"Expected a unique ACTION=PROVIDER default, got {item!r}")
        defaults[action] = provider
    return defaults


def list_packs(registry, args, scaffold):
    packs = registry.values()
    if args.board or args.template:
        available = AvailablePacks(registry, lambda composition: project_inputs(scaffold, composition))
        pairs = [
            (board.id, app.id)
            for board in packs if board.kind == "board" and (not args.board or board.id == f"board/{args.board}")
            for app in packs if app.kind == "app" and (not args.template or app.id == f"app/{args.template}")
            if available.is_available(board.id, app.id)
        ]
        if not pairs:
            print("No compatible board and application combination.", file=sys.stderr)
            return 1
        ids = {item for pair in pairs for item in pair}
        ids.update(
            pack_id for pack_id in available.options if any(available.is_available(*pair, pack_id) for pair in pairs)
        )
        ids.update(pack.id for pack in dependency_order(registry.__getitem__, sorted(ids)))
        packs = (pack for pack in packs if pack.id in ids)
    for pack in packs:
        print(f"{pack.id} — {pack.label}")
        for key in ("provides", "requires", "dependencies", "conflicts"):
            if pack.data.get(key):
                print(f"  {key}: {', '.join(pack.data[key])}")
        for action in pack.data.get("actions", ()):
            print(f"  {action['name']} --via {action['provider']}: {action['help']}")
    return 0


def project_destination(path):
    if not str(path).strip():
        raise ValueError("Enter a project path.")
    try:
        output = Path(path).expanduser()
    except RuntimeError as error:
        raise ValueError(str(error)) from error
    if not output.name or output.name == "..":
        raise ValueError("The project path must name a new directory.")
    return output.parent.resolve() / output.name


def project_name_from_path(destination):
    name = destination.name
    if not PROJECT_NAME.fullmatch(name):
        name = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-_")
    return name if name and not WINDOWS_RESERVED.fullmatch(name) else "fly-app"


def write_menu(path, registry, scaffold):
    def quote(label):
        return json.dumps(label, ensure_ascii=False)

    # Read the initial path as data so Kconfig does not expand macros in it.
    lines = ['mainmenu "FLY New Application"', '', 'config FLY_NEW_INITIAL_PATH', '    string',
             '    option env="FLY_NEW_INITIAL_PATH"', '', 'config NEW_PATH', '    string "Project path"',
             '    default FLY_NEW_INITIAL_PATH', '    help',
             "      Use an absolute path, a path relative to the current directory, or ~/path.", ""]
    choices = [key for key, pack in registry.items() if pack.kind in ("board", "app") or pack.selectable]
    symbols = {key: f"FLY_NEW_PACK_{index}" for index, key in enumerate(choices)}
    boards = [pack for pack in registry.values() if pack.kind == "board"]
    apps = [pack for pack in registry.values() if pack.kind == "app"]

    def condition(pairs):
        return " || ".join(f"({symbols[b]} && {symbols[a]})" for b, a in pairs) or "n"

    def add_help(pack, actions=()):
        details = [
            f"{label}: {', '.join(pack.data[key])}"
            for key, label in (("provides", "Provides"), ("requires", "Requires"), ("dependencies", "Includes"))
            if pack.data.get(key)
        ]
        details.extend(action["help"] for action in actions)
        if details:
            lines.extend(("    help", *(f"      {hint}" for hint in details)))

    def choice(title, packs, filters=None):
        lines.extend(("choice", f"    prompt {quote(title)}"))
        for pack in packs:
            label = pack.label
            if pack.kind == "board":
                label += f" ({pack.data['board']['core']['id']})"
            lines.extend((f"config {symbols[pack.id]}", f"    bool {quote(label)}"))
            if filters:
                lines.append(f"    depends on {filters(pack)}")
            add_help(pack)
        lines.extend(("endchoice", ""))

    available = AvailablePacks(registry, lambda composition: project_inputs(scaffold, composition))
    valid_applications = {}
    for board in boards:
        for app in apps:
            if available.is_available(board.id, app.id):
                valid_applications.setdefault(app.id, []).append(board.id)

    valid_boards = {board for compatible_boards in valid_applications.values() for board in compatible_boards}
    if not valid_boards:
        raise ValueError("No compatible board and application combination.")
    choice("Board", boards, lambda board: "y" if board.id in valid_boards else "n")
    choice("Application", apps, lambda app: " || ".join(
        symbols[board] for board in valid_applications.get(app.id, ())
    ) or "n")

    providers = {}
    options = [pack for kind in ("support", "tool") for pack in registry.values()
               if pack.kind == kind and pack.selectable]
    pairs = {pack.id: {(board, app) for app, boards in valid_applications.items()
                       for board in boards if available.is_available(board, app, pack.id)}
             for pack in options}
    # 依赖方的可选包闭包一定更大。按此顺序决定谁限制谁，避免 Kconfig 循环，
    # 实际菜单仍按原顺序展示。只隐藏手动选项，自动依赖仍由 compose() 引入。
    includes = {pack.id: {item.id for item in available.options.get(pack.id, ()) if item.selectable}
                for pack in options}
    priority = sorted(options, key=lambda pack: -len(includes[pack.id]))
    for kind, title in (("support", "Features"), ("tool", "Tools")):
        entries = [pack for pack in options if pack.kind == kind]
        if not entries:
            continue
        option_pairs = set().union(*(pairs[pack.id] for pack in entries))
        lines.extend((f"menu {quote(title)}", f"    visible if {condition(sorted(option_pairs))}"))
        for pack in entries:
            depends = f"({condition(sorted(pairs[pack.id]))})"
            for earlier in priority:
                if earlier.id == pack.id:
                    break
                required = pack.id in includes[earlier.id]
                blocked = [pair for pair in sorted(pairs[pack.id] & pairs[earlier.id])
                           if required or not available.is_available(*pair, earlier.id, pack.id)]
                if not blocked:
                    continue
                reason = "required by" if required else "unavailable with"
                message = f"{tool_name(pack)} ({reason} {earlier.label})"
                active = f"{symbols[earlier.id]} && ({condition(blocked)})"
                lines.extend((f"comment {quote(message)}", f"    depends on {active}"))
                depends += f" && !({active})"
            lines.extend((f"config {symbols[pack.id]}", f"    bool {quote(pack.label)}", f"    depends on {depends}"))
            actions = [action for dependency in available.options.get(pack.id, ())
                       for action in dependency.data.get("actions", ())] if pairs[pack.id] else []
            add_help(pack, actions)
            for action in actions:
                providers.setdefault(action["name"], {}).setdefault(action["provider"], []).append(symbols[pack.id])
        lines.extend(("endmenu", ""))
    defaults = {}
    default_choices = []
    visible_choices = []
    for index, (action, action_providers) in enumerate(sorted(providers.items())):
        if len(action_providers) < 2:
            continue
        selected = {provider: f"({' || '.join(packs)})"
                    for provider, packs in sorted(action_providers.items())}
        multiple_selected = " || ".join(f"({left} && {right})"
                                        for left, right in combinations(selected.values(), 2))
        visible_choices.append(f"({multiple_selected})")
        auto = f"FLY_NEW_AUTO_{index}"
        default_choices.extend((
            "choice", f'    prompt "Default provider for {action}"',
            f"    depends on {multiple_selected}", f"    default {auto}",
            f"config {auto}", '    bool "Automatic"',
            "    help", "      Leave the default unset and choose with --via when running this action.",
        ))
        for j, (provider, dependency) in enumerate(selected.items()):
            symbol = f"FLY_NEW_DEFAULT_{index}_{j}"
            defaults[symbol] = action, provider
            default_choices.extend((f"config {symbol}", f"    bool {quote(provider)}", f"    depends on {dependency}"))
        default_choices.extend(("endchoice", ""))
    if default_choices:
        lines.extend(('menu "Default providers by action"', f"    visible if {' || '.join(visible_choices)}",
                      *default_choices, "endmenu", ""))
    path.write_text("\n".join(lines), encoding="utf-8")
    return symbols, defaults


def select_interactively(registry, scaffold, default_path=None):
    try:
        import kconfiglib
        import menuconfig
    except ImportError as error:
        raise ValueError(
            f'Project menu unavailable ({error}). On Windows run: "{sys.executable}" -m pip install windows-curses'
        ) from error

    if default_path is None:
        default_path = scaffold.parents[2] / "fly-project" / "my-app"
    with tempfile.TemporaryDirectory(prefix="fly-new-") as temp:
        config = Path(temp) / "Kconfig"
        saved = Path(temp) / ".config"
        symbols, available_defaults = write_menu(config, registry, scaffold)
        menu_env = {"KCONFIG_CONFIG": str(saved), "FLY_NEW_INITIAL_PATH": str(default_path)}
        previous = {key: os.environ.get(key) for key in menu_env}
        os.environ.update(menu_env)
        try:
            while True:
                menuconfig.menuconfig(kconfiglib.Kconfig(str(config), suppress_traceback=True))
                if not saved.is_file():
                    return None
                selected = kconfiglib.Kconfig(str(config), suppress_traceback=True)
                selected.load_config(str(saved))
                packs = [pack_id for pack_id, symbol in symbols.items() if selected.syms[symbol].tri_value == 2]
                defaults = {action: provider for symbol, (action, provider) in available_defaults.items()
                            if selected.syms[symbol].tri_value == 2}
                try:
                    destination = project_destination(selected.syms["NEW_PATH"].str_value)
                    project_inputs(scaffold, from_registry(registry, packs, defaults))
                except (OSError, ValueError) as error:
                    print(f"Invalid project configuration: {error}", file=sys.stderr)
                    if input("Return to the project menu to revise the selection? [Y/n] ").strip().lower() not in (
                            "", "y", "yes"):
                        return None
                else:
                    return destination, packs, defaults
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def mcuboot_selected(composition):
    return any(pack.id == MCUBOOT_PACK for pack in composition.packs)


def shareable_origin(origin):
    if not origin or any(character.isspace() for character in origin):
        return None
    ssh_origin = SSH_ORIGIN.fullmatch(origin)
    if ssh_origin:
        host, path = ssh_origin.groups()
        if host.lower() == "github.com":
            repository = path.lstrip("/")
            if re.fullmatch(r"[\w.-]+/[\w.-]+", repository):
                return f"https://github.com/{repository}"
            return None
        return origin
    try:
        url = urlsplit(origin)
        if not url.hostname or not url.path or url.query or url.fragment or url.password:
            return None
        if url.scheme in ("http", "https") and url.username is None:
            return origin
        if url.scheme in ("ssh", "git"):
            return origin
    except ValueError:
        pass
    return None


def git_output(sdk_dir, *args):
    result = subprocess.run(
        ["git", "-C", str(sdk_dir), *args], capture_output=True, text=True,
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def sdk_lock(sdk_dir):
    # Read the configured URL before Git applies local URL rewrites.
    origin = shareable_origin(git_output(sdk_dir, "config", "--local", "--get", "remote.origin.url"))
    commit = git_output(sdk_dir, "rev-parse", "--verify", "HEAD")
    entry = git_output(sdk_dir, "cat-file", "-t", "HEAD:cmake/fly-configure.cmake")
    if not GIT_COMMIT.fullmatch(commit) or entry != "blob":
        commit = None
    return {"url": origin, "commit": commit}


def pack_files(scaffold, composition):
    files = list(scaffold.rglob("*"))
    destination_names = {item.relative_to(scaffold).as_posix().casefold() for item in files if item.is_file()}
    reserved = {
        "defconfig", "fly", "fly.lock", "fly.project.json", ".fly-root", ".git",
        ".vscode/settings.json", ".vscode/tasks.json",
        *(project_pack_path(pack.id) for pack in composition.packs),
    }
    if mcuboot_selected(composition):
        reserved.update(("boot/public.pem", ".fly-dev-keys"))
    destination_names.update(reserved)
    for item in files:
        local_path(scaffold, item.relative_to(scaffold).as_posix(), scaffold)
    for pack in composition.packs:
        if "firmware" in pack.data:
            release = pack.data["firmware"]["release"]
            require(local_path(pack.path.parent, release, pack.path).is_file(),
                    pack.path, f"Missing firmware.release: {release}")
        for item in pack.data["files"]:
            relative = item["destination"]
            destination = Path(relative.casefold())
            require(relative.casefold() not in destination_names and
                    not any(ancestor.as_posix() in destination_names for ancestor in destination.parents) and
                    not any(relative_name.startswith(destination.as_posix() + "/") for relative_name in destination_names),
                    pack.path, f"Destination would overwrite a scaffold file or another pack: {relative}")
            source = local_path(pack.path.parent, item["source"], pack.path)
            require(source.is_file(), pack.path, f"Pack source file missing: {item['source']}")
            destination_names.add(destination.as_posix())
            yield relative, source


def support_config(composition, field):
    values = {}
    description = field[len("config_"):].replace("_", " ")
    for pack in composition.packs:
        for line in pack.data.get(field, ()):
            symbol = assignment(line)
            require(values.get(symbol, line) == line, pack.path, f"Conflicting support {description} for {symbol}")
            values[symbol] = line
    return values


def render_defconfig(composition, files):
    template = composition.app.data["app"]
    lines = []
    if "board/defconfig" in files:
        lines.extend(files["board/defconfig"].read_text(encoding="utf-8").splitlines())

    lines.extend(support_config(composition, "config_defaults").values())
    template_config = "\n".join(template["config_defaults"])
    values = board_values(composition.board, composition.app)
    lines.extend(DEFCONFIG_TOKEN.sub(lambda match: values[match[1]], template_config).splitlines())
    resolved = {}
    for line in lines:
        symbol = assignment(line)
        if symbol:
            resolved[symbol] = line
        elif line.strip() and not line.startswith("#"):
            raise ValueError(f"Invalid board defconfig entry: {line}")
    for symbol, line in support_config(composition, "config_default_overrides").items():
        if symbol in resolved:
            resolved[symbol] = line
    for symbol, owners in composition.config_requirements.items():
        required = f"{symbol}=y"
        require(resolved.get(symbol, required) == required, ", ".join(owners),
                f"Required {required} conflicts with the default {resolved.get(symbol)}")
        resolved[symbol] = required
    return "\n".join(resolved.values()) + "\n"


def project_inputs(scaffold, composition):
    copies = dict(pack_files(scaffold, composition))
    return copies, render_defconfig(composition, copies)


def write_json(path, content):
    path.write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def creation_guidance(destination, composition):
    windows = os.name == "nt"
    command = "build" if composition.board.data["board"]["target_kind"] == "host" else "make-img"
    label = "build the native program" if command == "build" else "package your firmware"
    launcher = "build.bat" if windows else "./build.sh"
    cd = ("cd", "/d") if windows else ("cd", "--")
    tools = [tool_name(pack) for pack in composition.packs if pack.kind == "tool"]
    try:
        enter = user_guidance.command_line((*cd, destination), windows=windows)
    except ValueError:
        return f"Open the application directory shown above, then run {launcher} {command}."
    detail = f"Selected tools: {', '.join(tools)}\n" if tools else ""
    return f"{detail}Next · {label}\n  {enter} && {launcher} {command}"


def generate(sdk_dir, destination, name, composition, selection, defaults, copies, config):
    lock = sdk_lock(sdk_dir)
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Reserve the name before writing so another generator's output stays intact.
    destination.mkdir()
    try:
        shutil.copytree(sdk_dir / "templates/scaffold", destination, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for relative, source in copies.items():
            path = destination / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, path)
        for pack in composition.packs:
            path = destination / project_pack_path(pack.id)
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(pack.path, path)
        write_json(destination / "fly.project.json", {"schema_version": 1, "packs": selection, "defaults": defaults})
        write_vscode_scaffold(destination)
        (destination / "defconfig").write_text(config, encoding="utf-8")
        cmake_file = destination / "CMakeLists.txt"
        firmware = release = partition = app_link = ""
        if composition.board.data["board"]["target_kind"] != "host":
            firmware = '# 发布包默认使用工程名。\nset(FLY_FIRMWARE_NAME "${PROJECT_NAME}")\n\n'
            provider = next((pack for pack in composition.packs if "firmware" in pack.data), None)
            if provider:
                spec = provider.data["firmware"]
                app_link = " " + spec["app_link"]
                release = local_path(provider.path.parent, spec["release"], provider.path).read_text(encoding="utf-8")
                version = spec["app_version"]
            else:
                version = "0.1.0"
                release = "# 将 APP 发布为默认固件包。\nfly_add_firmware_image(default TARGETS fly_app)\n"
            partition = f'# 在此设置 APP 分区和发布版本。\nfly_target_partition(fly_app APP VERSION "{version}")\n'
        content = cmake_file.read_text(encoding="utf-8").replace("@PROJECT_NAME@", name)
        content = content.replace("@FIRMWARE_SETTINGS@\n", firmware)
        cmake_file.write_text(content.replace("@FIRMWARE_RELEASE@\n", "\n" + release if release else ""),
                              encoding="utf-8")

        # 只在创建时写出选中模块。此后增删源码完全由用户维护。
        app_cmake = destination / "app/CMakeLists.txt"
        sources = "".join(f'\n    "{item["destination"].partition("/")[2]}"'
                          for pack in composition.packs for item in pack.data["files"] if item.get("app_source"))
        content = app_cmake.read_text(encoding="utf-8").replace("@APP_SOURCES@", sources)
        content = content.replace("@APP_LINK@", app_link)
        if composition.app.data.get("cmake"):
            content += 'include("${FLY_WORKSPACE_DIR}/${FLY_PACK_APP_CMAKE}")\n'
        app_cmake.write_text(content.replace("@APP_PARTITION@", partition), encoding="utf-8")

        readme = destination / "README.md"
        board = composition.board
        host_system = None
        if board.data["board"]["target_kind"] == "host":
            host_system = for_board(sdk_dir / "arch", board.id, board.data["board"]).host_system
        content, guide = render(readme.read_text(encoding="utf-8"), destination, name, composition,
                                host_system, lock, mcuboot_selected(composition))
        readme.write_text(content, encoding="utf-8")
        if guide:
            tools_guide = destination / "docs/tools.md"
            tools_guide.parent.mkdir(exist_ok=True)
            with tools_guide.open("x", encoding="utf-8") as output:
                output.write(guide + "\n")

        agents = destination / "AGENTS.md"
        instructions = render_agents(agents.read_text(encoding="utf-8"), destination, composition, host_system)
        agents.write_text(instructions, encoding="utf-8")

        if mcuboot_selected(composition):
            sys.path.insert(0, str(sdk_dir / "packages/mcuboot"))
            from keygen import prepare_project
            prepare_project(sdk_dir, destination)
        write_json(destination / "fly.lock", lock)
        if os.name == "nt":
            (destination / ".fly-root").write_text(f"{sdk_dir}\n", encoding="utf-8")
        else:
            (destination / "build.sh").chmod(0o755)
            (destination / "fly").symlink_to(os.path.relpath(sdk_dir, destination), target_is_directory=True)
        subprocess.run(["git", "init", "--quiet"], cwd=destination, check=True)
        # The Git index keeps the launcher executable on filesystems without mode bits.
        subprocess.run(["git", "add", "--chmod=+x", "--", "build.sh"], cwd=destination, check=True)
    except BaseException:
        shutil.rmtree(destination)
        raise
    return lock


def run(sdk_dir, registry, args):
    scaffold = sdk_dir / "templates/scaffold"
    mcuboot = getattr(args, "mcuboot", False)
    empty_selections = not any((mcuboot, args.name, args.board, args.template, args.pack, args.no_tools, args.default))
    interactive = empty_selections and sys.stdin.isatty() and sys.stdout.isatty()
    try:
        if interactive:
            interpreter = prepare_python(sdk_dir)
            if interpreter is not None:
                return subprocess.call([str(interpreter), "-B", __file__, *sys.argv[1:]])
            picked = select_interactively(registry, scaffold, args.output)
            if picked is None:
                print("Project generation cancelled.")
                return 0
            destination, selection, defaults = picked
        else:
            required = {"<name>": args.name, "--board": args.board, "--template": args.template}
            missing = [key for key, value in required.items() if value is None]
            if missing:
                raise ValueError(f"Missing {', '.join(missing)}. Run 'fly.sh new' in a terminal to use menuconfig.")
            name = args.name
            if not PROJECT_NAME.fullmatch(name) or WINDOWS_RESERVED.fullmatch(name):
                raise ValueError("Use a portable project name with letters, digits, '-' or '_', starting with a letter or digit.")
            output = args.output if args.output is not None else sdk_dir.parent / "fly-project" / name
            destination = project_destination(output)
            board, app = f"board/{args.board}", f"app/{args.template}"
            selection = [board, app, *(args.pack or [])]
            if mcuboot and MCUBOOT_PACK not in selection:
                selection.append(MCUBOOT_PACK)
            if mcuboot and not args.no_tools and not any(pack.startswith("tool/") for pack in selection):
                selection.append("tool/jlink")
            defaults = parse_defaults(args.default)
        composition = from_registry(registry, selection, defaults)
        if args.no_tools:
            tools = [pack.id for pack in composition.packs if pack.kind == "tool"]
            if tools:
                raise ValueError(f"--no-tools conflicts with selected or required tool packs: {', '.join(tools)}")
        if interactive:
            name = project_name_from_path(destination)
        copies, config = project_inputs(scaffold, composition)
        if mcuboot_selected(composition):
            if "FLY_MCUBOOT_SIGNING_KEY" in os.environ:
                print("MCUboot: use the existing FLY_MCUBOOT_SIGNING_KEY and pin its public key.")
            else:
                print("MCUboot: create a new development key in .fly-dev-keys/ for testing only.")
        if interactive:
            print(f"Project: {name}\nDestination: {destination}\nPacks: {', '.join(selection)}")
            print(f"Defaults: {', '.join(f'{k}={v}' for k, v in defaults.items()) or 'automatic'}")
            if input("Create this project? [y/N] ").strip().lower() not in ("y", "yes"):
                print("Project generation cancelled.")
                return 0
        lock = generate(sdk_dir, destination, name, composition, selection, defaults, copies, config)
    except FileExistsError as exc:
        print(f"Cannot create project because a path already exists: {exc.filename}", file=sys.stderr)
        return 1
    except (ValueError, OSError, EOFError, subprocess.CalledProcessError) as exc:
        print(f"Cannot create project: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nProject generation cancelled.", file=sys.stderr)
        return 130

    print(f"Created {destination}")
    if mcuboot_selected(composition):
        print("Back up the unencrypted private key securely offline now. Do not publish it. "
              "A new key cannot restore trust. See boot/README.md.")
    print(f"{composition.board.label} | {composition.app.label}")
    if lock["commit"] is None or git_output(sdk_dir, "status", "--porcelain"):
        print("Before sharing this project, publish a compatible FLY commit and update fly.lock.", file=sys.stderr)
    if lock["url"] is None:
        print("Set a shareable FLY repository URL in fly.lock before sharing this project.", file=sys.stderr)
    if user_guidance.enabled():
        user_guidance.emit(creation_guidance(destination, composition))
    else:
        print("To build, run ./build.sh (or build.bat on Windows) from the new project.")
    return 0


def main():
    configure_cli_output()
    sdk_dir = Path(__file__).resolve().parents[2]
    if sys.argv[1:2] == ["keygen"]:
        # Key generation is independent of project templates and Python setup.
        sys.path.insert(0, str(sdk_dir / "packages/mcuboot"))
        from keygen import main as keygen_main

        return keygen_main(sys.argv[2:])
    try:
        registry = discover(sdk_dir / "templates")
        if not {"board", "app"} <= {pack.kind for pack in registry.values()}:
            raise ValueError("At least one board and one application pack are required.")
    except (ValueError, OSError) as error:
        print(f"Cannot load templates: {error}", file=sys.stderr)
        return 1
    parser = argparse.ArgumentParser(
        prog="fly", description=__doc__,
        epilog="Use the SDK launcher with doctor to check local build prerequisites offline.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    add_parser(commands, registry)
    commands.add_parser("keygen", help="Create a new MCUboot ECDSA-P256 key pair in a new directory.")
    args = parser.parse_args()
    if args.command == "packs":
        return list_packs(registry, args, sdk_dir / "templates/scaffold")
    return run(sdk_dir, registry, args)


if __name__ == "__main__":
    sys.exit(main())
