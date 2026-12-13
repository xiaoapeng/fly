# 独立工程模板

运行 `./fly.sh new` 打开生成菜单。Windows 使用 `fly.bat new`。在 **Project path** 填写新工程目录，最后一级目录名用于生成工程名和固件名。命令行传入工程名、`--board` 和 `--template` 生成基础工程，再用一个或多个 `--pack` 选工具包。运行 `./fly.sh packs` 查看清单，可用 `--board` 和 `--template` 筛选。

嵌入式工程名用于固件名字段，上限为 32 字节。命令行可用 `--output` 单独指定目录。生成菜单将路径的最后一级转换为合法工程名，嵌入式工程名超过上限时截取到 32 字节。宿主工程沿用完整的合法名称。

| 目录 | 内容 |
| --- | --- |
| `scaffold/` | 共用构建脚本、CMake、Kconfig 和应用骨架 |
| `boards/<板卡>/` | 芯片、CPU 核、内存范围、板级初始化和链接布局 |
| `apps/<模板>/` | 应用入口、组件配置及可用的板卡能力要求 |
| `boards/shared/<包>/` | 多块板卡共用的板级源码和链接脚本 |
| `apps/shared/<包>/` | 多个 APP 模板共享的实现 |
| `tools/<工具>/` | 工具声明的动作、依赖探测、运行脚本、模型和 VS Code 片段 |
| `logging/<实现>/` | 工具包按需引入的固件侧日志实现 |

生成器递归查找 `pack.json`，由清单中的 `id` 和 `kind` 确定包的身份和类别，同一个 ID 只能声明一次。每个清单还需登记 `schema_version`、`label` 和 `files`，并按需声明能力、依赖、兼容组合和动作。`support` 类别的包由依赖引入，目录按职责组织。文件写入应用前校验路径及所有权，同一目标路径只能由一个包提供。

应用仓的 `fly.project.json` 记录选包及动作默认值，包清单按 ID 安装到 `tool/packs/`。J-Link 和 Renode 的包 ID 分别是 `tool/jlink` 和 `tool/renode`，在生成菜单 **Tools** 各选一次。新增探针或仿真器时，把工具探测、器件映射、启动命令和模型放进它自己的工具包，按需声明 `flash-run`、`log`、`debug` 或 `export`。公共脚本按 `(action, provider)` 分派并逐项检查本机的工具状态，应用中用 `./build.sh capabilities` 查看结果。

J-Link 工具包的 `assets/` 存放 SDK 随附的 Git LFS 二进制。生成应用时只复制清单 `files` 中列出的文件，J-Link 在运行和按需导出离线 ZIP 时从 SDK 读取这些资源。

生成的 `README.md` 根据编排后的清单、默认提供者以及 SDK 锁定信息写入一次。APP 和宿主板卡可用 `readme.entry` 与 `readme.description` 说明入口文件和工作方式。共享包可用 `readme.example_source`、`readme.example_log` 与 `readme.example_description` 声明日志练习。描述中的 `{source}` 会替换为工程内源码链接，只有所选 APP 声明对应日志、工程同时提供日志传输与读取动作时才展示练习。工具包可用 `readme.name`、`readme.prerequisites` 和 `readme.examples` 提供名称、前置条件与命令示例。每条示例填写已注册的 `action`、`provider`、简短的 `description` 和所需的 `args`。无需文档元数据也可添加工具，生成器会展示清单里注册的动作帮助。

工具包可用 `discovery.label` 和有序的 `discovery.candidates` 声明 SDK 的离线工具发现。候选项的 `root` 为 `path`、`home`、`system` 或 `pack`，分别对应 PATH、用户目录、系统根目录和 SDK 工具包目录。填写文件 `path`，可用 `system` 或 `machines` 限定平台。诊断只检查本地文件与执行权限，包内的 Git LFS 指针不算已安装的程序。

