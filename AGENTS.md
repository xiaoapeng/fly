# 仓库协作规范

## 项目概览

FLY 是一套嵌入式固件构建、打包、烧录和调试工具。固件使用 C，工具使用 Python 3。构建由 **CMake + Kconfig** 驱动，通过 `kconfiglib` 处理类似 Linux 内核的配置。

- 在 SDK 目录运行 `./fly.sh new` 或 `fly.bat new` 创建应用。应用的 `build.sh`（Linux/macOS）或 `build.bat`（Windows）调用 SDK 的 `tool/python/build.py`，再由它调用 CMake。
- 应用的 `Kconfig` 生成 `build/config/.config`，再由该配置生成 `build/config/.config.cmake` 和 `build/config/autoconf.h`。
- 应用根目录的 `CMakeLists.txt` 是构建入口。`cmake/fly-configure.cmake` 在 `project()` 前准备 Kconfig 和工具链，随后 `cmake/fly-sdk.cmake` 加载 SDK 的架构和组件包。
- GitHub Actions 为板卡清单中已注册的 ARM 目标和三个宿主平台生成工程。夜间任务以 Release 模式运行 ARM 构建矩阵。必需检查见 [持续集成说明](docs/CI.md)。
- 仓库根目录的 `CLAUDE.md` 是本地 OMC 编排配置，由 Git 忽略。

## 目录结构

- `arch/<vendor>/<family>/` 提供芯片支持。架构清单 `arch.json` 声明稳定 ID、ISA、工具链和 CPU 构建配置，供 Kconfig、CMake 和 CI 共用。芯片目标拥有与器件宏对应的启动文件和默认 `SystemInit`。板卡清单引用架构 ID，存在多个构建配置时还需选择 `arch_profile`。
- `templates/` 包含工程骨架、板卡包、APP 包和工具包。共享实现按板卡、APP、日志职责归位，由包清单声明依赖。生成的应用是独立仓库，默认位于 SDK 同级的 `fly-project/` 下。
- `package/<name>/` 存放可复用组件。芯片厂商源码与组件 Git 依赖通过 `fly_fetch_git_project()` 按提交缓存到 SDK 的 `dl/`。构建使用函数返回的源码目录，版本与补丁不同的工作树分别保存。
- `cmake/` 存放工具链文件、组件包辅助函数（`fly_register_package_library`、`fly_link_package_libraries`）和通用固件打包目标。
- `tool/python/` 中的 `build.py` 调度构建，`project_actions.py` 调度包注册的动作，`firmware_payload.py` 生成并校验公共固件包，`fetch_git_project.py` 按镜像设置拉取 Git 仓库。
- `tool/test/` 下的 `check_standalone_projects.py` 验证工程配置、ARM 和宿主构建、固件打包及 SDK 安装。
- `.github/workflows/` 下的 `ci.yml` 负责 PR 检查，`nightly.yml` 负责夜间 Release 构建和打包冒烟测试。PR 描述模板位于 `.github/pull_request_template.md`。
- `resource/git.mirror-source.json` 用于初始化本地 `.git.mirror-source.json`。本地文件由 Git 忽略，可配置镜像以加快在中国大陆拉取依赖。
- `templates/tools/jlink/assets/` 的随附二进制由 Git LFS 管理。工具包从 SDK 读取资源，应用生成时只复制清单中列出的文件。

## 职责归属与依赖方向

