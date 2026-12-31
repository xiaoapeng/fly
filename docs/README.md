<a name="贡献者文档"></a>

# FLY 文档

第一次使用 FLY，按[首页快速开始](../README.md#快速开始)在 Renode 中运行示例，修改心跳间隔并验证结果。已有工程可直接查看[构建已有应用](../README.md#构建已有应用)。

<a name="索引"></a>
<a name="结构"></a>

## 应用开发

| 要做的事 | 从这里开始 |
| --- | --- |
| 安装工具或排查失败 | [按平台准备环境](guides/first-run-environment.md) · [离线诊断](reference/cli.md#环境诊断) · [按报错恢复](guides/first-run-environment.md#按报错恢复) |
| 新建应用、选板和工具 | [板卡与宿主平台](../templates/README.md#板卡与宿主平台) · [从模板创建工程](guides/application-workflow.md#从模板创建工程) |
| 配置、编译和调试 | [应用目录与构建命令](guides/application-workflow.md#配置并构建) · [直接运行 CMake](guides/application-workflow.md#直接运行-cmake) · [VS Code、GDB 和 clangd](guides/vscode-debugging.md) |
| 打包和运行 | [配置分区](guides/application-workflow.md#配置固件分区) · [打包固件](guides/application-workflow.md#打包固件) · [实板烧录或 Renode 仿真](guides/application-workflow.md#烧录或仿真) |
| 使用 MCUboot | [新建双槽工程并验证试启动和回退](guides/mcuboot-workflow.md) · [迁移普通应用](guides/sdk-setup-upgrade.md#迁移到-mcuboot-工程) · [为已有 Bootloader 签名 APP](../packages/mcuboot/README.md) |
| 接手、迁移或分享应用 | [安装锁定的 SDK](guides/sdk-setup-upgrade.md) · [切换本地 SDK](guides/sdk-setup-upgrade.md#使用本地-sdk) · [升级 SDK](guides/sdk-setup-upgrade.md#升级-sdk) · [分享前验证](guides/sdk-setup-upgrade.md#分享应用) |
| 查命令和参数 | [SDK 命令](reference/cli.md#sdk-命令) · [应用命令](reference/cli.md#应用命令) · [固件动作参数](reference/cli.md#固件动作参数) |

## 贡献 SDK

| 改动 | 对应说明 |
| --- | --- |
| 排查跨包问题、调整职责或兼容性 | [从现象定位职责](design/architecture.md#从现象定位职责) · [记录取舍与复议条件](design/architecture.md#记录取舍与复议条件) |
| 判断能力归属、引入或移除组件 | [项目设计原则](design/principles.md) · [组件准入与维护](contributing/package-policy.md) |
| 编写源码、公开接口与注释 | [编码与注释规范](contributing/coding-style.md) · [模板接口](reference/template-api.md) |
| 板卡、模板和生成器 | [新增板卡或模板](../templates/README.md#新增板卡或模板) · [工具与动作](../templates/README.md#工具与动作) · [生成应用 README](../templates/README.md#生成应用-readme) |
| 组件、配置和依赖 | [新增 SDK 组件](contributing/add-sdk-package.md) · [Kconfig 规则](reference/kconfig-rules.md) · [调度器选择](reference/rtos-choice.md) · [Git 源码与补丁](../templates/README.md#git-源码与补丁) |
| 本地回归 | [选择检查](../tools/tests/README.md#选择检查) · [首页快速开始](../tools/tests/README.md#quick-start) · [固件包验收](../tools/tests/README.md#固件包验收) · [实板验收](../tools/tests/manual_board_checks.md) |
| 提交与合并 | [仓库协作规范](../AGENTS.md) · [PR 模板](../.github/pull_request_template.md) · [CI 必需检查](CI.md#必需检查) |

## 设计与参考

- [FLY 架构与演进](design/architecture.md)区分新工程保存的文件与构建时使用的 SDK。[工程装配](../templates/README.md#工程装配)说明配置、链接和打包顺序。
- [SDK 与生成工程演进计划](design/template-evolution.md)按阶段列出模板问题、目标目录、职责边界和验收条件。
- [FreeRTOS queue-set 后端](design/queueset-backend.md)说明 watcher 的生命周期、队列容量及 ISR 通知。
- [Renode 1.17.0 板级平台清单](renode-board-inventory.md)记录该版本的上游模型、芯片与 FLY 接入情况。

## 历史记录

- [首次上手与开发体验需求](design/first-run.md)保留最初的验收设计，当前固件包格式见[打包指南](guides/application-workflow.md#打包固件)。
- [FreeRTOS 首次移植设计](design/freertos-port.md)记录初期 MCXN947 适配及验证。
- [OS 包迁移历史](plans/scheduler-os-merge.md)记录已实施的包目录和调度器配置迁移。
