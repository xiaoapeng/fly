# FLY 命令参考

在 SDK 根目录运行 `./fly.sh`，在生成的应用根目录运行 `./build.sh`。Windows 使用 `fly.bat` 和 `build.bat`，子命令和参数相同。生成器和应用构建器均支持 `<命令> --help`。

## SDK 命令

| 命令 | 用途 |
| --- | --- |
| `doctor` | 离线检查 SDK 的本地构建前置条件。交叉工具链、Renode 和 J-Link 单独报告。 |
| `new` | 在终端打开生成菜单，选择新工程路径、板卡、APP 模板、兼容的功能包和工具包。 |
| `new <name> --board BOARD --template TEMPLATE` | 用指定组合生成独立应用，默认写入 SDK 同级的 `fly-project/<name>/`。可用 `--output PATH` 指定目标目录。 |
| `new <name> --board frdm-mcxn947-core0 --template TEMPLATE --mcuboot` | 生成带 BOOT 和签名 APP 的应用，默认选择 J-Link。模板可选 `baremetal`、`baremetal-nanosig` 或 `freertos-nanosig`。 |
| `keygen --output <新目录>` | 使用官方 imgtool 2.5.0 创建一对 MCUboot ECDSA-P256 开发密钥。不会替换任何已有路径。 |
| `packs [--board BOARD] [--template TEMPLATE]` | 列出包、能力、依赖和工具动作。传入板卡或模板可筛选兼容组合。 |

命令行生成时，用可重复的 `--pack ID` 加入工具包或标记为可选的 `support` 包。所选包会带入清单声明的依赖。用 `--no-tools` 要求整个选包组合不含工具包。用 `--default ACTION=PROVIDER` 为动作选择默认提供者，每个动作可设置一次。

嵌入式工程默认以工程名作为固件名。用 `--output PATH` 可以单独指定工程目录。

```sh
./fly.sh packs --board frdm-mcxn947-core0 --template baremetal-nanosig
./fly.sh new sensor-lab --board frdm-mcxn947-core0 --template baremetal-nanosig \
  --pack tool/jlink --pack tool/renode --default log=renode
```

### MCUboot 工程与开发密钥

`new --mcuboot` 选择 `support/mcuboot`。没有显式指定工具时默认选择 J-Link。加 `--pack tool/renode` 可只装 Renode。需要两者时显式指定两个工具包。Shell 示例仍会按依赖引入 J-Link。仅需构建和打包时，用 `--mcuboot --no-tools` 或单独选 `--pack support/mcuboot`。生成器使用 `FLY_MCUBOOT_SIGNING_KEY` 指定的现有私钥，或为新工程准备开发密钥。生成前提供私钥绝对路径可固定已有信任公钥。当前可选的烧录工具为 J-Link。构建时用环境变量 `FLY_APP_VERSION` 设置签名版本，格式为 `MAJOR.MINOR.REVISION+BUILD`。 [新工程完整流程](../guides/mcuboot-workflow.md)

如需单独创建一对开发密钥，在 SDK 目录运行 `./fly.sh keygen --output ./dev-keys`，Windows 命令提示符运行 `fly.bat keygen --output .\dev-keys`。父目录须已存在，目标目录须尚未创建。可以选择 SDK、FLY 应用、Git 工作树内或其他位置。若 imgtool 2.5.0 未在 PATH 中，用 `FLY_MCUBOOT_IMGTOOL` 指定其路径。