- SDK 提供芯片支持、可复用组件以及构建、调试和打包工具。板级初始化和默认 Flash/RAM 布局归板卡包。每个工具用一个模板包声明自己的烧写、运行、日志、调试和导出动作。探针参数、仿真模型和 GDB 服务归各工具包，目标侧日志由工具依赖的日志包提供。
- 通用 Python 和 CMake 代码通过清单字段、目标属性和显式参数读取差异。模板显示名、组件选择、必需的板卡数据和启动文案由清单或模板配置声明。板卡专用地址和组件专用的编译选项例外由对应板卡或组件维护。使用现有能力的新板卡或模板只需提供自身的数据和源码。
- 应用根目录声明固件目标和打包分区清单。`app/CMakeLists.txt` 登记应用源码。板级 CMake 选择芯片目标及其链接依赖。`fly.project.json` 记录所选包和动作默认提供者，公共调度器按包清单解析执行。 [模板说明](templates/README.md)
- 命令行和直接运行 CMake 时共用 SDK 选择和版本校验逻辑。用户显式指定的 SDK 路径与解析后的实际路径分开处理。分享应用时，把 SDK 锁定到配置的远端上可获取的提交，并在未设置本地 SDK 覆盖的干净克隆中验证安装、构建及适用的打包流程。

## 构建脚本子命令

在应用根目录运行 `./build.sh` 或 `build.bat`。改动公开命令时，同步更新[命令参考](docs/reference/cli.md)及受影响的使用示例。

## 固件打包与烧录目标

应用根目录通过 `fly_add_firmware_image()` 声明通用打包分区，生成 `<name>_make_img` 目标。默认名称为 `default`。`flash-run` 让烧写和仿真提供者根据通用 `manifest.json` 加载最终 BIN 并启动。需要专用 ZIP 的工具包在自己的 `pack.json` 中注册 `export`，复用同一份固件和配套符号。

## 组件包

- 各 `package/<name>/CMakeLists.txt` 通过 `fly_register_package_library(<target>)` 注册自己的库目标。该函数定义在 `cmake/package.cmake`。
- 用 `if(CONFIG_PACKAGE_<NAME>)` 控制是否注册组件。在 `menuconfig` 中关闭组件后，它就不会参与构建。
- 工程的可执行目标调用 `fly_link_package_libraries(<exec>)`，链接所有已启用的组件。需要时可为各组件单独设置 `target_compile_definitions` 和 `target_include_directories`。

## 构建环境与工具链

- 用 `FLY_PYTHON` 指定启动脚本的初始解释器。带齐参数的新建命令和 `setup` 只需要 Python 标准库。
- 交互式生成、应用配置和构建共用所选 SDK 目录下的 `.venv`。FLY 在首次需要时创建该环境并安装 `kconfiglib` 和 `requests`。选择同一个 SDK 目录的应用共用一份环境。
- 设置 `FLY_AUTO_SETUP_PY=0` 可关闭自动安装。此时可使用已有的 SDK 环境，或用已装齐依赖的 Python 启动。Windows 的生成菜单和 `menuconfig` 还需要在实际使用的环境中安装 `windows-curses`。
- 构建脚本自动查找 CMake 的构建工具，优先使用 `ninja`，其次使用 `make`（Windows 下也从 PATH 查找）。两者都找不到时会报错。
- 构建脚本从 `PATH` 查找工具链及调试器。可在应用目录运行 `./build.sh add_path_env <dir-to-bin>`，把工具所在目录加到后续构建的搜索路径最前面。设置记录在 SDK 中由 Git 忽略的 `.PATH.env.json`。
- 编译产物和生成的配置位于应用的 `build/`，固件包和压缩包位于 `image/`。VS Code 读取应用生成的 `.vscode/launch.json`。

## 编码约定

- C 的函数名和变量名使用 `snake_case`，宏使用 `UPPERCASE`。生成应用的固件目标名为 `fly_app`。
- FLY 对外提供的 CMake 函数采用 `fly_<动词>_<对象>`。SDK 私有辅助函数以 `_fly_` 开头，应用自己的 CMake 封装以 `app_` 开头。
- 先链接板卡选定的架构目标及其依赖库，再调用 `fly_link_package_libraries(<exec>)`。芯片专用库及其链接顺序由板级配置管理。
- 工程骨架为可执行目标设置告警选项，并用 `fly_add_package_compile_options()` 将选项传给组件包。需要例外的组件自行声明 `FLY_EXCLUDED_PACKAGE_COMPILE_OPTIONS` 目标属性。

