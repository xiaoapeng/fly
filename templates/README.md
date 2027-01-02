# 独立工程模板

从 SDK 根目录运行 `./fly.sh new`（Windows 用 `fly.bat new`）打开菜单。**Project path** 的最后一级目录名用于生成工程名和固件名。命令行可用 `--output` 单独指定目录。[创建工程](../docs/guides/application-workflow.md#从模板创建工程) · [板卡与宿主平台](#板卡与宿主平台) · [新增板卡或模板](#新增板卡或模板)

## 包清单与生成结果

| 目录 | 内容 |
| --- | --- |
| `scaffold/` | 共用构建脚本、CMake、Kconfig 和应用骨架 |
| `boards/<板卡>/` | 芯片、CPU 核、内存范围、板级初始化和链接布局 |
| `apps/<模板>/` | 应用入口、组件配置及可用的板卡能力要求 |
| `boards/shared/<包>/` | 多块板卡共用的板级源码和链接脚本 |
| `apps/shared/<包>/` | 多个 APP 模板共享的实现 |
| `tools/<工具>/` | 工具声明的动作、依赖探测、运行脚本、模型和 VS Code 片段 |
| `logging/<实现>/` | 工具包按需引入的固件侧日志实现 |
| `features/mcuboot/` | 可选的 BOOT、签名 APP 和试启动确认 |
| `features/mcuboot-shell/` | 可选的 nsshell 固件下发示例 |

生成器递归查找 `pack.json`。每个包声明唯一的 `id`、对应的 `kind`、`schema_version`、`label` 和 `files`。`files` 的目标路径相对于应用根目录，一个路径只能由骨架或一个包写入。

| 要表达的约束 | 清单字段 |
| --- | --- |
| 板卡或 APP 提供什么，使用方需要什么 | `provides` 和 `requires` 按能力匹配。用 `compatibility.boards` 和 `compatibility.apps` 限定板卡和 APP。组合包用 `dependencies` 引入必需的工具。已知的包冲突用 `conflicts` 声明。 |
| 按平台和能力选文件 | `files[].if_target_kind` 匹配板卡的 `mcu` 或 `host`。`if_provided` 要求具备指定能力，`unless_provided` 要求未提供该能力。所列条件须同时满足。生成、README 和再次加载工程使用同一筛选结果。见[裸机入口](apps/baremetal/pack.json)，筛选后每个目标路径只能有一个来源。 |
| 登记应用源码 | 在 `files[]` 上用 `app_source` 标记 `app/` 下的附加源码。`required` 表示包功能所需的实现，`example` 表示用户可删除的示例。生成时按选中顺序写进 `app/CMakeLists.txt`。`main.c` 已由骨架登记。见 [NanoSig 应用清单](apps/shared/nanosig/pack.json)。 |
| 一起引入或互斥的包 | `dependencies` 和 `conflicts` 引用包 ID。共享实现通常作为 `support` 依赖引入。 |
| 源码必需的 Kconfig 项 | 在使用方的顶层 `config_requires` 列出必须为 `y` 的符号。APP 指定调度器，[共享运行时](apps/shared/nanosig/pack.json)要求 nanosig。 |
| 用户可调整的初值 | APP 用 `app.config_defaults`，`support` 包用顶层 `config_defaults`。`support` 包用 `config_default_overrides` 覆盖板卡、支持包或 APP 已设置的初值，未设置的符号会跳过。APP 通过 `app.board_bindings` 声明 `@TOKEN@` 对应的板卡字段和类型。 |

生成后，`fly.project.json` 记录显式选包和动作默认值，`tools/packs/<包 ID>/pack.json` 保存清单。生成器把必需项合入 `defconfig`，配置时再校验所选包及其依赖的要求。升级已有应用时，同步受影响的清单和源码，再核对 `defconfig`。切换调度器前先检查[模板约束](../docs/reference/rtos-choice.md)。

在 `support` 包中声明 `selectable: true`，用户即可在创建菜单中勾选，或用 `--pack support/<名称>` 选入。其他支持包只能通过依赖引入。

要定制 MCU 工程的发布方式，在支持包中声明 [`firmware` 字段](../docs/reference/template-api.md#包的选择与配置)。[MCUboot 发布片段](features/mcuboot/release.cmake)同时负责加入 BOOT 子目录和声明两个发布包。

例如，选入 [MCUboot 功能包](features/mcuboot/pack.json) 时，`--pack support/mcuboot` 只启用功能，工具可独立选择。`--mcuboot` 的默认工具由[命令行](../docs/reference/cli.md)决定。Shell 示例 `support/mcuboot-shell` 直接依赖 MCUboot 和 J-Link。板卡通过 `board/mcuboot` 声明支持该示例，并在 `fly_board` 接口目标上用 `FLY_BOARD_MCUBOOT_PORT` 指定适配入口。签名工具的自动安装与密钥选择见[创建工程并准备开发密钥](../docs/guides/mcuboot-workflow.md#创建工程并准备开发密钥)。

### 生成应用 README

[生成器](../tools/python/project_readme.py)只在创建时写入应用的中文 `README.md`。首次构建命令旁给出可观察的结果，随后列出常用修改入口、查询命令、固件交付与 SDK 恢复步骤。宿主工程省略固件内容。仅当工程注册了工具动作时，生成器才写入 `docs/tools.md`，集中说明默认工具、运行条件、命令示例和模型限制。两个文件中的命令都在应用根目录执行。

[工程协作入口](scaffold/AGENTS.md)按任务指向[通用 C 规范](scaffold/docs/c-style.md)和已安装的专题文档。包通过 `files[].readme` 说明何时查阅对应的 Markdown，生成器复用这段说明。例如[共享 NanoSig 支持包](apps/shared/nanosig/pack.json)为两个调度模型提供[应用开发规范](apps/shared/nanosig/nanosig.md)。已有工程升级 SDK 时保留本地文档，需更新指引时与同组合的新工程比对。

改章节顺序看[骨架](scaffold/README.md)。改某种组合的说明，编辑所属包的 `pack.json`。

- **文件导航**　在 `files[]` 的文件项用 `readme` 写一句用途，生成器按 `destination` 链接实际安装的文件。可选接口标明启用条件。见[板级头文件](boards/shared/board-api/pack.json)和 [Shell 教程](features/mcuboot-shell/pack.json)。
- **操作前提**　若首次构建或烧写前必须完成准备，在指南文件项用 `before_build` 写一句提醒。提醒和指南链接出现在首条命令前。两个文件字段都可省略，填写时使用非空单行文字。见 [MCUboot 密钥和分区提醒](features/mcuboot/pack.json)。
- **入口和运行结果**　APP 在顶层 `readme` 用 `entry` 和 `description` 说明入口。宿主板卡仅用 `description` 说明本机运行行为。[共享包](apps/shared/nanosig/pack.json)的 `readme` 用 `example_source`、`example_log` 和 `example_description` 声明练习。生成时把说明中的 `{source}` 替换为工程内源码链接。仅当 APP 声明对应日志且工程同时提供日志传输和读取动作时才展示练习。
- **工具操作**　工具包的 `readme` 用 `name`、`prerequisites` 和 `examples` 说明工具和用法。每条示例填写本包已注册的 `action`、`provider` 和说明 `description`，参数 `args` 可选。缺少示例时可从动作帮助查看用法。

在 SDK 根目录运行 `python3 -m unittest discover -s tools/tests -p 'test_project_readme.py'`。确认链接和锚点可达，宿主工程链接到 `app/main.c`，裸机和 FreeRTOS 各自只介绍所用的时基。改 MCUboot 时加跑 [MCUboot 生成测试](../tools/tests/test_mcuboot_project.py)，核对首次操作前的提醒和 Shell 教程的选包条件。

## 架构与板卡

板卡的 `board.arch` 引用 SDK 中的 `arch.json` ID。架构清单声明 ISA、工具链和 CPU 构建配置。单配置在清单顶层填写 `cpu` 及适用的 `fpu`、`float_abi`、`march`、`abi`。例如 STM32H7 用 `profiles` 分开声明 `cm7` 和 `cm4`，板卡再用 `board.arch_profile` 选择其中一项。Kconfig 和 CMake 共用这个选择，`.config` 保存架构 ID 和配置名，CMake 使用注册表解析出的目录。

各架构的 `gcc-config.cmake` 保留系列专用的额外选项。芯片目标在自身 `CMakeLists.txt` 中绑定设备宏、启动文件、芯片级默认 `SystemInit` 和驱动。板卡选择芯片目标，并提供自己的时钟配置、引脚初始化、HAL 配置和链接布局。可选的架构 `Kconfig` 补充 NVIC 等系列能力，组件包根据架构能力选择自身的实现。

每个板卡包绑定实际焊装的芯片型号和对应的构建目标。运行 `fly.sh new` 时，用户选择板卡，生成的工程沿用该绑定。GD32F10x 系列提供 `arch-gd32f10x-md`、`arch-gd32f10x-hd`、`arch-gd32f10x-xd` 和 `arch-gd32f10x-cl`。例如 GD32F103RC 板卡包绑定 `GD32F103RCT6` 和 `arch-gd32f10x-hd`，该目标同时提供 `GD32F10X_HD` 和对应启动文件。定义自有 CL 板卡包时，可在对应目标上用 `HXTAL_VALUE` 声明板载晶振，厂商默认的 108 MHz 初始化支持 8 MHz 和 25 MHz 晶振。

## 工程装配

按[骨架 CMake 入口](scaffold/CMakeLists.txt)排查配置、链接或打包问题。

1. **定位与配置**　应用的 `tools/cmake/app-sdk.cmake` 解析锁定的 SDK。根目录声明编译参数、LTO 和自研源码警告。[fly-configure.cmake](../cmake/fly-configure.cmake) 在 `project()` 前准备工具链和 Kconfig。检查应用 `build/config/` 下的 `.config`、`.config.cmake` 和 `autoconf.h`。
2. **加载 SDK**　`project()` 之后加载 [fly-sdk.cmake](../cmake/fly-sdk.cmake)。SDK 读取清单，加载板卡、组件和支持包，检查日志后端并提供 `fly::board` 和 `fly::packages`。
3. **创建 APP**　根目录用 `add_subdirectory(app .app)` 引入 [应用目标](scaffold/app/CMakeLists.txt)。MCU 工程用 `fly_target_partition()` 在此绑定分区和版本。链接板卡和[所需组件](../docs/contributing/add-sdk-package.md)后调用 `fly_configure_application(fly_app)` 配置产物和工具动作。宿主工程到此结束。
4. **创建 BOOT**　仅 MCUboot 工程调用 `add_subdirectory(boot)`。在 [启动目录](features/mcuboot/CMakeLists.txt)定义独立目标、版本和分区，配置公钥和共享引擎。APP 通过 `fly::mcuboot-app` 链接运行支持。参见[模板接口](../docs/reference/template-api.md#cmake-扩展点)。
5. **声明发布包**　普通 MCU 在根目录用 `fly_add_firmware_image(default TARGETS fly_app)` 声明 APP 包。MCUboot 工程先声明签名目标，再组合[工厂包与 app-only 包](../docs/guides/mcuboot-workflow.md#查看启动与发布目标)。外部 BIN 和显式地址见[配置固件分区](../docs/guides/application-workflow.md#配置固件分区)。

## 工具与动作

用 `--pack tool/jlink` 或 `--pack tool/renode` 选工具。新增探针或仿真器时，把工具探测、器件映射、启动命令和模型放进自己的工具包，按需声明 `flash-run`、`log`、`debug` 或 `export`。多个工具提供同一动作时，生成菜单才显示该动作的 **Default providers by action** 选项，初始值为 **Automatic**。

在生成的应用中用 `./build.sh capabilities` 核对动作、提供者和本机工具状态。烧写与仿真共用 `flash-run`，可用 `--artifact` 指向同一归档。导出工具复用清单中的 BIN 和符号。配置 VS Code 时，`./build.sh vscode --artifact /path/to/manifest.json` 可绑定指定归档。[固件动作参数](../docs/reference/cli.md#固件动作参数)

固件通过 `<board/log.h>` 的 `board_log_write()` 输出字节，或用 `board_log_write_str()` 写入字符串。工具依赖的 [RTT 日志包](logging/rtt/pack.json)默认启用 `CONFIG_PACKAGE_SEGGER_RTT`。普通工程和 MCUboot 工程均可关闭 RTT。选择 RTT Shell 示例后，关闭 RTT 会在配置阶段报错。

J-Link 工具包的 `assets/` 存放 SDK 随附的 Git LFS 二进制。生成应用时只复制清单 `files` 中列出的文件，J-Link 在运行和按需导出离线 ZIP 时从 SDK 读取这些资源。

### 离线诊断与运行提示

工具包可用 `discovery.label` 和有序的 `discovery.candidates` 声明 SDK 的离线工具发现。候选项的 `root` 为 `path`、`home`、`system` 或 `pack`，分别对应 PATH、用户目录、系统根目录和 SDK 工具包目录。填写文件 `path`，可用 `system` 或 `machines` 限定平台。诊断只检查本地文件与执行权限，包内的 Git LFS 指针不算已安装的程序。

动作可声明 `offline_check`。只有经过审定并登记在 SDK `tools/python/doctor-audited-packs.json` 的工具包才会执行限时的本机检查。其他扩展仍可声明用于 SDK 总览的文件候选项。运行提示来自 `flash-run` 动作的 `run_hint`。打包后的 `check` 请求可携带与执行相同的 `artifact` 输入（清单路径和固件 ID）。工具应复用运行时的固件兼容性判断，不兼容时通过 `missing` 说明原因。独立环境检查仍使用 `none` 输入，无需先打包。日志包可声明 `log_sink.symbol`，供烧写后检查相应归档是否包含日志实现。

### Renode 验证

生成菜单按板卡和 APP 显示可用的 Renode 模型。每个模型声明验证范围及限制。[工具包模型清单](tools/renode/pack.json)记录已可选的组合，[板级平台接入清单](../docs/renode-board-inventory.md)记录上游 Renode 1.17.0 候选。

`startup-smoke` 覆盖 BIN 加载、固件启动和 RTT。两个 nanosig 模板还验证至少 3 次间隔约 1 秒的心跳。运行整个仿真回归可使用 `python3 tools/tests/check_standalone_projects.py --matrix renode --build-type Release`。

Renode 默认持续运行并实时输出 RTT，按 `Ctrl+C` 停止。`--duration-ms` 可指定结束时的虚拟时间。运行中的 `./build.sh log --via renode` 会跟随同一份 RTT，结束后可用同一命令回看 `image/logs/renode/` 中的记录。

## 板卡与宿主平台

以下 ARM 板卡均提供 `baremetal`、`baremetal-nanosig` 和 `freertos-nanosig`。宿主平台提供 `baremetal`。

| 目标 | `--board` |
| --- | --- |
| FRDM-MCXN947 Core 0 | `frdm-mcxn947-core0` |
| STM32 初始目标 | `stm32f030x8`、`stm32f103x6`、`stm32f401cb`、`stm32h750vb` |
| STM32 开发板 | `stm32f072b-disco`、`stm32f407g-disc1`、`stm32f746g-disco`、`nucleo-f767zi`、`nucleo-h753zi`、`stm32h747i-disco-cm7` |
| GD32 Cortex-M | `gd32f103rc`、`gd32e230c8`、`gd32e535vet6` |
| 小华 EV-HC32F460 LQFP100 | `hc32f460petb` |
| Nordic nRF52840 | `nrf52840dk`、`arduino-nano-33-ble` |
| TI CC2538 | [`zolertia-firefly`](boards/zolertia-firefly/README.md) |
| ADI MAX32652 | `max32652-evkit` |
| QuickLogic EOS S3 | `qomu`、`quickfeather` |
| Renesas RA | `renesas-ek-ra2e1`、[`arduino-uno-r4-minima`](boards/arduino-uno-r4-minima/README.md) |
| Silicon Labs EFR32MG26 | `silabs-brd4116a`、`silabs-brd4117a`、`silabs-brd4118a`、`silabs-brd4120a`、`silabs-brd4121a` |
| Nuvoton NPCX9 | `npcx9m6fb-evb` |
| 宿主平台 | `host-linux-x64`、`host-macos-arm64`、`host-windows-x64` |

宿主配置使用原生工具链构建最小程序。CI 的覆盖范围和本地执行方法见 [CI 流程](../docs/CI.md)。

嵌入式模板用板卡提供的 `FLY_FLASH_ADDRESS` 和 `FLY_FLASH_SIZE` 声明 APP 分区。这两个值应与链接脚本中的 APP 区域一致。如果板卡需要从 SRAM 直接加载 APP，将对应的 RAM 区域声明为 `loadable: true`。J-Link 烧录和导出要求目标分区位于 Flash。

## 新增板卡或模板

先按[模板接口参考](../docs/reference/template-api.md)核对调用方需要的 C 接口、CMake 扩展点和可选能力，再选包并验证生成结果。

- **板卡**　参考 [FRDM-MCXN947 清单](boards/frdm-mcxn947-core0/pack.json)和[板级 CMake](boards/frdm-mcxn947-core0/board.cmake)，在 `boards/<板卡>/` 登记清单、板级初始化、专用头文件和链接脚本。内置 MCU 板卡通过 [`support/board-api`](boards/shared/board-api/pack.json) 共用 `<board/board.h>` 和 `<board/log.h>`。板卡实现 `board_init()` 和 `board_idle()`，板级 CMake 通过 `fly::board` 向应用提供 `board/log.c` 和 `board/reset.c`。按[架构与板卡](#架构与板卡)选择芯片和 CPU 配置，核对时钟、内存范围和 APP 分区边界。用 `provides` 声明已实现的能力。
- **APP 模板**　参考[裸机清单](apps/baremetal/pack.json)和 [FreeRTOS + nanosig 清单](apps/freertos-nanosig/pack.json)，在 `apps/<模板>/` 登记入口源码，填写 `app.config_defaults` 和 `app.expected_log`。按[包清单](#包清单与生成结果)声明板卡能力要求、共享依赖和必需配置。
- **工具支持**　在 [J-Link 清单](tools/jlink/pack.json)或 [Renode 清单](tools/renode/pack.json)登记适用的器件或模型。新增工具见[工具与动作](#工具与动作)。

1. 在 SDK 根目录用 `./fly.sh packs --board <板卡ID> --template <模板ID>` 检查板卡、APP 和可选工具。
2. 用 `./fly.sh new` 在 SDK 目录外生成应用，核对 `fly.project.json` 的选包、`defconfig` 的配置和生成的文件。进入应用运行 `./build.sh capabilities`，确认列出的动作与选包一致。
3. 返回 SDK 根目录跑[配置和构建矩阵](../tools/tests/README.md#选择检查)。确认新增组合被实际检查，跳过原因与能力声明一致。涉及打包或运行时，继续核对分区字节和启动日志。

## Git 源码与补丁

架构和组件通过 `fly_fetch_git_project()` 声明 Git 仓库及版本。`SOURCE_DIR_VAR` 收到实际的 SDK 缓存目录，`SPARSE_PATHS` 可限定要检出的目录。编译和生成文件仍写到各应用自己的构建目录。固定提交的缓存命中可离线构建。

`arch/` 保留 FLY 的构建配置和启动适配。GD32F10x、GD32E23x、GD32VF103 的固件库及 CH58x 的驱动、启动代码与 ISP 库均从厂商 Git 仓库按固定提交获取。MCXN947 使用 MCUXpresso SDK 25.06.00 清单对应的器件、核心驱动、CMSIS 和 FreeRTOS 驱动适配提交。FLY 对厂商源码的定制通过对应提交的补丁应用。 [GD32F10x](https://github.com/GigaDevice-GD32-MCU/GD32F10x_Firmware_Library) · [GD32E23x](https://github.com/GigaDevice-GD32-MCU/GD32E23x_Firmware_Library) · [GD32VF103](https://github.com/GigaDevice-Semiconductor/GD32VF103_Firmware_Library) · [WCH CH583](https://github.com/openwch/ch583) · [NXP SDK 25.06.00](https://github.com/nxp-mcuxpresso/mcuxsdk-manifests/tree/v25.06.00)

GD32E535VET6 使用 8 MHz IRC8M 复位时钟、从 `0x08000000` 开始的 512 KiB Flash，以及 192 KiB 主 SRAM。芯片启动和中断向量由 FLY 根据公开手册实现，CMSIS Core 使用兆易创新固件库自带的头文件。启动代码使用 32 位写入初始化 SRAM0 前 64 KiB 的 ECC。Renode 工具包支持启动、RTT 和心跳验证。J-Link 烧录尚未接入。 [GD32E53x 用户手册](https://www.gd32mcu.com/data/documents/userManual/GD32E53x_User_Manual_Rev1.0.pdf)

MCXN947 应用直接引用 CMSIS Armv8-M MPU 头文件时，使用 `m-profile/armv8m_mpu.h`。

SDK 的 `PATCH_DIR` 和应用的 `patches/<依赖名>/` 各自先按文件名应用根目录的补丁，再应用 `<完整提交>/` 下的补丁。SDK 补丁先于应用补丁。缓存目录以依赖名、提交和补丁内容区分，修改文件会选中新的目录。应用只需通过各组件现有的版本设置选择 commit。

`dl/` 中的源码供多个构建复用。需要定制时把差异维护为补丁，避免其他应用同时读到手工更改。可用 `package_update -l` 核对实际使用的提交、补丁标识和路径。

### GD32E53x 外设固件库

生成的 GD32E535 工程随 FLY SDK 固定使用官方 **GD32E53x Firmware Library 1.0.0**。直接运行 `./build.sh build` 即可。第一次缺少缓存时，脚本在 CMake 配置前给出许可链接，用户确认后下载官网原包并校验 SHA-256。CMake 配置阶段再校验并解压内层 7z。两层归档按 SHA-256 缓存在 SDK 的 `dl/archives/`，多个工程可以离线复用。 [兆易创新官方下载](https://www.gd32mcu.com/cn/download?kw=GD32E53x)

芯片目标提供 `GD32E53X`、官方器件头、外设头和默认的 `gd32e53x_libopt.h`。GD32E535VET6 板卡向固件目标提供 `GD32E535`。应用在 `app/CMakeLists.txt` 登记实际用到的驱动源码。下面以 GPIO 和它所需的 RCU 驱动为例。

```cmake
get_property(firmware TARGET arch-gd32e53x PROPERTY FLY_VENDOR_SOURCE_DIR)
set(drivers "${firmware}/Firmware/GD32E53x_standard_peripheral")
target_sources(fly_app PRIVATE
    "${drivers}/Source/gd32e53x_gpio.c"
    "${drivers}/Source/gd32e53x_rcu.c"
)
```

在调用驱动的源文件中包含 `<gd32e53x_gpio.h>` 和 `<gd32e53x_rcu.h>`。这两个头文件可和 `board/board.c` 中的 `gd32e53x_device.h` 一起使用。应用需要自定义库配置时，可在 `app/include/` 放置自己的 `gd32e53x_libopt.h`。

### HC32F460 官方驱动库

`hc32f460petb` 对应小华的 LQFP100 评估板。CMake 首次配置时下载固定版本的 **HC32F460 DDL 3.3.0**，校验 SHA-256，解压到 SDK 的 `dl/archives/`。三个 APP 模板共用缓存和官方器件头。构建在启动文件的本地副本中将 `SystemInit` 提前到 C++ 构造函数之前，以便先启用 FPU。C 库的堆扩展受链接脚本的堆边界约束。对外分发固件时，随附驱动库归档中的 BSD 3-Clause `LICENSE`。 [小华官方资料](https://www.xhsc.com.cn/product/1246.html)

板卡使用 16 MHz HRC，链接时将 ICG 放在 `0x400`，APP Flash 从 `0x00000000` 开始并保留末尾 32 字节。主 SRAM 与保留 SRAM 各自定义区域。默认启用 ICG、GPIO 和 Utility。可在 `board/include/hc32f4xx_conf.h` 启用其他驱动，并在源码里包含 `<hc32_ll.h>`。USB 还需在应用里接入厂商 USB 中间件和项目配置。 [SEGGER 的 Flash 布局](https://kb.segger.com/XHSC_HC32F460)

```sh
./fly.sh new f460-demo --board hc32f460petb --template freertos-nanosig --pack tool/jlink --pack tool/renode
cd ../fly-project/f460-demo
./build.sh make-img
./build.sh flash-run --via renode --duration-ms 4200
```

J-Link 使用 `HC32F460xE` 和 SWD。Renode 的 `startup-smoke` 验证启动、RTT 和心跳。外设、时钟切换和 Flash 擦写由实板验证。 [SEGGER 评估板说明](https://kb.segger.com/XHSC_EV-HC32F460)

## 应用目录

| 源文件 | 公开头文件 | 职责 |
| --- | --- | --- |
| `app/main.c` | | 嵌入式应用入口，管理事件循环和模块生命周期 |
| `app/biz/heartbeat.c` | | nanosig 心跳业务，通过导出宏注册 |
| `app/mid/nanosig_log.c` | | 将 nanosig 原生日志转发给 `board_log_write()` |
| `board/board.c`、`board/reset.c` | `<board/board.h>` | 板级初始化、空闲等待和系统复位 |
| `board/log.c` | `<board/log.h>` | 字符串适配和未启用后端时的空实现。启用 RTT 后由 [`sink.c`](logging/rtt/sink.c) 写入字节 |
| `board/time.c` | `<board/time.h>` | 普通裸机和裸机 NanoSig 共用的 SysTick 时基 |

单文件业务和中间件直接放到 `app/biz/` 或 `app/mid/`。模块需要多个源文件时，再建模块子目录，私有头文件跟实现放在一起。应用的公开头文件从 `app/include/` 搜索，[板级接口](../docs/reference/template-api.md#应用可调用的接口)从 `board/include/` 搜索。选择 MCUboot 时，功能包在 `board/include/board/` 增加 [`boot.h`、`update.h` 和 `fw_types.h`](../docs/reference/template-api.md#mcuboot-启动与固件接收)。

## nanosig 模块生命周期

`app/main.c` 中的裸机入口或 FreeRTOS 应用任务调用 `ns_init()`、`ns_loop_create()` 和 `ns_loop_set_default()`，再用 `ns_module_init()` 启动注册的模块。裸机调用 `ns_loop_poll()` 派发事件，FreeRTOS 应用任务用 `ns_loop_run()` 运行阻塞循环。

提供 `board/timebase` 的板卡在引入 `board/timebase.cmake` 时为裸机目标装配时基库。应用包含 `<board/time.h>`，在 `board_init()` 后自行调用 `board_time_init()`，再用 `board_time_now_us()` 读时。未使用时间接口的裸机工程可以自行实现 SysTick 中断。当前 ARM 板卡复用同一份 SysTick 实现，根据清单中的 `clock_hz` 提供 1 ms 时基。FreeRTOS 模板由内核接管 SysTick。

普通 FreeRTOS 示例默认使用 4352 字节堆、256 字的应用任务栈、1024 字节的 nanosig broker 栈和 256 字节的事件环。启用 MCUboot 时，[功能包清单](features/mcuboot/pack.json)将堆初值设为 16384 字节，[FreeRTOS 应用](apps/freertos-nanosig/app/main.c)将应用任务栈设为 2048 字。新增业务时，可以在 `menuconfig` 调整堆与 broker 栈，在应用中调整任务栈和事件环。[优化等级](../docs/guides/application-workflow.md#直接运行-cmake)由用户选择，Flash 容量只约束链接结果。

事件循环运行期间，`app/biz/heartbeat.c` 用 nanosig 周期定时器每秒调用一次 `ns_sysln("heartbeat")`。模板通过 `app/mid/nanosig_log.c` 将 nanosig 的原生日志接到所选日志实现，默认日志等级为 System，可在 `menuconfig` 的 nanosig 菜单调整。

心跳用 `ns_biz_module_export(heartbeat_init, heartbeat_deinit)` 注册，在初始化时通过 `ns_loop_get_default()` 获取 loop。新增模块时，由各模块管理自己的定时器、信号连接等资源。模块初始化失败时自行释放已取得的资源，`ns_module_init()` 逆序回滚已启动的模块并返回原始错误，入口跳过 `ns_module_deinit()`。

循环退出时，入口调用 `ns_module_deinit()` 逆序清理模块，再撤销默认 loop 登记。`ns_loop_destroy()` 成功后才调用 `ns_shutdown()`。应用要主动退出时，裸机由入口停止轮询，FreeRTOS 可以调用 `ns_loop_quit()`。[各阶段的失败处理](../docs/contributing/coding-style.md#多阶段资源清理)
