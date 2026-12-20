# RTOS 选择快速参考

## 1. Scheduler 选择器

[调度器 Kconfig](../../packages/schedulers/Kconfig) 用 `choice PACKAGE_SCHEDULER` 在裸机循环（`NONE`）、协作式 eventhub-os（`EVENTHUB_OS`）和抢占式 FreeRTOS（`FREERTOS`）中选择一项。

- **模板指定了调度器**时，先查[所选包的要求](#2-生成模板的配置)。显式关闭必需成员或同时请求另一个成员，配置会报错并指出声明要求的包。
- **模板允许选择**时，显式选择的可用成员优先。没有显式选择时，依次检查 `PACKAGE_SCHEDULER_REQUIRE_FREERTOS` 和 `PACKAGE_SCHEDULER_REQUIRE_EVENTHUB_OS` 请求位，取首个满足条件且可用的成员，最后回退到 `NONE`。自定义应用设置默认值见 [Kconfig 规则 R2](kconfig-rules.md#r2-用请求位表达跨模块的默认选择)。
- **FreeRTOS 不可选**时，核对所选架构的内核类型和 NVIC 优先级位数。Cortex-M4/M7 还要核对硬件 FPU 和浮点 ABI，Cortex-M33 要核对 TrustZone 模式。支持的组合见 [FreeRTOS 端口映射](../../packages/schedulers/freertos/README.md#generic-fact--port-mapping)。

## 2. 生成模板的配置

下表列出 APP 及其依赖通过 `config_requires` 指定的必需项。两个 nanosig 模板通过[共享运行时包](../../templates/apps/shared/nanosig/pack.json)引入 `CONFIG_PACKAGE_NANOSIG=y`。

| APP 清单 | 必需调度器 | nanosig |
| --- | --- | --- |
| [baremetal](../../templates/apps/baremetal/pack.json) | `CONFIG_PACKAGE_SCHEDULER_NONE=y` | 可选 |
| [baremetal-nanosig](../../templates/apps/baremetal-nanosig/pack.json) | `CONFIG_PACKAGE_SCHEDULER_NONE=y` | 必需 |
| [freertos-nanosig](../../templates/apps/freertos-nanosig/pack.json) | `CONFIG_PACKAGE_SCHEDULER_FREERTOS=y` | 必需 |

切换调度器前，先调整依赖原调度器的源码及所属包清单。已有工程读取应用内的 `tools/packs/<包 ID>/pack.json`。首次配置加载 `defconfig`，后续构建优先读取 `build/config/.config`。修改 `defconfig` 后，按 [Kconfig 规则 R6](kconfig-rules.md#r6-新增应用配置) 重新加载并检查实际选中项。

## 3. 子包 Kconfig 与 CMake

调度器 Kconfig 用 `if` 控制两个子包的菜单可见性。[上层 CMake](../../packages/schedulers/CMakeLists.txt) 始终进入两个子目录，各子包再根据对应的 `CONFIG_PACKAGE_SCHEDULER_*` 开关拉取源码和注册目标。选中 `NONE` 时，两者均跳过拉取和注册。

## 4. FreeRTOS 链接与中断

应用通过 `fly::packages` 或单独链接 `fly::freertos` 引入 FreeRTOS 对象库，沿 `PUBLIC` 依赖获得配置头文件和编译定义。排查目标注册或断言处理见 [FreeRTOS 包说明](../../packages/schedulers/freertos/README.md)。

FRDM-MCXN947 的[裸机 nanosig 模板](../../templates/apps/baremetal-nanosig/app/main.c)使用板卡的 SysTick 时基。FreeRTOS 模板由内核端口接管 SysTick。切换时确认只有所选实现提供 `SysTick_Handler` 强符号。

## 5. 历史迁移名册

<a name="当时的两步迁移"></a>
<a name="依赖型外部包"></a>
<a name="当时新增的-freertos-示例"></a>
<a name="当时的中断及组件边界"></a>

早期 `project/` 工程的配置变更见[迁移名册](../plans/scheduler-os-merge.md#历史迁移名册)，最初的 MCXN947 适配见 [FreeRTOS 首次移植设计](../design/freertos-port.md)。

## 6. 相关文档

排查 watcher 生命周期、队列容量或 ISR 通知时，查阅 [FreeRTOS queue-set 后端](../design/queueset-backend.md)。