动作可声明 `offline_check`。只有经过审定并登记在 SDK `tool/python/doctor-audited-packs.json` 的工具包才会执行限时的本机检查。其他扩展仍可声明用于 SDK 总览的文件候选项。运行提示来自 `flash-run` 动作的 `run_hint`。日志包可声明 `log_sink.symbol`，供烧写后检查相应归档是否包含日志实现。

板卡与 APP 通过 `provides` 和 `requires` 声明能力，工具包可声明器件表和仿真模型的适用范围。多个工具提供同一动作时，**Default providers by action** 才为该动作显示默认项，初始保留 **Automatic**。

在使用组件的包清单顶层，用 `config_requires` 列出源码要求为 `y` 的 Kconfig 布尔符号或互斥选项。APP 包声明调度器要求，共享运行时包声明 nanosig 要求。生成器将要求合入 `defconfig`，配置入口汇总所有选中包及其依赖的要求，在构建前校验。用 `config_defaults` 设置可调整的初始值，例如堆大小和日志等级。组件的 Kconfig 可根据配置要求限制菜单选择，仍需检查平台依赖。 [共享运行时清单](apps/shared/nanosig/pack.json)

升级已有工程时，将变更过的配置要求同步到应用的 `tool/packs/<包 ID>/pack.json`，并核对应用的 `defconfig`。如果需要切换调度器或移除组件，先调整使用该组件的应用源码和对应清单，再保存配置。

板卡的 `board.arch` 引用 SDK 中的 `arch.json` ID。架构清单声明 ISA、工具链和 CPU 构建配置。单配置在清单顶层填写 `cpu` 及适用的 `fpu`、`float_abi`、`march`、`abi`。例如 STM32H7 用 `profiles` 分开声明 `cm7` 和 `cm4`，板卡再用 `board.arch_profile` 选择其中一项。Kconfig 和 CMake 共用这个选择，`.config` 保存架构 ID 和配置名，CMake 使用注册表解析出的目录。

各架构的 `gcc-config.cmake` 保留系列专用的额外选项。芯片目标在自身 `CMakeLists.txt` 中绑定设备宏、启动文件、芯片级默认 `SystemInit` 和驱动。板卡选择芯片目标，并提供自己的时钟配置、引脚初始化、HAL 配置和链接布局。可选的架构 `Kconfig` 补充 NVIC 等系列能力，组件包根据架构能力选择自身的实现。

每个板卡包绑定实际焊装的芯片型号和对应的构建目标。运行 `fly.sh new` 时，用户选择板卡，生成的工程沿用该绑定。GD32F10x 系列提供 `arch-gd32f10x-md`、`arch-gd32f10x-hd`、`arch-gd32f10x-xd` 和 `arch-gd32f10x-cl`。例如 GD32F103RC 板卡包绑定 `GD32F103RCT6` 和 `arch-gd32f10x-hd`，该目标同时提供 `GD32F10X_HD` 和对应启动文件。定义自有 CL 板卡包时，可在对应目标上用 `HXTAL_VALUE` 声明板载晶振，厂商默认的 108 MHz 初始化支持 8 MHz 和 25 MHz 晶振。

板级接口和头文件位于 `board/`、`board/include/`。根 CMake 创建固件目标，按板卡、依赖、APP 和工具包的顺序装配。APP 配置可用 `board_bindings` 将 `@TOKEN@` 绑定到板卡数据，请声明所需类型。日志通过 `fly_log_write` 输出。依赖 `support/rtt` 的工具包会启用 RTT 日志，用户可以在应用 Kconfig 中关掉日志实现。

