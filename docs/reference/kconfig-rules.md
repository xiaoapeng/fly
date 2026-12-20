# Kconfig 规则（硬性）

适用于 SDK 的 `arch/**/Kconfig`、`packages/**/Kconfig` 和独立应用的 `Kconfig`。改模板清单先看 [R5](#r5-区分初始配置和必需配置)，排查调度器选择看 [RTOS 参考](rtos-choice.md)。

## R1 由 choice 决定选中项

禁止对 `choice` 成员使用 `select` 或 `imply`。kconfiglib 会忽略这类请求。若 `loadconfig` 或 `menuconfig` 出现 `no effect on choice symbols`，按 R2 改写默认选择，或按 R5 声明必需项。

## R2 用请求位表达跨模块的默认选择

组件定义一个没有提示文字的内部 `bool` 作为请求位。需要该默认值的应用或模块用 `select` 置位，组件在 `choice` 中用条件 `default` 读取它。例如，自定义应用可这样请求 FreeRTOS。

```kconfig
config APP_USE_FREERTOS
    bool "Prefer FreeRTOS"
    select PACKAGE_SCHEDULER_REQUIRE_FREERTOS
```

[调度器 Kconfig](../../packages/schedulers/Kconfig) 用 `default PACKAGE_SCHEDULER_FREERTOS if PACKAGE_SCHEDULER_REQUIRE_FREERTOS` 响应请求。未被模板限定时，用户显式选择的可用成员优先。

## R3 依赖从应用指向组件

应用通过请求位表达偏好，组件根据通用架构能力和组件选项判断可用性。组件 Kconfig 禁止引用 `PROJECT_*`、具体工程或板卡符号。

## R4 choice 内多个 `default` 的顺序

按声明顺序取第一个条件成立且目标成员可见的 `default`。成员的 `depends on` 不满足时继续检查下一项。无条件回退放在所有条件默认值之后。

## R5 区分初始配置和必需配置

| 配置用途 | 在所属包的 `pack.json` 中声明 |
| --- | --- |
| 允许用户调整的初始值 | APP 包用 `app.config_defaults`，`support` 包用顶层 `config_defaults`。生成器将初值写入 `defconfig`。 |
| 必须为 `y` 的布尔符号或布尔 choice 成员 | 用顶层 `config_requires` 列出带 `CONFIG_` 前缀的符号。生成器合并所选包及其依赖的要求，配置时再次校验。 |

新增必需项时，在组件 Kconfig 中读取 `FLY_REQUIRED_CONFIG_<符号名>`，符号名去掉 `CONFIG_` 前缀。保留平台依赖，按类型约束菜单。

- **普通布尔项**在必需时隐藏开关并设置 `default y`，保留可调子项。参见 [nanosig](../../packages/nanosig/Kconfig)。
- **choice 成员**保留整个 choice 的菜单入口，用各成员的 `depends on` 隐藏冲突项。隐藏整个 choice 会让所有成员都不可选。参见[调度器](../../packages/schedulers/Kconfig)。

[配置入口](../../tools/python/build.py)同时检查用户的显式请求和最终解析值。显式关闭必需项、选择冲突成员或必需项未解析为 `y` 时，配置应失败并指出要求该项的包。

## R6 新增应用配置

改 SDK 包时，先从 SDK 根目录运行 `python3 tools/tests/check_standalone_projects.py --matrix config`，确认兼容组合全部通过。[回归检查](../../tools/tests/README.md)

在 SDK 仓库外新建应用，进入应用根目录运行以下命令。Windows 用 `build.bat`，直接在 `build/config/.config` 中查找相应成员。

```sh
./build.sh loadconfig defconfig
grep -E '^CONFIG_PACKAGE_SCHEDULER_(NONE|EVENTHUB_OS|FREERTOS)=y$' build/config/.config
./build.sh build
```

- **默认配置**加载无 Kconfig 警告，恰好一个调度器成员为 `y` 且符合[模板要求](rtos-choice.md#2-生成模板的配置)，应用编译链接通过。
- **可选项**支持增量切换时，在同一构建目录关闭后重新构建，确认编译和链接仍通过。
- **必需项**在配置副本中关闭该项或选择冲突成员。运行 `./build.sh loadconfig <副本路径>` 应按 R5 报错，`build/config/` 中的 `.config`、`.config.cmake` 和 `autoconf.h` 保持不变。

## R7 改 Kconfig 时沿用原块既有字段顺序

先对照相邻两三个同类块。修改时把 `depends on`、`default`、`select` 或 `imply` 放在同类字段所在位置，新块沿用同一顺序和缩进。若原块在类型后声明依赖、在 `help` 后列出 `select` 和 `imply`，新增的选择语句也要连续放在块尾。

## 变更历史

早期工程从直接选择调度器成员迁移到请求位的记录见 [OS 包迁移名册](../plans/scheduler-os-merge.md#历史迁移名册)。
