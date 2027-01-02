# 安装、切换与升级 SDK

应用仓库通过 `fly.lock` 记录 SDK 的 Git 地址和完整提交哈希。SDK 远端分支继续更新时，应用仍使用锁定的提交。

## 安装锁定的 SDK

克隆应用后，装好 Git 和 Python 3.8 或更新版本，在应用根目录运行下面的命令。构建前还需准备 CMake 和目标工具链。 [构建环境](application-workflow.md#准备环境)

```sh
./build.sh setup
./build.sh build Debug
```

Windows 运行 `build.bat setup` 和 `build.bat build Debug`。`setup` 将锁定的 SDK 安装在应用的 `fly/` 目录下，版本库忽略该目录。安装完成后也可从应用根目录直接运行 CMake。 [直接运行 CMake](application-workflow.md#直接运行-cmake)

## 使用本地 SDK

应用的构建脚本和 CMake 共用 SDK 解析器，依次查找 `FLY_ROOT`、应用根目录的 `fly/` 目录或链接、`.fly-root` 路径文件。直接运行 CMake 时，显式传入的 `-DFLY_SDK_DIR=/path/to/fly` 优先。CMake 分开记录显式路径设置和实际解析出的 SDK 路径。

有提交锁定时，SDK 的 `HEAD` 必须和 `fly.lock` 一致。版本检查是只读的。手动选择的工作树可以包含本地改动，锁定值仍取该工作树的 `HEAD`。没有 `fly.lock` 或 `commit` 为 `null` 的应用也可使用本地 SDK。用 `setup` 从远端安装需要 Git 地址和完整提交哈希。

遇到版本不匹配时，可以切换到与锁文件一致的本地工作树，或清除 `FLY_ROOT` 和 `.fly-root` 等本地路径设置，移开手动放置的 `fly/` 后重新运行 `setup`。如果直接配置 CMake 时使用过 `FLY_SDK_DIR`，也应更新或清除缓存中的这一项。

## 旧版应用的环境排查

`./build.sh doctor` 和 `build.bat doctor` 需要锁定的 SDK 与应用内启动器均支持诊断。仅修改 `fly.lock` 不会同步应用中的 `build.sh`、`build.bat` 和 `tools/python/`。保留旧版锁定时，可先运行原版的 `./build.sh --help` 和 `./build.sh build --help`，根据构建错误排查环境。支持包动作查询的版本可运行 `./build.sh capabilities` 或 `./build.sh flash-run --list`。Windows 用对应的 `build.bat` 命令。也可按[平台环境指南](first-run-environment.md)手动核对编译和运行工具。

构建摘要和下一步提示也由本版配套的应用启动器启用。沿用旧启动器的应用继续使用原有构建入口和输出。

## 升级 SDK

1. 用当前 SDK 将需要保留的构建配置存入 `defconfig`，保存应用改动。
2. 合并新版 SDK 所需的板级和工程骨架变更。 [迁移工程工具目录](#迁移工程工具目录) · [同步 CMake 工程骨架](#同步-cmake-工程骨架) · [更新固件包声明](#更新固件包声明) · [同步 J-Link 离线导出](#同步-j-link-离线导出) · [迁移早期板卡工程](#迁移早期板卡工程)
3. 更新 `fly.lock` 中的锁定提交。若 `fly/` 由 `setup` 管理，重新运行 `./build.sh setup` 或 `build.bat setup`。如果锁文件中的 Git 地址变了，先移开原有的 `fly/`。使用本地 SDK 的应用则切换到锁定的提交。
4. 重新构建应用，并在需要发布固件时重新打包。 [构建](application-workflow.md#配置并构建) · [打包](application-workflow.md#打包固件)

旧版工具可能在 CMake 缓存或 VS Code 配置中自动写入 `FLY_SDK_DIR`。迁移后，清除这类自动生成的设置再配置。显式使用 `-DFLY_SDK_DIR=/path/to/fly` 的应用可用该参数继续指定所需 SDK。

已有工程要让独立板级时基和 RTT 日志库采用工程警告，请在升级 SDK 后对照同组合新工程同步 `board/timebase.cmake` 和 RTT 的 `sink.cmake`。新脚本依赖 [fly_apply_project_warnings](../reference/template-api.md#cmake-扩展点)。

升级 SDK 后，运行 `./build.sh --help` 查看应用命令。若 `setup --help` 仍显示内部脚本名，请对照同版本新工程同步 `tools/python/setup_fly.py`。新版 `make-img --list` 会配置工程以查询固件包，离线查看工具请用 [`capabilities`](../reference/cli.md)。

已生成的 Renode 工程要使用打包后的固件兼容性提示，请对照相同组合的新工程同步 `tools/packs/tool/renode/actions.py`。保留自定义脚本时，若脚本与 SDK 审定版本不同，运行提示会标明无法核实。普通 FRDM-MCXN947 工程可以移除 `partitions.json` 中未使用的 `boot` 和 `slot`，保留原有 `storage`。使用 MCUboot 的工程保留全部字段。

### 迁移工程工具目录

如果应用仍有 `tool/`，升级到使用 `tools/` 的 SDK 时需要同步更新工程副本。先保存自定义文件，用目标 SDK 在临时目录生成相同组合的工程。MCUboot 工程沿用原签名密钥。

1. 将工程的 `tool/` 改为 `tools/`。已有同名目录时逐项合并。对照新工程同步 `build.sh`、`build.bat`、根 `CMakeLists.txt` 和 `Kconfig`、`tools/cmake/`、`tools/python/`、`tools/packs/` 及随附工具脚本。根 `Kconfig` 应加载 `$(FLY_SDK_DIR)/packages/Kconfig`。FRDM-MCXN947 还要同步 `board/board.cmake`，启用 MCUboot Shell 时同步 `fw_send.py`。保留项目设置和私钥忽略规则。
2. 更新自定义脚本、IDE 和 CI 中的路径。例如把根 CMake 的 `tool/ota.py` 改为 `tools/ota.py`。保留包 ID，安装后的 J-Link 清单路径是 `tools/packs/tool/jlink/pack.json`。离线 ZIP 内的 `tool/jlink/` 继续由导出器管理。
3. 如有直接引用 SDK 内部路径的脚本，按[目录对照表](../design/template-evolution.md#阶段-7-统一-sdk-与生成工程的目录命名)更新。移开旧构建目录，按上面的升级步骤同步锁定版本并重新配置。运行 `./build.sh doctor` 或 `build.bat doctor`，核对所选工具，再构建并检查发布包中的自定义附件。

### 同步 CMake 工程骨架

用目标 SDK 在临时目录生成同板卡、同 APP 模板、同功能和同工具组合的新工程。MCUboot 工程在生成前通过 `FLY_MCUBOOT_SIGNING_KEY` 选择原私钥。已用 `fly_target_partition()` 的工程先同步 `tools/cmake/app-sdk.cmake`，新版 `app_add_sdk_check()` 由 SDK 在根目录调用一次。若 `boot/CMakeLists.txt` 还传入 `APP_TARGET`，移除该参数及其值，在 APP 的 `target_link_libraries()` 中加上 `fly::mcuboot-app`。同时合并 `board/board.cmake` 的布局变更，端口脚本由 SDK 提供，保留原有分区、业务代码和密钥。重新配置后分别构建 BOOT、APP，再核对签名包中的版本和分区。

旧工程如果仍依赖 `FLY_PACK_TARGET`、`fly_finalize_application()` 或自行生成 `fly-packs.cmake`，升级时需要同步下列文件。

1. 对照新工程的根 `CMakeLists.txt` 合并项目名、编译参数、LTO 和固件名。将 `APP_WARNING_OPTIONS` 迁入 `PROJECT_WARNING_OPTIONS`。保留应用源码、配置和密钥。
2. 从 `tools/packs/app/<模板>/pack.json` 移除 `app.firmware_target`，将原目标名写进 `app/CMakeLists.txt` 的 `add_executable()`。按[模板接口](../reference/template-api.md#cmake-扩展点)合并源码、分区、版本及链接依赖。在该子目录调用 `fly_configure_application()`，移除根目录的 `fly_finalize_application()`。根目录先添加 `app`，再按需添加 `boot`，最后声明签名和打包目标。宿主跳过分区绑定与发布。
3. MCUboot 工程对照[启动与发布目标](mcuboot-workflow.md#查看启动与发布目标)，同步新工程的 `boot/` 和 `tools/packs/support/mcuboot/pack.json`。使用 Shell 时同步 `tools/packs/support/mcuboot-shell/pack.json` 和 `boot/shell.md`，更新 README 中的链接。把旧 `mcuboot/project.cmake` 的自定义构建逻辑迁入 `boot/CMakeLists.txt`，签名和组包保留在根目录。核对 `boot/public.pem` 与旧 `mcuboot/public.pem` 对应同一把密钥，再移除旧入口。更新脚本中的公钥路径，保留原私钥。
4. 移除原根目录手写的清单转换、板卡和支持包装配、组件链接、符号处理及工具注册。确认自定义内容已迁出后删除旧 `tools/cmake/app-tools.cmake`，保留解析 SDK 的 `tools/cmake/app-sdk.cmake`。
5. 更新锁定提交并切换 SDK 后，按[工程装配顺序](../../templates/README.md#工程装配)核对构建和工具动作。MCU 工程重新打包，检查清单中的分区和版本。以后 SDK 内部装配流程的修复随锁定版本更新，应用已复制的板卡和功能包仍需按变更内容单独合并。

对照新工程合并 `board/board.cmake`、时基脚本和所选日志后端的 CMake 文件。自定义板卡的 `fly_configure_board(target)` 接收接口库，用 `INTERFACE` 传递板级源码、头文件目录和链接选项。函数内用 `CMAKE_CURRENT_FUNCTION_LIST_DIR` 定位定义所在目录，用 `FLY_WORKSPACE_DIR` 定位应用根目录。

从共享 `.venv` 恢复逻辑引入前的版本升级时，还需将新工程的 `tools/cmake/app-sdk.cmake` 同步到原应用，合并应用在该文件里的自定义改动。该文件随应用保存，更新 `fly.lock` 时需完成这一步。

升级后在应用根目录运行 `cmake -S . -B build/cmake`，让已有构建目录使用新版 SDK 解析逻辑。即使 SDK 的 `.venv` 已移走，该步骤也会清除属于该 SDK 的失效解释器缓存，重新选择可用 Python。之后可继续运行 `cmake --build build/cmake`。

### 更新固件包声明

**发布版本**　将原 `FLY_FIRMWARE_VERSION` 或 `FLY_APP_VERSION` 的默认值填入 `app/CMakeLists.txt` 的 `fly_target_partition(... APP VERSION ...)`，将 `FLY_BOOT_VERSION` 的值填入 `boot/CMakeLists.txt` 的 `fly_target_partition(... BOOT VERSION ...)`。MCUboot 旧签名版本 `FLY_MCUBOOT_VERSION` 同样迁入 APP 的 `VERSION`，CI 使用 `FLY_APP_VERSION` 覆盖签名版本。重新打包后核对[分区版本和签名](mcuboot-workflow.md#同一次发布的交付方式)。

**发布目录**　先保存需要的历史 ZIP，更新自动化脚本中的[清单路径](application-workflow.md#打包固件)。使用 J-Link 的工程还需[同步离线导出脚本](#同步-j-link-离线导出)。重新运行 `make-img`，按输出的清单路径重新绑定调试器。需要固定版本时，绑定独立解压目录中的清单。

**固件格式变更**　当前 SDK 只接受 `schema_version` 为 `3` 的清单。第 1、2 版归档不能直接校验、导出、烧录、仿真或调试。SDK 不会转换或删除旧文件。遇到 `Unsupported firmware manifest version` 时，请从工程重新构建。

1. 用当前 SDK 在新目录生成同板卡、同模板、同工具组合的工程，迁入业务代码和自定义配置。若在原工程升级，对照新模板移除 `CONFIG_FACTORY_DATA_SUPPORTED` 配置、`factory-data` 包引用、`firmware_info.c` 及其头文件和 `fly_log_firmware_info()` 调用。SDK 已移除该查询接口和启动时的固件 CRC 自检。
2. 检查每个 `fly_add_firmware_image()` 声明。移除早期的 `BOARD_ID`、`CORE_ID` 和 `BOARD_MANIFEST`，保留 `CHIP`。外部 BIN 请使用供应商原件，打包器会原样保留输入的所有字节。 [打包声明与示例](application-workflow.md#配置固件分区)
3. 在应用根目录运行 `./build.sh make-img`，Windows 使用 `build.bat make-img`。此次不要传 `--artifact`。将自动化和调试配置指向新生成的清单，按分区的 `bin` 记录读取长度和 SHA-256。旧字段 `raw` 和 `trailer` 已移除。

### 同步 J-Link 离线导出

已有工程启用 [FILES 附件](application-workflow.md#附带自定义-ota-文件) 前，请同步 J-Link 提供者，确保离线包清单只引用包内文件。应用仓保存了生成时的 J-Link 提供者脚本。升级 SDK 会采用新的默认导出规则。离线 ZIP 的启动器和 RTT 配置由应用内的提供者决定。要启用新版离线脚本，请用新版 SDK 临时生成同板卡、同 APP 和同工具组合的工程，将其 `tools/packs/tool/jlink/flash_actions.py` 合并到应用，保留自己的脚本逻辑和 `pack.json` 工具设置。同步后重新执行 `make-img --via jlink` 再分发。已有离线 ZIP 不会自动获得烧录完成检查。旧提供者导出的 ZIP 若缺少 `download_sha256`，新版烧录脚本会拒绝启动。只需要通用包的自动化可改用 `make-img --no-export`。 [使用 J-Link 离线包](application-workflow.md#使用-j-link-离线包)

### 迁移早期板卡工程

**新版板级 C 接口没有旧名称或兼容别名。** 更新 `fly.lock` 不会替换应用内的文件。用目标 SDK 在临时目录生成同板卡、同 APP 模板、同工具及功能包组合的新工程。以新工程为基准迁入原业务、引脚、时钟、链接布局和自定义配置。

| 板卡 | 核对项 |
| --- | --- |
| `gd32f103rc` | `board/board.cmake` 链接 `arch-gd32f10x-hd`，该目标提供器件宏 `GD32F10X_HD`。 |
| `stm32f030x8` 等 STM32 板卡 | 同步 `board/board.cmake` 和共享的 `board/stm32-board.cmake`。新版芯片目标提供器件头和系统初始化源码。 |
| `stm32h750vb` | 同步 STM32 的 CMake 变更，并在 `tools/packs/board/stm32h750vb/pack.json` 的 `board` 对象中加入 `"arch_profile": "cm7"`。 |

若在原工程中合并，按新工程同步根目录和应用的 CMake、`board/`、`app/main.c`、`fly.project.json` 及 `tools/packs/` 中对应包的清单和脚本。按[新版板级接口](../reference/template-api.md#应用可调用的接口)更新调用方，移除已替换的旧文件、声明和编译项。

- **构建和调试**　动作索引移到各自的 CMake 构建目录，默认路径为 `build/cmake/actions.json`。同步新模板的调试工具文件，重新构建并运行 `./build.sh vscode Release` 更新本地调试任务。自定义脚本若读取旧的 `build/config/actions.json`，请改用对应构建目录下的索引。
- **板卡和日志**　`support/board-api` 独占 `board/include/board/board.h`、`board/include/board/log.h`、`board/reset.c` 和 `board/log.c`。初始化、空闲和复位引入 `<board/board.h>`。原应用层日志迁至 `<board/log.h>`，字符串用 `board_log_write_str()`，字节用 `board_log_write()`。同步 nanosig 日志适配和所选日志包的实现，保证只有一个字节写入实现。
- **应用源码清单**　在新目录生成同一组合，迁移业务源码和私有编译参数。把旧 `app/configure.cmake`、`app/nanosig.cmake` 和 `mcuboot/console.cmake` 里自行增加的源码合并到[应用源码清单](application-workflow.md#管理应用源码)。保留新工程自动选中的启动确认和控制台文件，避免重复登记或覆盖原有签名密钥。
- **裸机时基**　板卡依赖 `support/cortex-m-timebase` 时，同步 `board/timebase.cmake`、`board/time.c` 和 `board/include/board/time.h`。移除 `app/configure.cmake` 中的 `fly_add_board_timebase(...)` 调用。普通裸机可在 `board_init()` 后调用 `board_time_init()`，用 `board_time_now_us()` 读时。裸机 NanoSig 继续用 `ns_baremetal_set_now_us(board_time_now_us)` 注册时间源。
- **FRDM 分区配置**　用新版模板重新生成工程，将旧 CMake 中的 BOOT 和槽容量写入应用根目录的 [`partitions.json`](application-workflow.md#配置应用存储分区)。旧工程将 `"storage": {"params": "64K"}` 改为 `"storage": [{"name": "params", "size": "64K"}]`，空对象改为 `[]`。按原分配顺序填写，执行 `./build.sh partitions` 核对地址。普通 APP 默认可用全部 2 MiB，双槽默认各 960 KiB。若要维持原有 704 KiB 槽，显式设置 `"slot": "704K"`。重新分配前备份并迁出原有数据。
- **编译参数**　同步根 `CMakeLists.txt` 和应用源码清单。移除 `fly_add_package_compile_options()` 及 `FLY_EXCLUDED_PACKAGE_COMPILE_OPTIONS`。将原有的自定义选项迁入[工程编译参数](application-workflow.md#直接运行-cmake)，首次迁移时重新创建构建目录，避免旧缓存覆盖模板默认值。BOOT 与 Flash 驱动也遵循所选优化等级，升级后核对 BOOT 大小和摘要。若板上 BOOT 与新 APP 单包要求不符，使用匹配的完整包。
- **工具选包**　新版选包规则已移除 `compatibility.tools`。升级 SDK 时，请从新生成的工程同步 `tools/packs/support/mcuboot/pack.json`，自定义包也需移除该字段。仅更新工具选择无需重刷 BOOT。
- **已有 MCUboot 工程**　先备份原私钥和板上数据。用原私钥按[迁移步骤](#迁移到-mcuboot-工程)生成新工程。先按[分区说明](mcuboot-workflow.md#配置分区大小)迁出扩容区域的数据。默认使用 `fly:frdm-mcxn947-core0:offset`，版本号仅标识签名布局描述格式。首次迁移必须重写完整 BOOT 和 APP，旧 BOOT 无法接受新格式的单独 APP。接收器开关改用 `CONFIG_BOARD_UPDATE`。按[新版接口](../reference/template-api.md#mcuboot-启动与固件接收)分别查询启动状态和接收进度，将自检钩子迁至 `board_boot_self_test()`。

合并后更新 `fly.lock`，安装或切换到锁定的 SDK，然后在应用根目录清理旧构建并重新加载配置。需要发布固件时，再运行 `./build.sh make-img`。

```sh
./build.sh distclean
./build.sh loadconfig defconfig
./build.sh build
```

### 迁移到 MCUboot 工程

现有普通工程切换到 MCUboot 时，从新版 SDK 在独立目录创建同板卡、同模板的 MCUboot 工程。支持 FRDM-MCXN947 Core 0 的 `baremetal`、`baremetal-nanosig` 和 `freertos-nanosig`。移入业务源码、组件配置和确有必要的板级改动，保留新工程的 BOOT/APP 目标、链接地址和签名配置。打开旧工程的 `menuconfig` 或仅更新 `fly.lock` 不会添加 MCUboot 的布局和启动代码。

旧 APP 原先从自己的启动地址运行。迁移后 APP 按主槽的地址链接和签名，预留次槽及交换状态区。核对持久化数据、旧配置或分区是否和这些区域重叠，并在首次用 `default` 包写入 BOOT + APP 前备份需要保留的数据。只有目标板已运行匹配 BOOT、APP 已确认且无更新事务时，才使用 `app-only` 直写 APP。

若板上已有 MCUboot，先确认其信任公钥、链接地址和槽布局。已有可用私钥时，生成新工程前通过 `FLY_MCUBOOT_SIGNING_KEY` 选用原私钥。信任关系或布局发生变化时，先按产品的迁移方案处理设备和数据，再使用包含 BOOT 的完整发布包。继续维护自有 Bootloader 的工程可保留原有布局并[接入显式签名目标](../../packages/mcuboot/README.md)。 [首次安装与升级验证](mcuboot-workflow.md)

## 分享应用

把 `fly.lock` 随应用一起提交，并确保锁定的 SDK 提交可以从锁文件中的 Git 地址获取。加入了自定义 SDK 组件的应用应锁定包含该组件的提交。分享前，从干净的应用克隆中清除本地 SDK 覆盖，再验证 `setup`、构建和适用的打包目标。 [添加 SDK 组件](../contributing/add-sdk-package.md)