**请立即离线备份未加密的 `private.pem`。提交或发布前检查文件，避免误提交或公开私钥。** 单独生成的密钥可通过 `FLY_MCUBOOT_SIGNING_KEY` 选择。已有密钥请沿用原文件。生成新密钥无法恢复旧设备的信任。 [安装和使用步骤](../../packages/mcuboot/README.md#准备开发密钥)

## 应用命令

| 命令 | 用途 |
| --- | --- |
| `doctor [--action flash-run [--via PROVIDER]]` | 离线检查当前应用的构建前置条件，或单独检查选定运行方式的本机条件。 |
| `setup` | 按 `fly.lock` 安装或更新 SDK。若使用本地 SDK 覆盖，检查所选版本。 |
| `build [type] [-j N]` | 配置并编译应用，`-j` 或 `--jobs` 指定并行作业数。 |
| `components` | 重新配置 CMake，列出可直接传给 `target_link_libraries` 的 `fly::` 目标，包括板卡、组件集合和已注册的单个组件。 |
| `partitions` | 在支持分区配置的应用中校验根目录的 `partitions.json`，显示 Flash 分区地址和容量。无需编译或连接开发板。 |
| `menuconfig` | 打开终端 Kconfig 菜单。Windows 的 Python 环境需要 `windows-curses`。 |
| `loadconfig <file>` | 加载配置文件并重新生成 `build/config/`。 |
| `saveconfig [name]` | 保存最小配置。文件路径相对于应用目录，默认为 `defconfig`。 |
| `clean` | 通过 CMake 的 `clean` 目标清理编译产物，保留配置。 |
| `distclean` | 清除 `build/` 及其中的生成配置，保留 `image/`。 |
| `capabilities [--json]` | 查看应用所选包及依赖、能力、动作和工具状态。用 `--json` 输出机器可读的报告。 |
| `make-img [包名] [--via PROVIDER 或 --no-export]` | 生成通用固件包并按工程配置导出离线包。省略包名时使用 `default`。 |
| `flash-run [target] [--via PROVIDER]` | 用选定提供者加载并运行已发布的固件。 |
| `log [target] [--via PROVIDER]` | 用指定提供者读取实时或已保存的日志。 |
| `debug [target] [--via PROVIDER]` | 根据所选调试配置启动 GDB 会话。可用 `--profile PROFILE` 指定配置。 |
| `vscode [type]` | 配置 CMake 并生成本地 VS Code 和 clangd 设置。可用 `--artifact PATH` 绑定已有归档，或用 `--endpoint HOST:PORT` 配置外部 GDB 服务。 |
| `package_update [name] [-l]` | 更新组件包的源码依赖。省略包名时更新全部，`-l` 或 `--list` 列出可更新的包。先构建应用以配置 CMake。 |
| `package_mirror` | 用 `-l` 或 `--list` 查看镜像。用 `-e NAME` 或 `-d NAME` 启用或禁用镜像，用 `-u` 或 `--update` 重新测速。 |
| `add_path_env <path>` | 在 SDK 的 `.PATH.env.json` 中追加工具路径。构建脚本会把记录的路径放在原有 `PATH` 前面。 |

直接运行 `./build.sh` 等同于省略构建类型的 `./build.sh build`，沿用上次配置的构建类型，首次默认 `Release`。可以直接运行 `./build.sh -j 8` 指定作业数。

```sh
./build.sh --help
./build.sh components
./build.sh build Debug -j 8
./build.sh capabilities --json
./build.sh make-img --list
./build.sh make-img
```

`components` 和 `make-img --list` 都会运行 CMake 配置，首次运行可能需要下载依赖。两者均不编译、不生成发布包、不连接设备。只想离线查看选包和工具状态时，运行 `capabilities`。

- 已配置的工程默认沿用当前构建类型、缓存选项和发布版本。查询期间的 `FLY_APP_VERSION` 环境变量不会覆盖已保存的版本。
- 尚未配置工程或查询另一种构建类型时，命令在临时目录里按当前 Kconfig 和工程默认值配置。例如在 Release 工程里运行 `make-img --list --build-type Debug`，不会带入 Release 构建目录中的 `-D` 选项，也不会改变下次构建类型。
- 工程或 SDK 路径变化时，查询会停止并保留缓存。请先确认 SDK 选择并记下需保留的 `-D` 选项，再显式重新配置或构建。

旧的 `rttlog` 已弃用，请用 `log`。

### MCUboot 示例命令

生成的 MCUboot 应用用 `make-img` 发布 BOOT 和签名 APP，用 `make-img app-only` 单独发布同一签名 APP。用 `flash-run app-only` 直写兼容设备的 APP 主槽。交互终端在打包后按本次固件筛选运行提示。Renode 没有预装 BOOT，仿真请使用完整的 BOOT + APP 包。`flash-run --list` 只检查工具环境。

创建时选入 `--pack support/mcuboot-shell` 才会生成 `fw` 命令和 `fw_send.py`。设备端用 `fw status` 查询版本和状态。PC 端用 `python3 fw_send.py --shell-session ID APP.signed.bin` 共享 `log --via jlink` 开启的 RTT 会话。默认下发到 `ready`，加 `--activate` 后会验证候选归档、试启动并等待 APP 自检确认。 [用法和限制](../guides/mcuboot-workflow.md#试启动确认和回退)

## 环境诊断

在 SDK 目录运行 `./fly.sh doctor`。在应用目录运行 `./build.sh doctor`，或用 `./build.sh doctor --action flash-run --via renode` 单独检查仿真所需的本机条件。Windows 使用 `fly.bat` 和 `build.bat`。查询运行方式时，可以显式指定工具，也可沿用 `flash-run` 的默认提供者或唯一候选。

应用的编译器探测优先使用构建目录中的 `CMAKE_C_FLAGS`，即使该项为空也沿用缓存。缺少该项时才从环境变量 `CFLAGS` 读取初值。macOS 宿主还会核对 `CMAKE_OSX_ARCHITECTURES`。如果自定义参数超出离线探测范围，诊断会报告 `UNVERIFIED`。请在同一环境运行实际构建，核对 `build/cmake/compile_commands.json` 中的参数。

退出码 `0` 表示所查任务的本地条件已核实，或构建依赖可以在首次构建时自动准备。`1` 表示必要条件受阻或未验证，`2` 表示参数或提供者选择错误，`130` 表示用户中断。诊断只在临时目录探测本地工具和前置条件，不下载依赖、构建应用、检查固件或连接设备。[旧版 SDK 与启动器](../guides/sdk-setup-upgrade.md#旧版应用的环境排查)

## 交互式构建提示

终端交互时，构建和打包保留原始输出，同时显示本次产物及可执行的后续操作。通用 ZIP 和工具专用导出各自显示实际文件名及绝对路径。打包后给出的运行命令通过 `--artifact` 指向本次归档，之后再次打包也会运行这份固件。有仿真日志时，运行结束会显示本次的 RTT 文件路径。

标准输出或标准错误接入管道或重定向时，FLY 仅输出原有结果。给 CI 或 IDE 分配伪终端时，可设置 `FLY_GUIDANCE=0` 关闭新增提示。提示开关和重定向不影响 `make-img` 发现新增打包目标或重新配置工程。Windows 命令提示符使用 `set "FLY_GUIDANCE=0"`。

## 固件动作参数

- `make-img --list` 按 `fly_add_firmware_image` 的声明列出固件包名和包含的分区，再列出导出工具及状态。没有导出工具时仍可查看固件包。`flash-run`、`log` 和 `debug` 的 `--list` 查询各自动作的提供者。省略 `--via` 时使用已配置的默认提供者，或在仅有一个候选时自动选择。
- 固件包名由 `fly_add_firmware_image()` 的第一个参数决定。把包名作为位置参数传给 `make-img`，例如 `./build.sh make-img app-release` 或 `build.bat make-img boot-release`。确认包名不存在时，交互终端会列出 SDK 已登记的发布包及对应命令。应用自定义的打包目标仍可用明确包名调用。多个分区可共用一份包，也可独立发布。 [打包声明与示例](../guides/application-workflow.md#配置固件分区)
- 固件动作省略包名时使用 `default`。用 `--build-type TYPE` 指定构建类型，省略时读取当前 CMake 配置，首次默认 `Release`。
- `--artifact PATH` 选取已有固件包的 `manifest.json`。例如 `make-img --via jlink --artifact PATH` 可导出已有固件。只接受 `schema_version` 为 `3` 的清单。旧版归档须从原工程[重新打包](../guides/sdk-setup-upgrade.md#更新固件包声明)。校验时会核对归档芯片型号与当前应用是否一致。所选工具包仍使用当前应用的板卡、核心和工具设置运行。
- `--tool ID=PATH` 可覆盖本次命令使用的工具路径，可以重复传入。用 `capabilities --target TARGET --build-type TYPE` 查看对应目标和构建类型的工具状态，用 `--endpoint HOST:PORT` 指定外部调试服务的地址。
- Renode 的 `flash-run` 支持 `--duration-ms N`，可指定 1 到 60000 毫秒的虚拟运行时间。
- 调试多分区固件归档时，用 `debug --artifact PATH --partition PARTITION` 选择分区。外部 GDB 服务使用支持该模式的调试配置，并用 `--endpoint HOST:PORT` 指定地址。

`make-img` 在有默认导出工具或只有一个导出工具时同时生成离线 ZIP。没有导出工具时只生成通用包。多个导出工具且未设默认时，在构建打包前列出选择。用 `--via PROVIDER` 明确选用工具，或用 `--no-export` 只生成通用包。两个选项互斥。

`make-img --artifact PATH` 只校验所选的已有归档，追加 `--via PROVIDER` 才会导出该归档。普通打包的 JSON 仍返回通用包清单和完整工件 ID。显式导出返回导出结果，其 `archive_path` 指向实际 ZIP。 [离线包用法](../guides/application-workflow.md#使用-j-link-离线包)
