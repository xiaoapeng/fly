# FLY 编码与注释规范

FLY 自有的 SDK 代码和工程模板采用中文注释。新文件按本页编写，维护已有代码时同步更新涉及的声明和实现。**公开声明写清调用条件和结果，实现代码在关键分支旁解释原因。** 接口由谁提供、何时调用，见[模板接口](../reference/template-api.md)。

## 编码与命名

- 源码、构建脚本和 Markdown 使用 UTF-8，新文件不带 BOM。批量修改后检查差异中的中文、路径和换行。
- C 函数和变量用 `snake_case`，宏用 `UPPERCASE`。缩进用四个空格，指针和大括号位置与所在文件一致。仅本文件使用的函数和对象优先用 `static`。
- 名称或注释写清单位。例如 [FreeRTOS 应用](../../templates/apps/freertos-nanosig/app/main.c)的 `FLY_APP_STACK_WORDS` 按 `StackType_t` 元素计数，[nanosig](../../package/nanosig/Kconfig) 的 `PACKAGE_NANOSIG_FREERTOS_BROKER_STACK_BYTES` 按字节计数。

### 板级接口

MCU 模板把公开板级头文件放在生成工程的 `board/include/board/`，按职责用 `#include <board/...>` 引入。新增或修改接口时同步核对[模板接口参考](../reference/template-api.md#应用可调用的接口)。

- **命名**　初始化、空闲与复位用 `board_init()`、`board_idle()`、`board_reset()`。其他接口用 `board_<模块>_<动作>`，类型用 `board_<模块>_<名称>_t`，枚举值用 `BOARD_<模块>_<名称>`。例如 `board_boot_get_state()` 返回 `board_boot_state_t`，其中 `BOARD_BOOT_TRIAL` 表示试运行。详情查询用 `board_boot_get_info(&info)` 填充调用方提供的 `board_boot_info_t`。
- **单位与结果**　时间接口在名称中标明单位，在注释中区分单位和分辨率。字节写入和字符串写入都返回实际接受的字节数，说明短写、空输入、结束符和换行的处理方式。
- **职责**　板卡实现硬件相关操作，复用代码放入共享包，日志后端由日志包提供。所属包在 `pack.json` 登记文件和能力，CMake 负责选取实现。应用直接使用原生 `ns_*` 接口管理事件循环和模块。修改公开接口时同步迁移调用方和示例，不加转发函数或兼容别名。
- **可选功能**　声明、调用、实现和链接使用同一配置条件。例如 `CONFIG_PACKAGE_MCUBOOT_UPDATE` 控制固件接收，关闭后仍可通过 `<board/boot.h>` 确认试运行。切换配置后分别检查编译和链接。

## C 文件与公开接口

新建 `.c` 和 `.h` 文件时，用 Doxygen 文件头标出文件名和职责。多个接口共有的初始化顺序、资源归属或平台限制可以集中写在文件头。保留版权和许可证，作者、日期及修改历史由 Git 记录。

```c
/**
 * @file time.h
 * @brief 提供裸机单调时钟。
 *
 * 时基占用 SysTick。FreeRTOS 工程由内核接管 SysTick。
 */
```

公开 C 头文件使用包含保护，在 `#ifdef __cplusplus` 条件下用 `extern "C"` 包住对外函数声明。公开函数、类型、字段、枚举值和宏使用中文 Doxygen 注释。简单声明用一句话说明用途，复杂接口按需选择标签。以[日志写入接口](../../templates/boards/shared/board-api/include/board/log.h)为例。

```c
#include <stddef.h>

/**
 * @brief 向当前日志后端写入一段数据。
 *
 * @param data 调用方持有的缓冲区，在本次调用期间保持可读。
 * @param size 待写入的字节数。
 * @return 后端实际接受的字节数，可能小于 size。
 *         未启用日志后端、data 为 NULL 或 size 为 0 时返回 0。
 */
size_t board_log_write(const void *data, size_t size);
```

| 调用方需要知道什么 | 写法 |
| --- | --- |
| 调用前提与完成后的状态 | 用 `@pre`、`@post` 写明调用顺序、重复调用的效果，以及失败后能否重试、由谁清理。 |
| 参数与结果 | 用 `@param` 写明有效范围、单位、空指针语义和缓冲区长度。需要区分方向时用 `@param[in]`、`@param[out]` 或 `@param[in,out]`。用 `@return` 概括结果，需区分错误码时用 `@retval` 逐项说明。 |
| 结构体、枚举与宏 | 在字段旁说明指针所有者、有效期、单位和特殊值。标明枚举值能否按位组合。函数式宏说明实参求值次数和副作用。 |
| 重要限制与关联操作 | 用 `@warning` 提醒误用后果，`@note` 补充实现限制，`@see` 指向配对操作或相关接口。 |

### 嵌入式接口检查

按接口实际涉及的资源核对声明、调用方和各后端实现。只有部分平台提供的能力，在对应平台或配置条件下说明。

- **中断与并发**　明确 ISR 能否调用、回调在哪个线程执行、谁负责串行化，以及是否阻塞、超时单位和超时后状态。涉及异步操作时标明缓冲区和回调上下文何时可复用或释放。参见[按键扫描与订阅](../../package/nsbtn/include/nsbtn/nsbtn.h)。
- **时钟与外设**　说明时钟来源、返回单位、实际分辨率，占用哪些定时器、中断或 DMA 通道，以及何时释放。例如 [Cortex-M 时基](../../templates/boards/shared/cortex-m-timebase/time.c)每次中断累加 1000 微秒，读数单位为微秒，分辨率为 1 毫秒。
- **Flash 与分区**　区分绝对地址与相对偏移，标出容量、对齐要求、擦除粒度和失败后哪些数据仍有效。布局与发布包应满足[固件分区约定](../guides/application-workflow.md#配置固件分区)。

### 内部实现

在操作附近解释硬件限制、并发前提和异常路径。例如在 `board_time_now_us()` 读取计数器前说明为何需要临界区。

```c
/*
 * 32 位内核分段读取 64 位计数器时，SysTick 可能在两次读取之间更新计数。
 * 读取后恢复原中断状态，避免意外打开调用方已屏蔽的中断。
 */
```

## 多阶段资源清理

C 函数分阶段获取资源时，默认把清理代码放在函数末尾，用 `goto` 汇合失败路径。简单校验可直接返回。[纯裸机入口](../../templates/apps/baremetal/app/main.c)没有需要回收的资源，保持顺序执行即可。

- `goto` 只向下跳到清理标签。标签按清理动作命名，放在对应操作前。每个失败分支跳到第一个需要执行的清理动作，跳过尚未取得或已回滚的资源。
- 正常退出和失败退出共用清理代码，按获取的逆序逐项释放。若后续清理依赖前一步成功，先检查结果，失败时停止相关清理。

以[裸机 nanosig](../../templates/apps/baremetal-nanosig/app/main.c) 和 [FreeRTOS nanosig](../../templates/apps/freertos-nanosig/app/main.c) 入口为例。

| 退出位置 | 从哪里开始清理 |
| --- | --- |
| `ns_init()` 失败 | 直接报告失败，无需调用 `ns_shutdown()` |
| `ns_loop_create()` 失败 | `goto shutdown`，只调用 `ns_shutdown()` |
| `ns_module_init()` 失败 | 框架已回滚启动成功的模块，`goto destroy_loop` 跳过 `ns_module_deinit()`，从撤销默认 loop 登记开始 |
| 模块启动成功，事件循环退出或报错 | 先调用 `ns_module_deinit()`，再撤销默认 loop 登记 |

撤销登记后调用 `ns_loop_destroy()`。**销毁失败时，loop 仍可能依赖运行时，禁止调用 `ns_shutdown()`。** 模块自身初始化到一半失败时，由该模块清理已取得的资源。

## CMake、Python 与 Kconfig

- **CMake**　公共函数用 `fly_<动词>_<对象>`，SDK 私有函数用 `_fly_` 前缀，应用封装用 `app_` 前缀。在公共函数前用 `#` 说明参数、调用阶段、依赖的目标与配置、产生的文件或目标属性变化。以 [fly_add_board_timebase](../../templates/boards/shared/cortex-m-timebase/timebase.cmake) 为例，需要说明固件目标已创建、仅支持裸机调度器，以及函数会添加时基源码和时钟编译定义。
- **Python**　模块和公共函数用中文 docstring 说明用途，按需记录输入、返回值、异常和文件副作用。复杂的依赖顺序、兼容处理和失败回滚在实现处解释。涉及命令行时同步核对帮助与[命令参考](../reference/cli.md)。
- **Kconfig**　面向配置工程的用户编写 `help`，说明启用后会发生什么、依赖哪些能力、数值单位和错误设置的影响。例如 [FreeRTOS 时钟设置](../../package/scheduler/freertos/Kconfig)需要说明，配置频率与板卡实际频率不符时，延时和超时会按比例缩短或延长。区分[模板必需项与可调初值](../reference/kconfig-rules.md#r5-区分初始配置和必需配置)。

## 第三方代码与生成文件

上游库、厂商源码及自动生成文件保留原有风格。需要定制外部源码时维护[补丁](../../templates/README.md#git-源码与补丁)。修改生成结果时回到模板、生成器或配置源，再按[验证改动](../../AGENTS.md#验证改动)用新工程核对实际输出。
