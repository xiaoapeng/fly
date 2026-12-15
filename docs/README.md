<a name="贡献者文档"></a>

# FLY 文档

从仓库首页的[快速开始](../README.md#快速开始)新建应用或构建已有应用。

<a name="索引"></a>
<a name="结构"></a>

## 应用开发

- [首次上手的环境与排错](guides/first-run-environment.md)按系统和任务列出安装、自检和恢复步骤。
- [配置、构建、打包和运行应用](guides/application-workflow.md)涵盖环境安装、选包、实板烧录和 Renode 仿真。
- [创建带 MCUboot 的应用](guides/mcuboot-workflow.md)涵盖首次烧录、开发密钥、试启动确认、回退和产品接入。
- [使用 MCUboot 签名 APP](../package/mcuboot/README.md)介绍已有 Bootloader 工程的签名、分区布局、离线导出和 OTA 文件复用。
- [SDK 安装与升级](guides/sdk-setup-upgrade.md)涵盖 `fly.lock`、本地 SDK、工程共享和旧板卡迁移。
- [VS Code 构建和调试](guides/vscode-debugging.md)涵盖任务、GDB 和 clangd。
- [命令参考](reference/cli.md)列出 SDK 与应用目录中的命令和参数。
- [板卡与宿主平台](../templates/README.md#板卡与宿主平台)列出可生成的工程目标。

## 贡献 SDK

- [新增板卡或模板](../templates/README.md#新增板卡或模板)说明清单、兼容性、CMake 接入和生成验证。
- [新增 SDK 组件](contributing/add-sdk-package.md)演示注册组件并从独立应用验证它。
- [本地跑回归](../tool/test/README.md)涵盖生成配置、ARM 和宿主构建、SDK 安装、仿真和打包。
- [CI 流程](CI.md)说明 PR 必需检查、夜间构建及分支保护。
- [仓库协作规范](../AGENTS.md)说明代码约定、审阅验证与 PR 交付要求。

## 设计与参考

- [工程模板和板卡](../templates/README.md)说明工程骨架、生成器与模板包的职责。
- [Kconfig 硬性规则](reference/kconfig-rules.md)说明 choice、请求位、默认选项和依赖方向。
- [RTOS 选择](reference/rtos-choice.md)说明调度器选择与组件加载。
- [FreeRTOS queue-set 后端](design/queueset-backend.md)说明 watcher 的生命周期、队列容量及 ISR 通知。
- [Renode 1.17.0 板级平台清单](renode-board-inventory.md)记录该版本的上游模型、芯片与 FLY 接入情况。

## 历史记录

- [FreeRTOS 首次移植设计](design/freertos-port.md)记录初期 MCXN947 适配及验证。
- [OS 包迁移到 scheduler/ 的方案](plans/scheduler-os-merge.md)记录已实施的包目录和调度器配置迁移。
