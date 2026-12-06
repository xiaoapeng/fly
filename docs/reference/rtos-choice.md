# RTOS 选择快速参考

## 1. Scheduler 选择器

```
choice PACKAGE_SCHEDULER
    default PACKAGE_SCHEDULER_FREERTOS if PACKAGE_SCHEDULER_REQUIRE_FREERTOS
    default PACKAGE_SCHEDULER_EVENTHUB_OS if PACKAGE_SCHEDULER_REQUIRE_EVENTHUB_OS
    default PACKAGE_SCHEDULER_NONE
    PACKAGE_SCHEDULER_NONE          → 无 scheduler（bare-metal main loop）
    PACKAGE_SCHEDULER_EVENTHUB_OS   → eventhub-os（cooperative signal/slot framework）
    PACKAGE_SCHEDULER_FREERTOS      → depends on ARCH_CPU_FAMILY_CORTEX_M
                                       FreeRTOS（preemptive kernel）
```

- `PACKAGE_SCHEDULER` 负责互斥选择。没有显式选择或请求时，默认使用 `NONE`。
- 自定义应用在 Kconfig 中可 `select PACKAGE_SCHEDULER_REQUIRE_<leg>`，由条件 `default` 选择对应支路。显式写入 `defconfig` 的选择优先于请求位。 [Kconfig 规则](kconfig-rules.md)
- 手工 dual-pin 时（`CONFIG_PACKAGE_SCHEDULER_EVENTHUB_OS=y` + `CONFIG_PACKAGE_SCHEDULER_FREERTOS=y`），kconfiglib 归一为 `scheduler/Kconfig` 中声明顺序靠后的 leg（FreeRTOS）。

## 2. 生成模板的配置

工程生成器从包清单的默认配置和板卡数据生成应用的 `defconfig`。应用根目录的 `Kconfig` 引入 SDK 的架构和组件配置。构建从应用的 `CMakeLists.txt` 进入，生成的 Kconfig 文件位于 `build/config/`。

| 模板 | 调度器 | 组件 |
|---|---|---|
| `baremetal` | `CONFIG_PACKAGE_SCHEDULER_NONE=y` | 依板卡配置 |
| `baremetal-nanosig` | `CONFIG_PACKAGE_SCHEDULER_NONE=y` | `CONFIG_PACKAGE_NANOSIG=y` |
| `freertos-nanosig` | `CONFIG_PACKAGE_SCHEDULER_FREERTOS=y` | `CONFIG_PACKAGE_NANOSIG=y` |

从 SDK 根目录执行 `python3 tool/test/check_standalone_projects.py --matrix config`，可验证 CI 覆盖的板卡模板组合均选中对应架构和调度器，并且没有 Kconfig 警告。 [模板说明](../../templates/README.md) · [CI 流程](../CI.md)

## 3. 子包 Kconfig 与 CMake

调度器 Kconfig 按以下条件加载子包，子包内部也用所选调度器限制选项可见性。

- `package/scheduler/eventhub-os/Kconfig` → `if PACKAGE_SCHEDULER_EVENTHUB_OS`
- `package/scheduler/freertos/Kconfig` → `if PACKAGE_SCHEDULER_FREERTOS`

组件的 `CMakeLists.txt` 按 `CONFIG_PACKAGE_SCHEDULER_*` 决定拉取源码和注册目标。裸机应用使用 `NONE` 时，这两种调度器组件均保持禁用。

## 4. FreeRTOS 链接与中断

应用通过 `fly_link_package_libraries()` 链接 FreeRTOS 对象库，并沿 `PUBLIC` 依赖获得配置头文件和编译定义。构建目标、端口选择和断言处理见包内说明。 [FreeRTOS 包说明](../../package/scheduler/freertos/README.md)

FRDM-MCXN947 的裸机 nanosig 模板把板卡的 SysTick 时基加入构建。FreeRTOS 模板由 FreeRTOS port 接管 SysTick。 [裸机时基配置](../../templates/apps/baremetal-nanosig/app/configure.cmake)

## 5. 历史迁移名册

<a name="当时的两步迁移"></a>
<a name="依赖型外部包"></a>
<a name="当时新增的-freertos-示例"></a>
<a name="当时的中断及组件边界"></a>

早期 `project/` 工程的 defconfig 和 Kconfig 变更见 [迁移名册](../plans/scheduler-os-merge.md#历史迁移名册)。

## 6. 相关文档

- [Kconfig 硬性规则](kconfig-rules.md)
- [FreeRTOS 首次移植设计](../design/freertos-port.md)
- [FreeRTOS queue-set 后端](../design/queueset-backend.md)