## 审阅与验证

- 遇到描述不明确的问题，先确认具体文件、符号和调用链。审查依赖时，先确定行为应由哪一层负责，并查清改动会影响哪些调用方，再调整实现。
- 可选功能的开关同时管住头文件引用、调用和链接依赖。验证生成工程的默认配置。支持增量切换时，在同一个构建目录关闭功能并重新构建。
- 分别报告工程生成、编译链接、固件包完整性和实板烧录或运行的验证结果。打包或布局有变动时，核对实际固件地址和打包后的字节，包括尾部 CRC 和填充。报告运行结果时，说明实板上的观察结果或所用的测试环境。

## 拉取请求与持续集成

沿用 nanosig 上游的分支保护原则。**所有交付都走拉取请求（PR）。必需检查全部通过后才能合并，主分支保持线性历史。**

1. 在特性分支提交改动并创建 PR。禁止直接向 `master` 推送交付改动，主分支上的推送检查只作事后兜底。
2. 必需检查（`kconfig`、`arm-build`、`host-linux`、`host-macos`、`host-windows`）全部通过后才合并。分支保护启用 `strict` 且特性分支落后时，先同步 `master` 再重跑。这五项曾因上游 `eventhub` 的 Apple Clang C11 原子操作问题及 `ehshell` 在 MinGW 缺少 `bzero`、`isprint` 而暂缓，现已通过 `96916a7`、`a1c1bcf` 修复并全部设为必需。
3. 统一用变基方式合并（`gh pr merge --rebase`）。合并后删除特性分支，切回本地 `master` 并用 `git pull --ff-only` 同步远端。如果切换会覆盖未提交的改动，或本地 `master` 已分叉，保留现场并报告。禁止自动丢弃改动或重置分支。
4. 本地先跑 `python3 tool/test/check_standalone_projects.py --matrix config`。涉及 ARM 或宿主工程时，用同一脚本运行 `--matrix arm` 或 `--matrix host`。
5. 新增模板或板卡时，在本包清单中声明所需或提供的能力。生成器和 CI 使用相同的兼容性解析。
6. 更改检查任务名称时，同时更新分支保护中的 `contexts`。 [分支保护和合并配置](docs/CI.md)

## 提交与 PR 说明

- 提交说明采用表情符号和约定式提交格式，例如 `✨ feat(scope): ...`、`🐞 fix(scope): ...`、`🧪 test: ...`、`📃 docs: ...`、`🔧 chore/fix: ...`、`🧹 chore: ...`、`🎈 perf: ...` 和 `🔨 refactor: ...`。
- 一个提交只包含一项独立改动，并带上该改动所需的 Kconfig 和 defconfig。
- 用户要求先审阅时，将改动留在工作区，并给出受影响的文件和验证结果。获准执行的每一步都要验证到位，合并时包括必需的持续集成检查及最终分支状态。
- PR 描述应列出目标板卡或工程、所用的 `defconfig`、实际运行的构建和测试命令，以及运行证据。涉及命令行交互或网络功能时，附上 RTT 日志截图。 [PR 描述模板](.github/pull_request_template.md)
- 回归构建使用在 SDK 仓库之外新生成的应用。 [持续集成说明](docs/CI.md)

## 禁止提交的文件

以下文件和目录由 `.gitignore` 忽略，可在本地使用。

- `.config`、`.config.old`、`auto-generate/`
- `.PATH.env.json`、`.git.mirror-source.json`、`.cache/`
- `build/`、`image/`、`dl/`
- `tool/python/__pycache__/`、`.venv/`
- `.vscode/`、`.clangd`、`.codex`、`.claude/`、`.omc/`、`CLAUDE.md`

## 文档

`README.md` 提供快速开始，`AGENTS.md` 记录仓库协作规范。`docs/` 收录应用指南、贡献步骤、设计和参考资料。板卡和组件的实现细节随源码维护。 [文档索引](docs/README.md)
