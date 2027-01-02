# 模板接口参考

应用开发者在生成的工程中调用[板级接口](#应用可调用的接口)，向已有目标[添加源码](#cmake-扩展点)。模板作者用[包清单](#包的选择与配置)声明能力，再通过 CMake 和 C 代码提供对应实现。新建和构建工程见[命令参考](cli.md)。

## 应用可调用的接口

所有内置模板都从生成工程的 `app/main.c` 进入应用。宿主程序直接向终端输出。MCU 板级头文件位于 `board/include/board/`，按职责引入，例如 `#include <board/log.h>`。普通裸机只在选择启动确认能力时生成[试运行确认逻辑](../../templates/apps/baremetal/app/boot_main.c)。

| 头文件 | 接口 | 调用时机和结果 |
| --- | --- | --- |
| [`board/board.h`](../../templates/boards/shared/board-api/include/board/board.h) | `void board_init(void)` | 每块 MCU 板卡在 `board/board.c` 实现。启动时基或调度器前调用一次，完成板级初始化 |
| `board/board.h` | `void board_idle(void)` | 裸机空闲时等待中断。先配置可唤醒内核的中断源，返回后重新检查事件 |
| `board/board.h` | `void board_reset(void)` | 在特权上下文完成数据保存和外设收尾后请求[系统复位](../../templates/boards/shared/board-api/reset.c)，调用后不返回 |
| [`board/log.h`](../../templates/boards/shared/board-api/include/board/log.h) | `size_t board_log_write_str(const char *str)` | 写入以 NUL 结尾的字符串，不写结束符、不追加换行。返回实际接受的字节数，空串或 `NULL` 返回 0 |
| `board/log.h` | `size_t board_log_write(const void *data, size_t size)` | 非阻塞写入指定字节，返回实际接受的字节数，可能小于 `size`。`data` 为 `NULL` 或 `size` 为 0 时返回 0 |
| [`board/time.h`](../../templates/boards/shared/cortex-m-timebase/include/board/time.h) | `bool board_time_init(void)` | 普通裸机可按需初始化，[裸机 nanosig 入口](../../templates/apps/baremetal-nanosig/app/main.c)在 `board_init()` 后初始化 SysTick。返回 `false` 时尝试记录错误并停在空闲循环 |
| `board/time.h` | `uint64_t board_time_now_us(void)` | 时基初始化成功后在主循环读取微秒计数，分辨率为 1 ms。在 `ns_init()` 前将此函数注册为 nanosig 时间源 |

**日志后端**　[`board/log.c`](../../templates/boards/shared/board-api/log.c) 提供字符串适配和默认的空实现。未启用后端时两个接口都返回 0。选择 [J-Link](../../templates/tools/jlink/pack.json) 或 [Renode](../../templates/tools/renode/pack.json) 会引入 [RTT 日志包](../../templates/logging/rtt/pack.json)，默认开启 `CONFIG_PACKAGE_SEGGER_RTT`，由 [`sink.c`](../../templates/logging/rtt/sink.c) 向上行通道 0 写入。普通工程和 MCUboot 工程可在 `menuconfig` 中关闭它。[RTT Shell 示例](../../templates/features/mcuboot-shell/pack.json)要求启用 RTT。

**时基与模块**　`board/timebase` 的 SysTick 实现只供裸机使用。重复初始化会清零计数。禁止在可抢占 SysTick 的中断内读时钟。FreeRTOS 自行管理 SysTick。应用入口创建、登记和销毁默认 loop，[业务模块](../../templates/apps/shared/nanosig/app/biz/heartbeat.c)借用它并显式传给连接接口。[模块启动与退出顺序](../../templates/README.md#nanosig-模块生命周期)

### 应用存储接口

FRDM-MCXN947 Core 0 的 [`storage`](../guides/application-workflow.md#配置应用存储分区) 非空时，应用可包含 [`<board/flash.h>`](../../templates/boards/frdm-mcxn947-core0/include/board/flash.h)。分区标识按名称生成，如 `BOARD_FLASH_PARAMS`，编号不能跨固件持久化。仅用户分区有标识。初始化后在应用上下文串行调用，与 OTA 擦写互斥，不在中断中调用。偏移相对分区起点，单位为字节。

| 函数 | 使用约束 |
| --- | --- |
| `board_flash_get_info` | 查询容量、写入粒度和擦除值 |
| `board_flash_get_sector` | 查询指定偏移处的扇区起点和大小，逐扇区遍历时使用本次返回的大小 |
| `board_flash_read` | 读取指定范围，成功返回 `BOARD_FLASH_OK` |
| `board_flash_write` | 先擦后写。偏移和长度都按写入粒度对齐。返回已验证的字节数，检查是否短写，首个单元失败返回负错误码 |
| `board_flash_erase` | 只擦除完整扇区。越界或边界未对齐时不擦除，硬件错误可能已经擦除前面的扇区 |

### MCUboot 启动与固件接收

[启动接口包](../../templates/boards/shared/boot-api/pack.json)提供公共声明，使用 `CONFIG_BOARD_BOOT` 表示具备试运行确认能力。选择 `support/mcuboot` 后由 MCUboot 和板卡实现这些接口。接收新镜像还需启用 `CONFIG_BOARD_UPDATE`。在应用上下文中串行调用以下接口，擦写和校验同步完成。[接入产品和验收恢复](../guides/mcuboot-workflow.md#接入产品和验收恢复)

| 头文件 | 接口 | 调用时机和结果 |
| --- | --- | --- |
| [`board/boot.h`](../../templates/boards/shared/boot-api/include/board/boot.h) | `board_boot_get_state()`、`board_boot_get_info(&info)` | 返回 `board_boot_state_t` 或填充 `board_boot_info_t`，包括 `state`、`flash_error` 和当前版本号 `major.minor.revision+build` |
| `board/boot.h` | `board_boot_confirm()`、`board_boot_self_test()` | 试运行时确认当前镜像。确认函数调用自检钩子，返回 `true` 才写入确认记录。产品可覆盖默认弱实现 |
| `board/boot.h` | `board_boot_wait_retry()` | 纯裸机自检未就绪时等待事件。中断须开启，返回后重新检查就绪条件 |
| [`board/update.h`](../../templates/boards/shared/boot-api/include/board/update.h) | `board_update_init()`、`board_update_get_state()`、`board_update_get_info(&info)` | 首次接收前初始化，无返回值，重复初始化会清空进度。查询返回 `board_update_state_t` 或填充 `board_update_info_t`，包括 `state`、已收字节数 `received`、总字节数 `total` 和 `flash_error` |
| `board/update.h` | `board_update_begin(total, sha256)`、`board_update_write(offset, data, length)`、`board_update_finish()` | 正常启动时擦除备用槽、顺序写入完整签名镜像、校验镜像。校验通过后进入就绪状态 |
| `board/update.h` | `board_update_request_trial()`、`board_update_abort()` | 前者登记试启动，由调用方复位。后者放弃本次接收并清空进度，保留已写入的 Flash 数据，不能撤销已登记的试启动 |

两个 `flash_error` 分别记录启动确认和接收操作的驱动错误，业务存储读写不会改写它们。每次确认开始时清零确认错误。初始化、开始接收或成功中止时清零接收错误。

**分别查询启动和接收状态。** 申请试启动成功后，接收器已空闲，设备仍在等待复位。`fw status` 优先显示待重启、试运行或启动错误。

| [启动状态](../../packages/mcuboot/src/boot_control.c) | [接收状态](../../packages/mcuboot/src/update.c) | [Shell 显示](../../packages/mcuboot-shell/fw.c) |
| --- | --- | --- |
| `BOARD_BOOT_NORMAL` | `BOARD_UPDATE_IDLE` | `confirmed` |
| `BOARD_BOOT_NORMAL` | `BOARD_UPDATE_DOWNLOADING` | `downloading` |
| `BOARD_BOOT_NORMAL` | `BOARD_UPDATE_READY` | `ready` |
| `BOARD_BOOT_PENDING` | `BOARD_UPDATE_IDLE` | `pending` |
| `BOARD_BOOT_TRIAL` | `BOARD_UPDATE_IDLE` | `trial` |
| `BOARD_BOOT_NORMAL` | `BOARD_UPDATE_ERROR` | `error` |
| `BOARD_BOOT_ERROR` | 任意 | `error` |

确认、开始接收、写入、校验、申请试启动和放弃接收均返回 [`board_fw_result_t`](../../templates/boards/shared/boot-api/include/board/fw_types.h)。`BOARD_FW_OK` 为 0，其他值表示单次操作失败，不能按位组合。例如待重启和试运行期间调用 `board_update_abort()` 会返回 `BOARD_FW_E_BUSY`，自检未通过时 `board_boot_confirm()` 返回 `BOARD_FW_E_SELF_TEST`。

## 包的选择与配置

| 时机 | 提供方与使用方 | 失败条件 |
| --- | --- | --- |
| 选择组合 | [包解析器](../../tools/python/template_packs.py)从显式选择的一块板卡和一个 APP 出发，用 `dependencies` 引入具体包，用 `requires` 匹配已选包的 `provides` | 缺少能力、依赖成环、包冲突、组合不兼容或文件目标重名时拒绝组合 |
| 生成工程 | [生成器](../../tools/python/project_new.py)复制骨架、包文件及清单，把配置初值和必需项写入 `defconfig` | 源文件缺失、覆盖骨架、板卡字段不符合 `app.board_bindings` 或初值与必需项冲突时失败 |
| 配置工程 | [构建器](../../tools/python/build.py)按 `fly.project.json` 从应用的 `tools/packs/` 重读清单，校验依赖和 Kconfig 的最终值 | 安装文件缺失、显式关闭必需项或 `config_requires` 中的符号未解析为 `y` 时失败 |

MCU 工程最多选一个声明 `firmware` 的支持包。参见 [MCUboot 清单](../../templates/features/mcuboot/pack.json)。生成器把 `app_version`（`x.y.z` 或签名版本 `x.y.z+n`）和 `app_link`（单个 `fly::` 目标）写入 `app/CMakeLists.txt`，把包内相对路径 `release` 指定的 CMake 内容插入根工程的 APP 子目录声明之后。未选择时仅发布普通 APP。生成后直接编辑工程的 CMake 文件，重新构建不会重新读取发布片段。

[FreeRTOS + nanosig](../../templates/apps/freertos-nanosig/pack.json) 要求板卡提供 `board/freertos-clock` 和 `board/log-hook`。前者配合 `clock_hz` 生成 SysTick 频率初值，后者只表明有日志写入接口，能否看到输出还取决于日志后端和读取工具。

该模板要求选择 FreeRTOS，依赖的[共享包](../../templates/apps/shared/nanosig/pack.json)要求启用 nanosig。堆和 broker 栈大小可调。[清单字段](../../templates/README.md#包清单与生成结果) · [初始配置和必需配置](kconfig-rules.md#r5-区分初始配置和必需配置)

## CMake 扩展点

自研库创建后调用 `fly_apply_project_warnings(target)`，只对该目标的 C/C++ 编译生效。混编库用 `fly_apply_project_warnings(target adapter.c)` 列出自研文件。源码属性作用于目标所在的 CMake 目录，同目录复用该文件的目标也会继承。

在 [APP 子目录](../../templates/scaffold/app/CMakeLists.txt) 用 `add_executable()` 定义目标，添加源码后链接板卡和组件。以普通 MCU 工程为例，下面的 `sensor_app` 可以替换成自己的目标名。

```cmake
add_executable(sensor_app main.c)
fly_target_partition(sensor_app APP VERSION "0.1.0")
target_link_libraries(sensor_app PRIVATE fly::board fly::packages)
fly_configure_application(sensor_app)
```

`sensor_app` 是编译目标，`APP` 是布局中的分区。改名时同步更新[根目录](../../templates/scaffold/CMakeLists.txt)中引用该目标的打包或签名声明。重新配置后在 `build/cmake/actions.json` 核对 `target` 与 `elf_path`，命令行调试和 VS Code 从这里定位构建符号。

| 提供方 | 调用方与时机 | 需要提供的内容 |
| --- | --- | --- |
| 板卡包 | SDK 加载板级脚本后调用 `fly_configure_board(target)` | 在传入的 `fly_board` 接口目标上用 `INTERFACE` 声明源码、头文件目录、芯片依赖和链接选项。普通 MCU 在根作用域设置 `FLY_FLASH_ADDRESS` 和 `FLY_FLASH_SIZE`，表示默认 APP 起始地址和字节容量。宿主板卡校验平台和编译目标，设置 `FLY_BOARD_HOST` 跳过固件打包 |
| `board/timebase` 板卡 | 板卡引入 [`timebase.cmake`](../../templates/boards/shared/cortex-m-timebase/timebase.cmake) | 裸机调度器下为固件目标链接静态时基库，要求正整数 `FLY_BOARD_CLOCK_HZ`。引用时间接口时才引入 SysTick 处理函数。FreeRTOS 不公开时间接口，也不编译时基库 |
| 日志支持包 | 板卡配置之后，SDK 按 `log_sink.enabled_by` 选择实现 | `firmware/log-sink` 和 `log_sink` 配套声明。启用一个时链接其目标，启用多个时配置失败。[RTT 示例](../../templates/logging/rtt/pack.json) |
| APP 包 | 生成时由[文件清单](../../templates/README.md)选出附加源码，构建时加载 `app/CMakeLists.txt` | 链接 `fly::board`。用 `fly::packages` 链接全部已注册组件，或改为按需链接[可用组件](../contributing/add-sdk-package.md)。末尾调用 `fly_configure_application(target)` 配置构建输出和工具动作。宿主跳过分区绑定 |
| 固件功能包 | 子目录定义目标后，根目录声明签名和发布目标 | 用 `fly_add_firmware_image()` 的 `TARGETS` 组合目标或用 `FIRMWARE_TARGETS` 指定显式分区。用 [FILES 附带自定义 OTA 文件](../guides/application-workflow.md#附带自定义-ota-文件)。[分区约束](../guides/application-workflow.md#配置固件分区) |

[MCUboot 功能包](../../templates/features/mcuboot/pack.json)要求板卡声明 `board/mcuboot`，在 `fly_board` 上设置 `FLY_BOARD_MCUBOOT_PORT`。APP 绑定 `APP` 分区并设置签名版本，例如 `1.0.0+0`。同工程构建 BOOT 时，APP 还要直接链接 `fly::mcuboot-app`，即使用了 `fly::packages` 也要保留。[启动目标](../../templates/features/mcuboot/CMakeLists.txt)绑定 `BOOT` 分区和独立版本，再用 `fly_configure_mcuboot(fly_boot PUBLIC_KEY ...)` 接入适配脚本。[启动入口](../../templates/features/mcuboot/main.c)可在 `board_boot_run()` 前添加自定义逻辑。

**装配内部变量**　[清单转换脚本](../../tools/python/project_actions.py)生成 `fly-packs.cmake`。SDK 按装配阶段加载 `FLY_PACK_*_CMAKE` 中的脚本，使用 `FLY_PACK_LOG_SINKS` 和 `FLY_PACK_ACTION_TARGETS` 连接日志与工具。扩展时修改所属包的清单和脚本，让 SDK 重新生成这些变量。

**跨阶段依赖**　若直接依赖的两端都声明 `cmake` 入口，依赖包只能在同一阶段或更早加载。内置 MCU 板卡直接或间接依赖 [`support/board-api`](../../templates/boards/shared/board-api/pack.json)，该包只提供文件。板卡声明 `board/log-hook`，由板级 CMake 把 `board/log.c` 和 `board/reset.c` 编入 APP。旧工程见[板卡迁移](../guides/sdk-setup-upgrade.md#迁移早期板卡工程)。

## 工具动作

[工具包](../../templates/README.md#工具与动作)以 `(name, provider)` 注册动作，重复注册会被拒绝。应用请求动作时，[分派器](../../tools/python/project_actions.py)依次使用显式 `--via`、工程默认值或唯一候选。有多个候选且未指定提供者时报 `AMBIGUOUS_PROVIDER`，找不到请求的提供者时报 `PROVIDER_NOT_FOUND`。

`flash-run` 和 `export` 接收固件归档，`debug` 可接收归档或构建结果，`log` 可读取归档或无需输入，具体以动作声明的 `inputs` 为准。处理脚本通过 `--request` 和 `--result` 交换 JSON，结果与请求或退出码不一致时报 `PROTOCOL_ERROR`。[进程协议](../../tools/python/action_protocol.py) · [固件动作参数](cli.md#固件动作参数)

## 分层验证

1. **生成与配置**　用[配置矩阵](../../tools/tests/README.md#模板与配置验收)核对兼容组合和必需项。[清单测试](../../tools/tests/test_template_packs.py)核对共享板级接口与时基文件各自的唯一来源。
2. **编译与链接**　按[目标平台](../../tools/tests/README.md#选择检查)运行 ARM 或宿主矩阵。确认 CMake 函数可调用、目标有对应实现，关闭可选日志后仍可链接。
3. **发布与运行**　涉及打包时[核对分区和归档](../../tools/tests/README.md#固件包验收)。在支持的模型上检查[启动日志](../../templates/README.md#renode-验证)，nanosig 模板还要核对连续心跳。实际时钟、外设和探针行为按[实板验收](../../tools/tests/manual_board_checks.md)单独记录。
