# 模板接口参考

应用开发者在生成的工程中调用[板级接口](#应用可调用的接口)，向已有目标[添加源码](#cmake-扩展点)。模板作者用[包清单](#包的选择与配置)声明能力，再通过 CMake 和 C 代码提供对应实现。新建和构建工程见[命令参考](cli.md)。

## 应用可调用的接口

内置 MCU 模板从 `app/main.c` 启动。应用通过 [`board.h`](../../templates/boards/shared/board-api/include/board.h) 调用板级接口。宿主板卡改用 [`board/app_main.c`](../../templates/boards/host-linux-x64/app_main.c)，直接向终端输出，不依赖 MCU 接口。

| 接口 | 提供方与调用时机 | 返回值与限制 |
| --- | --- | --- |
| `void board_init(void)` | 板卡的 `board/board.c` 实现。入口在启动时基或调度器前调用一次 | 返回后应用按该板卡的时钟配置运行。无错误返回值 |
| `void board_idle(void)` | 板卡实现。裸机入口在空闲时调用 | 先配置可唤醒内核的中断源。等待一次中断后返回，调用方重新检查事件 |
| `void board_log(const char *message)` | [共享实现](../../templates/boards/shared/board-api/log.c)接收非空指针，指向以 NUL 结尾的字符串 | 将结束符前的字节交给 `fly_log_write`，忽略实际写入量 |
| `size_t fly_log_write(const void *data, size_t size)` | 应用通过 [`mid/fly_log.h`](../../templates/scaffold/app/include/mid/fly_log.h) 向选中的日志实现发送字节 | 非阻塞，返回接受的字节数，可能小于请求值。未启用日志后端时[返回 0](../../templates/scaffold/app/mid/fly_log.c) |

**日志默认值**　普通 MCU 工程只选板卡和 APP 时，`fly_log_write()` 丢弃数据并返回 0。选择 [J-Link](../../templates/tools/jlink/pack.json) 或 [Renode](../../templates/tools/renode/pack.json) 会引入 [RTT 日志包](../../templates/logging/rtt/pack.json)，默认开启 `CONFIG_PACKAGE_SEGGER_RTT`，通过上行通道 0 输出。普通工程可在 `menuconfig` 中关闭它。[MCUboot](../../templates/features/mcuboot/pack.json) 要求启用 RTT。

**裸机时钟**　板卡提供 `board/timebase` 时，[裸机 nanosig 入口](../../templates/apps/baremetal-nanosig/app/main.c)在 `board_init()` 后调用 [`board_time.h`](../../templates/boards/shared/cortex-m-timebase/include/board_time.h) 中的 `bool board_time_start(void)`。返回 `false` 时尝试记录错误并停在空闲循环。成功后在 `ns_init()` 前注册 `board_time_us`。它返回单调不减的 `uint64_t` 微秒计数，当前分辨率为 1 ms。FreeRTOS 自行管理 SysTick。

**nanosig 模块**　应用入口创建、登记和销毁默认 loop。[业务模块](../../templates/apps/shared/nanosig/app/biz/heartbeat.c)在初始化时借用 loop，显式传给连接接口。初始化失败的模块自行释放已申请的资源，框架逆序清理已成功启动的模块。[模块启动与退出顺序](../../templates/README.md#nanosig-模块生命周期)

## 包的选择与配置

| 时机 | 提供方与使用方 | 失败条件 |
| --- | --- | --- |
| 选择组合 | [包解析器](../../tool/python/template_packs.py)从显式选择的一块板卡和一个 APP 出发，用 `dependencies` 引入具体包，用 `requires` 匹配已选包的 `provides` | 缺少能力、依赖成环、包冲突、组合不兼容或文件目标重名时拒绝组合 |
| 生成工程 | [生成器](../../tool/python/project_new.py)复制骨架、包文件及清单，把配置初值和必需项写入 `defconfig` | 源文件缺失、覆盖骨架、板卡字段不符合 `app.board_bindings` 或初值与必需项冲突时失败 |
| 配置工程 | [构建器](../../tool/python/build.py)按 `fly.project.json` 从应用的 `tool/packs/` 重读清单，校验依赖和 Kconfig 的最终值 | 安装文件缺失、显式关闭必需项或 `config_requires` 中的符号未解析为 `y` 时失败 |

[FreeRTOS + nanosig](../../templates/apps/freertos-nanosig/pack.json) 要求板卡提供 `board/freertos-clock` 和 `board/log-hook`。前者配合 `clock_hz` 生成 SysTick 频率初值，后者只表明有日志写入接口，能否看到输出还取决于日志后端和读取工具。

该模板要求选择 FreeRTOS，依赖的[共享包](../../templates/apps/shared/nanosig/pack.json)要求启用 nanosig。堆和 broker 栈大小可调。[清单字段](../../templates/README.md#包清单与生成结果) · [初始配置和必需配置](kconfig-rules.md#r5-区分初始配置和必需配置)

## CMake 扩展点

[根 CMake](../../templates/scaffold/CMakeLists.txt)按 `app.firmware_target` 创建可执行目标。应用和包脚本使用只读目标名 **`FLY_PACK_TARGET`**。在 [`app/CMakeLists.txt`](../../templates/scaffold/app/CMakeLists.txt) 中用 `target_sources("${FLY_PACK_TARGET}" PRIVATE biz/sensor.c)` 加入自己的源文件。

| 提供方 | 调用方与时机 | 需要提供的内容 |
| --- | --- | --- |
| 板卡包 | 根 CMake 创建目标后加载板级脚本，调用 `fly_configure_board(target)` | MCU 板卡加入板级源码、头文件路径、芯片目标和链接脚本。脚本在根作用域设置 `FLY_FLASH_ADDRESS` 和 `FLY_FLASH_SIZE`，指定默认 APP 分区的起始地址和字节容量。宿主板卡设置 `FLY_BOARD_HOST` 和 `FLY_BOARD_APP_SOURCE`，切换入口并跳过固件打包 |
| `board/timebase` 板卡 | [裸机 APP 配置脚本](../../templates/apps/baremetal-nanosig/app/configure.cmake)调用 [`fly_add_board_timebase(target)`](../../templates/boards/shared/cortex-m-timebase/timebase.cmake) | 加入时基源码和时钟宏。共享实现要求裸机调度器和正整数 `FLY_BOARD_CLOCK_HZ`，否则配置失败 |
| 日志支持包 | 板卡配置之后，根 CMake 按 `log_sink.enabled_by` 选择实现 | `firmware/log-sink` 和 `log_sink` 配套声明。启用一个时链接其目标，启用多个时配置失败。[RTT 示例](../../templates/logging/rtt/pack.json) |
| APP 包 | 骨架登记入口后加载 APP 可选的 `cmake` 脚本 | 补充业务源码、头文件路径和额外链接目标。随后根 CMake 调用 `fly_link_package_libraries()` 链接[已启用的组件](../contributing/add-sdk-package.md) |
| 固件功能包 | 根 CMake 为 MCU 目标声明发布包时，优先调用可选的 `app_configure_firmware()` | 由该函数声明全部发布包。未定义时骨架用 `fly_add_firmware_image()` 声明仅含 APP 的 `default` 包。[分区约束](../guides/application-workflow.md#配置固件分区) |

[MCUboot 功能包](../../templates/features/mcuboot/project.cmake)还要求板卡声明 `board/mcuboot`，并在 APP 目标上设置 `FLY_BOARD_MCUBOOT_PORT` 属性。功能包加载该脚本，调用 `fly_add_board_mcuboot()` 创建 BOOT 并配置 APP。缺少适配入口时配置失败。

**装配内部变量**　[清单转换脚本](../../tool/python/project_actions.py)生成 `fly-packs.cmake`。骨架按板卡、支持包、APP、工具包的顺序加载 `FLY_PACK_*_CMAKE` 中的脚本，使用 `FLY_PACK_LOG_SINKS` 和 `FLY_PACK_ACTION_TARGETS` 连接日志与工具。扩展时修改所属包的清单和脚本，让骨架重新生成这些变量。

**跨阶段依赖**　若直接依赖的两端都声明 `cmake` 入口，依赖包只能在同一阶段或更早加载。内置 MCU 板卡直接或间接依赖 [`support/board-api`](../../templates/boards/shared/board-api/pack.json)，该包只提供文件。板卡声明 `board/log-hook`，由板级 CMake 把 `board/log.c` 编入 APP。旧工程见[板卡迁移](../guides/sdk-setup-upgrade.md#迁移早期板卡工程)。

## 工具动作

[工具包](../../templates/README.md#工具与动作)以 `(name, provider)` 注册动作，重复注册会被拒绝。应用请求动作时，[分派器](../../tool/python/project_actions.py)依次使用显式 `--via`、工程默认值或唯一候选。有多个候选且未指定提供者时报 `AMBIGUOUS_PROVIDER`，找不到请求的提供者时报 `PROVIDER_NOT_FOUND`。

`flash-run` 和 `export` 接收固件归档，`debug` 可接收归档或构建结果，`log` 可读取归档或无需输入，具体以动作声明的 `inputs` 为准。处理脚本通过 `--request` 和 `--result` 交换 JSON，结果与请求或退出码不一致时报 `PROTOCOL_ERROR`。[进程协议](../../tool/python/action_protocol.py) · [固件动作参数](cli.md#固件动作参数)

## 分层验证

1. **生成与配置**　用[配置矩阵](../../tool/test/README.md#模板与配置验收)核对兼容组合和必需项。[清单测试](../../tool/test/test_template_packs.py)核对 `board.h` 和 `log.c` 各自的唯一来源，并验证旧版 STM32 清单仍能加载。
2. **编译与链接**　按[目标平台](../../tool/test/README.md#选择检查)运行 ARM 或宿主矩阵。确认 CMake 函数可调用、目标有对应实现，关闭可选日志后仍可链接。
3. **发布与运行**　涉及打包时[核对分区和归档](../../tool/test/README.md#固件包验收)。在支持的模型上检查[启动日志](../../templates/README.md#renode-验证)，nanosig 模板还要核对连续心跳。实际时钟、外设和探针行为按[实板验收](../../tool/test/manual_board_checks.md)单独记录。