`fly_add_firmware_image()` 是应用根 `CMakeLists.txt` 声明通用固件包的入口。本工程构建的分区使用 `FIRMWARE_TARGETS`，每项写为 `NAME:VERSION:ADDRESS:CAPACITY:CMAKE_TARGET`。在定义可执行目标的 CMake 目录调用 `fly_add_target_bin(<目标>)` 后，打包声明会自动建立构建依赖，收集对应的 BIN、ELF 和 `.debug`。外部 BIN 使用 `FIRMWARE_LIST`，每项写为 `NAME:VERSION:ADDRESS:CAPACITY:BIN`，可用 `EXTERNAL_SYMBOLS` 添加配套符号。已有 `SYMBOLS` 与 `DEPENDS` 写法仍可使用。 [Bootloader 分区示例](../docs/guides/application-workflow.md#配置固件分区)

公共包位于 `image/<target>/<build-type>/<artifact-id>/`，内含 CRC 尾部的最终 BIN 和 `manifest.json`。各工具包在自己的清单中声明 `export`，并复用其中的文件。

烧写与仿真共用 `flash-run` 动作。用 `./build.sh flash-run --list` 查看提供者，指定 `--via jlink` 或 `--via renode` 后加载并启动固件。两边都可传入同一 `--artifact`，按清单校验最终固件。

### Renode 验证

生成菜单按板卡和 APP 显示可用的 Renode 模型。每个模型声明验证范围及限制。[工具包模型清单](tools/renode/pack.json)记录已可选的组合，[板级平台接入清单](../docs/renode-board-inventory.md)记录上游 Renode 1.17.0 候选。

`startup-smoke` 覆盖最终 BIN 加载、固件启动、尾部 CRC 和 RTT。两个 nanosig 模板还验证至少 3 次间隔约 1 秒的心跳。运行整个仿真回归可使用 `python3 tool/test/check_standalone_projects.py --matrix renode --build-type Release`。

Renode 默认持续运行并实时输出 RTT，按 `Ctrl+C` 停止。`--duration-ms` 可指定结束时的虚拟时间。运行中的 `./build.sh log --via renode` 会跟随同一份 RTT，结束后可用同一命令回看 `image/logs/renode/` 中的记录。

配置应用时按已选工具包声明的调试配置生成 VS Code 配置。运行 `./build.sh vscode --artifact /path/to/manifest.json` 可绑定历史归档。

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

三个嵌入式模板默认启用 `CONFIG_FACTORY_DATA_SUPPORTED`。共用的 `app/mid/firmware_info.c` 按板卡提供的 `FLY_FLASH_ADDRESS` 和 `FLY_FLASH_SIZE` 查找打包时追加的尾部。这两个值对应链接脚本中用于存放 APP 镜像的区域。固件打包默认以板卡声明的 Flash 为边界。如果板卡需要从 SRAM 直接加载 APP，将对应的 RAM 区域声明为 `loadable: true`。J-Link 烧录和导出要求目标分区位于 Flash。宿主配置默认关闭尾部读取。

## 新增板卡或模板

1. **板卡。** 参考 [FRDM-MCXN947 清单](boards/frdm-mcxn947-core0/pack.json) 和 [板级 CMake](boards/frdm-mcxn947-core0/board.cmake)，在 `boards/<板卡>/` 登记 `pack.json`、板级初始化、头文件和链接脚本。`board.arch` 引用已有架构 ID，架构含多个配置时选定 `board.arch_profile`。核对芯片型号、时钟、内存区域、链接布局及 APP 分区边界，并在 `provides` 声明板级实现实际提供的能力。
2. **APP 模板。** 参考 [裸机清单](apps/baremetal/pack.json) 和 [FreeRTOS + nanosig 清单](apps/freertos-nanosig/pack.json)，在 `apps/<模板>/` 登记 `app/main.c`、`app.config_defaults` 和 `app.expected_log`。用 `config_requires` 声明源码依赖的配置，用 `requires` 声明所需的板卡能力，用 `dependencies` 引入共享实现，需要读取板卡数据时添加 `app.board_bindings`。`files` 中的目标路径相对于生成工程根目录。
3. **验证组合。** 在 SDK 根目录用 `./fly.sh packs --board <板卡ID> --template <模板ID>` 核对兼容组合和工具包，再用 `./fly.sh new` 在 SDK 目录之外生成应用，核对 `defconfig` 和 `fly.project.json`。运行 `python3 tool/test/check_standalone_projects.py --matrix config`，再做适用的构建、打包和运行验证。新增工具支持时，在 [J-Link 清单](tools/jlink/pack.json) 或 [Renode 清单](tools/renode/pack.json) 中登记适用的器件或模型。 [回归命令](../tool/test/README.md)

## Git 源码与补丁

架构和组件通过 `fly_fetch_git_project()` 声明 Git 仓库及版本。`SOURCE_DIR_VAR` 收到实际的 SDK 缓存目录，`SPARSE_PATHS` 可限定要检出的目录。编译和生成文件仍写到各应用自己的构建目录。固定提交的缓存命中可离线构建。

`arch/` 保留 FLY 的构建配置和启动适配。GD32F10x、GD32E23x、GD32VF103 的固件库及 CH58x 的驱动、启动代码与 ISP 库均从厂商 Git 仓库按固定提交获取。MCXN947 使用 MCUXpresso SDK 25.06.00 清单对应的器件、核心驱动、CMSIS 和 FreeRTOS 驱动适配提交。FLY 对厂商源码的定制通过对应提交的补丁应用。 [GD32F10x](https://github.com/GigaDevice-GD32-MCU/GD32F10x_Firmware_Library) · [GD32E23x](https://github.com/GigaDevice-GD32-MCU/GD32E23x_Firmware_Library) · [GD32VF103](https://github.com/GigaDevice-Semiconductor/GD32VF103_Firmware_Library) · [WCH CH583](https://github.com/openwch/ch583) · [NXP SDK 25.06.00](https://github.com/nxp-mcuxpresso/mcuxsdk-manifests/tree/v25.06.00)

GD32E535VET6 使用 8 MHz IRC8M 复位时钟、从 `0x08000000` 开始的 512 KiB Flash，以及 192 KiB 主 SRAM。芯片启动和中断向量由 FLY 根据公开手册实现，CMSIS Core 使用兆易创新固件库自带的头文件。启动代码使用 32 位写入初始化 SRAM0 前 64 KiB 的 ECC。Renode 工具包支持启动、CRC、RTT 和心跳验证。J-Link 烧录尚未接入。 [GD32E53x 用户手册](https://www.gd32mcu.com/data/documents/userManual/GD32E53x_User_Manual_Rev1.0.pdf)

MCXN947 应用直接引用 CMSIS Armv8-M MPU 头文件时，使用 `m-profile/armv8m_mpu.h`。

SDK 的 `PATCH_DIR` 和应用的 `patches/<依赖名>/` 各自先按文件名应用根目录的补丁，再应用 `<完整提交>/` 下的补丁。SDK 补丁先于应用补丁。缓存目录以依赖名、提交和补丁内容区分，修改文件会选中新的目录。应用只需通过各组件现有的版本设置选择 commit。

`dl/` 中的源码供多个构建复用。需要定制时把差异维护为补丁，避免其他应用同时读到手工更改。可用 `package_update -l` 核对实际使用的提交、补丁标识和路径。

### GD32E53x 外设固件库

生成的 GD32E535 工程随 FLY SDK 固定使用官方 **GD32E53x Firmware Library 1.0.0**。直接运行 `./build.sh build` 即可。第一次缺少缓存时，脚本在 CMake 配置前给出许可链接，用户确认后下载官网原包并校验 SHA-256。CMake 配置阶段再校验并解压内层 7z。两层归档按 SHA-256 缓存在 SDK 的 `dl/archives/`，多个工程可以离线复用。 [兆易创新官方下载](https://www.gd32mcu.com/cn/download?kw=GD32E53x)

芯片目标提供 `GD32E53X`、官方器件头、外设头和默认的 `gd32e53x_libopt.h`。GD32E535VET6 板卡向固件目标提供 `GD32E535`。应用在 `app/CMakeLists.txt` 登记实际用到的驱动源码。下面以 GPIO 和它所需的 RCU 驱动为例。

```cmake
get_property(firmware TARGET arch-gd32e53x PROPERTY FLY_VENDOR_SOURCE_DIR)
set(drivers "${firmware}/Firmware/GD32E53x_standard_peripheral")
target_sources("${FLY_PACK_TARGET}" PRIVATE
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
./build.sh make_img
./build.sh flash-run --via renode --duration-ms 4200
```

J-Link 使用 `HC32F460xE` 和 SWD。Renode 的 `startup-smoke` 验证启动、CRC、RTT 和心跳。外设、时钟切换和 Flash 擦写由实板验证。 [SEGGER 评估板说明](https://kb.segger.com/XHSC_EV-HC32F460)

## 应用目录

| 源文件 | 公开头文件 | 职责 |
| --- | --- | --- |
| `app/main.c` | | 嵌入式应用入口，管理事件循环和模块生命周期 |
| `app/biz/heartbeat.c` | | nanosig 心跳业务，通过导出宏注册 |
| `app/mid/nanosig_log.c` | | 将 nanosig 原生日志转发给工程选定的日志实现 |
| `app/mid/firmware_info.c` | `app/include/mid/firmware_info.h` | 读取并记录固件尾部信息，各模板共用 |

单文件业务和中间件直接放到 `app/biz/` 或 `app/mid/`。模块需要多个源文件时，再建模块子目录，私有头文件跟实现放在一起。应用的公开头文件统一从 `app/include/` 搜索，例如 `#include "mid/firmware_info.h"`。模板在业务目录或业务头文件目录为空时用 `.gitkeep` 保留目录，便于直接添加业务。

## nanosig 模块生命周期

`app/main.c` 中的裸机入口或 FreeRTOS 应用任务调用 `ns_init()`、`ns_loop_create()` 和 `ns_loop_set_default()`，再用 `ns_module_init()` 启动注册的模块。裸机调用 `ns_loop_poll()` 派发事件，FreeRTOS 应用任务用 `ns_loop_run()` 运行阻塞循环。

提供 `board/timebase` 的板卡实现 `fly_add_board_timebase(target)`，并通过 `board_time.h` 提供 `board_time_start()` 和 `board_time_us()`。当前 ARM 板卡复用同一份 SysTick 实现，根据清单中的 `clock_hz` 提供 1 ms 时基。FreeRTOS 模板由内核接管 SysTick。

FreeRTOS 示例默认使用 4352 字节堆、256 字的应用任务栈、1024 字节的 nanosig broker 栈和 256 字节的事件环，适合模板的心跳业务。新增业务时，可以在 `menuconfig` 调整堆与 broker 栈，在应用中调整任务栈和事件环。32 KiB 及以下的 APP 分区在 Debug 和 Release 均采用 `-Os`，为应用和固件尾部留出空间。

事件循环运行期间，`app/biz/heartbeat.c` 用 nanosig 周期定时器每秒调用一次 `ns_sysln("heartbeat")`。模板通过 `app/mid/nanosig_log.c` 将 nanosig 的原生日志接到所选日志实现，默认日志等级为 System，可在 `menuconfig` 的 nanosig 菜单调整。

心跳用 `ns_biz_module_export(heartbeat_init, heartbeat_deinit)` 注册，在初始化时通过 `ns_loop_get_default()` 获取 loop。新增模块时，由各模块管理自己的定时器、信号连接等资源。某个模块初始化失败时，`ns_module_init()` 会逆序清理已启动的模块，并返回原始错误。

循环退出时，入口调用 `ns_module_deinit()` 逆序清理模块，再撤销默认 loop 登记、销毁 loop 并调用 `ns_shutdown()`。应用要主动退出时，裸机由入口停止轮询，FreeRTOS 可以调用 `ns_loop_quit()`。
