# FLY

<a name="项目介绍"></a>

**从创建单片机工程到交付工厂烧录包。** FLY 是一套轻量级嵌入式 SDK。用 CMake 管理独立应用，用 Kconfig 选组件，在 Linux、macOS 或 Windows 上编译、调试和发布固件。

[快速开始](#快速开始) · [选择板卡](templates/README.md#板卡与宿主平台) · [创建示例工程](#创建自己的工程) · [构建已有应用](#构建已有应用) · [文档索引](docs/README.md)

![FLY 工作流程示意：创建工程、配置组件、签名打包、研发试烧、交付 J-Link 离线包、工厂烧录和 MCUboot 升级回滚](docs/guides/images/fly-factory.gif)

[![CI](https://github.com/xiaoapeng/fly/actions/workflows/ci.yml/badge.svg)](https://github.com/xiaoapeng/fly/actions/workflows/ci.yml) [![Nightly](https://github.com/xiaoapeng/fly/actions/workflows/nightly.yml/badge.svg)](https://github.com/xiaoapeng/fly/actions/workflows/nightly.yml)

## 为什么选择 FLY

| 你想做什么 | FLY 怎么做 |
| --- | --- |
| 先在电脑上运行固件 | 用 [Renode 仿真](#快速开始)运行 MCU 固件，在终端查看日志。 |
| 在自己的仓库里开发 | 生成独立工程，直接修改 C 和 CMake 文件。`fly.lock` 记录 SDK 版本。 |
| 按需选组件 | 从裸机、裸机 + NanoSig、FreeRTOS + NanoSig 起步，用 `menuconfig` 调整组件。 |
| 在实板上定位问题 | 用 [J-Link 烧录和读取 RTT](#使用-j-link)，用 [VS Code 和 GDB 调试](docs/guides/vscode-debugging.md)。 |
| 把固件交给工厂 | [生成 J-Link 离线包](#交付工厂)，Windows 工位解压后可直接运行烧录脚本，无需安装 FLY。 |
| 验证升级失败后能否恢复 | 用 [MCUboot](#使用-mcuboot) 试运行签名固件，未确认时再次复位，验证能否恢复上一版。 |

<a name="使用教程"></a>

## 快速开始

在电脑上用 Renode 仿真 FRDM-MCXN947 Core 0。先运行裸机固件，再改一行 C 代码，观察心跳加快。全程无需开发板、探针或 IDE。

### 准备环境

按你的平台安装 Git、Python 3.8+（含 venv 和 pip）、CMake 3.21+、Ninja 或 Make、完整的 Arm GNU Toolchain（`arm-none-eabi`，含 Newlib Nano）与 Renode 1.17.0。

[Windows 命令提示符](docs/guides/first-run-environment.md#windows) · [macOS](docs/guides/first-run-environment.md#macos) · [Ubuntu](docs/guides/first-run-environment.md#ubuntu)

首次运行需要联网下载依赖。在有写入权限的空目录打开终端，按顺序执行适合自己平台的命令。

<a name="1-clone项目到本地"></a>
<a name="8-从模板创建独立工程"></a>
<a name="新建应用"></a>

### 第一步　创建能仿真的工程

<!-- quick-start:create -->
Linux / macOS

```sh
git clone --depth 1 https://github.com/xiaoapeng/fly.git && cd fly
```

```sh
./fly.sh new quick-demo --board frdm-mcxn947-core0 --template baremetal-nanosig --pack tool/renode && cd ../fly-project/quick-demo
```

<details>
<summary>Windows 命令提示符</summary>

```bat
git clone --depth 1 https://github.com/xiaoapeng/fly.git && cd fly
```

```bat
fly.bat new quick-demo --board frdm-mcxn947-core0 --template baremetal-nanosig --pack tool/renode && cd ..\fly-project\quick-demo
```

</details>

<!-- /quick-start:create -->

看到 `Created` 和工程路径后，终端应位于 `fly-project/quick-demo`。接下来都在这个目录操作。`fly/` 是 SDK，刚创建的 `fly-project/quick-demo/` 才是要修改的应用。`--pack tool/renode` 为工程选入仿真工具包。

[目录重名或选包错误](docs/guides/first-run-environment.md#creation)

### 第二步　打包并运行

<!-- quick-start:run -->
Linux / macOS

```sh
./build.sh make-img && ./build.sh flash-run --via renode --duration-ms 6000
```

<details>
<summary>Windows 命令提示符</summary>

```bat
build.bat make-img && build.bat flash-run --via renode --duration-ms 6000
```

</details>

<!-- /quick-start:run -->

`make-img` 会自动编译和打包。打包成功后，Renode 运行 6 秒**虚拟时间**并退出，实际等待时间取决于电脑性能。看到连续的 `heartbeat`，相邻时间戳相差约 1 秒，说明示例已启动并在持续运行。

```text
[    1.000000] [ SYS] heartbeat
[    2.000000] [ SYS] heartbeat
[    3.000000] [ SYS] heartbeat
```

[打包失败](docs/guides/first-run-environment.md#packaging) · [仿真无法运行](docs/guides/first-run-environment.md#simulation)

### 第三步　把心跳加快一倍

<!-- quick-start:edit -->
在当前应用目录打开 `app/biz/heartbeat.c`。找到 `heartbeat_period_us`，它的单位是微秒。只改这一行并保存。

```diff
-static const ns_time_us_t heartbeat_period_us = 1000000u;
+static const ns_time_us_t heartbeat_period_us = 500000u;
```
<!-- /quick-start:edit -->

在同一终端**重新执行第二步的整条命令**。单独执行 `flash-run` 会加载上一次成功打包的固件，心跳间隔可能仍是 1 秒。

<details>
<summary>再次打包并运行的命令</summary>

<!-- quick-start:rerun -->
Linux / macOS

```sh
./build.sh make-img && ./build.sh flash-run --via renode --duration-ms 6000
```

Windows 命令提示符

```bat
build.bat make-img && build.bat flash-run --via renode --duration-ms 6000
```

<!-- /quick-start:rerun -->

</details>

```text
[    0.500000] [ SYS] heartbeat
[    1.000000] [ SYS] heartbeat
[    1.500000] [ SYS] heartbeat
```

相邻日志的间隔从 1 秒缩短到 0.5 秒，说明仿真器运行了你刚打包的新固件。

从应用目录运行 `./build.sh log --via renode`（Windows 用 `build.bat log --via renode`）可回看当前固件最近一次仿真的 RTT 日志。

[修改后仍为 1 秒](docs/guides/first-run-environment.md#old-package) · [应用结构与组件配置](docs/guides/application-workflow.md#配置并构建)

## 创建自己的工程

如果还没有 SDK，先执行 `git clone --depth 1 https://github.com/xiaoapeng/fly.git && cd fly`。在 SDK 根目录运行 `./fly.sh new`（Windows 用 `fly.bat new`），在菜单里填写工程路径，选择板卡、应用模板和工具。板卡覆盖 STM32、MCXN947、nRF52840、GD32、Renesas RA 等系列，另有 Linux、macOS 和 Windows 宿主目标。可用模板和工具取决于[具体板卡](templates/README.md#板卡与宿主平台)。

**创建动画中的工程**需要 FRDM-MCXN947 Core 0 对应的 [Arm 工具链和 J-Link 资源](docs/guides/first-run-environment.md#jlink)。要跳过菜单直接创建，请在 `fly/` 下执行以下命令。Windows 命令提示符中把 `./fly.sh` 换成 `fly.bat`。

```sh
./fly.sh new my-device --board frdm-mcxn947-core0 --template freertos-nanosig --pack support/mcuboot-shell --pack tool/jlink
```

`support/mcuboot-shell` 会引入 MCUboot、RTT 控制台和固件升级命令。首次体验可用生成的开发密钥。**妥善备份私钥，不要提交到仓库或交给工厂。** [签名密钥与发布准备](docs/guides/mcuboot-workflow.md)

### 工程结构

打开命令输出的工程路径，默认在 SDK 同级的 `fly-project/my-device/`。先读工程里的 `README.md`，它会按所选板卡、模板和工具列出操作步骤。

```text
my-device/
├── app/                应用源码、APP 目标和版本
├── board/              板级初始化和硬件适配
├── boot/               BOOT 入口、目标和版本
├── docs/               当前工程的开发指引
├── CMakeLists.txt      编译选项、签名和打包
├── defconfig           默认组件配置
├── partitions.json     Flash 分区布局
├── fly.project.json    选包与工具配置
├── fly.lock            SDK 版本
└── fw_send.py          通过 RTT 下发升级固件
```

### 日常开发

在**应用根目录**运行以下命令。以下各节的 `./build.sh` 在 Windows 上均写作 `build.bat`。

| 命令 | 用途 |
| --- | --- |
| `./build.sh doctor` | 检查本机编译环境 |
| `./build.sh menuconfig` | 选择组件，例如动画里的按键组件 `nsbtn` |
| `./build.sh saveconfig` | 将当前配置保存到 `defconfig` |
| `./build.sh build Debug` | 编译调试版本 |
| `./build.sh capabilities` | 查看当前工程能执行的动作和工具状态 |

新增业务模块时，在 `app/biz/` 写代码，在 `app/CMakeLists.txt` 用 `target_sources` 加入源码。[应用源码与组件链接](docs/guides/application-workflow.md#管理应用源码)

## 固件发布

在上面的 `my-device` 工程中运行 `./build.sh make-img`（Windows 用 `build.bat make-img`）。首次构建默认使用 `Release`，之后沿用选定的构建类型。以下为 Release 产物节选，ZIP 文件名省略了工程名、版本、时间等字段。

```text
image/Release/
├── APP.signed.bin       签名后的应用
├── BOOT.bin             引导程序
├── manifest.json        分区、版本和文件摘要
├── symbols/             ELF 和调试符号
├── …_firmware.zip       通用固件包
└── …_jlink.zip          交给工厂的离线烧录包
```

### 使用 J-Link

准备好[实板、探针和 Git LFS 资源](docs/guides/first-run-environment.md#jlink)。先备份板上数据，核对目标板、签名密钥和[分区布局](docs/guides/application-workflow.md#配置固件分区)。首次安装 MCUboot 时，按[首次烧录说明](docs/guides/mcuboot-workflow.md)准备两个槽。

**以下命令会把已打包的固件写入实板并复位。** 在应用根目录执行，随后读取 RTT 日志，核对 APP 版本和启动状态。

```sh
./build.sh flash-run --via jlink
./build.sh log --via jlink
```

只想烧录普通裸机示例时，在 SDK 根目录运行 `./fly.sh new board-demo --board frdm-mcxn947-core0 --template baremetal --pack tool/jlink`。进入新应用目录，执行 `./build.sh make-img` 后再运行上面两条命令，启动日志应出现 `boot ok`。

### 交付工厂

研发试烧通过后，把**同一次打包生成的完整 `…_jlink.zip`** 交给工厂。Windows 工位完整解压，核对目标板并连接 J-Link 探针，双击 `burn.bat` 烧录，查看脚本结果。双击 `log.bat` 可读取 RTT 日志。工厂无需获取应用源码或搭建编译环境。

Linux 和 macOS 工位需安装 SEGGER J-Link 软件，解压后使用 `./burn.sh` 和 `./log.sh`。[离线烧录与排错](docs/guides/application-workflow.md#使用-j-link-离线包)

### 使用 MCUboot

FRDM-MCXN947 Core 0 的三种应用模板都支持 `--mcuboot`，可生成 BOOT 和签名 APP。未指定工具且未使用 `--no-tools` 时默认选择 J-Link。要通过 Shell 下发固件，请使用 NanoSig 模板并选入 `support/mcuboot-shell`。

动画演示的是**已安装 v1 的设备**。用 `fw_send.py` 通过 RTT 将签名的 v2 写入次槽，申请试启动后复位。自检通过并确认，设备保留 v2。若 v2 未确认，再次复位时 BOOT 恢复 v1。直接烧录主槽会跳过试启动。[试启动、确认和回退](docs/guides/mcuboot-workflow.md#试启动确认和回退)

## 构建已有应用

在应用根目录运行 `./build.sh build`（Windows 用 `build.bat build`）。缺少 SDK 时，若 `fly.lock` 指向可获取的提交，先运行 `./build.sh setup` 或 `build.bat setup`。编译产物位于 `build/cmake/`。

[解决 SDK 缺失或版本不符](docs/guides/sdk-setup-upgrade.md) · [迁移旧版固件包声明](docs/guides/sdk-setup-upgrade.md#更新固件包声明)

## AI 辅助开发

用编程代理打开生成的应用目录。工程的 `AGENTS.md` 指向 `docs/c-style.md`，NanoSig 工程还提供 `docs/nanosig.md`。例如，可以让代理在 `quick-demo` 中完成下面的任务。

> 按工程里的开发规范，把心跳周期改成 500 毫秒。重新打包并运行 Renode，用相邻两条日志的时间戳验证修改。

## 文档入口

<!-- 旧版首页的章节链接指向迁移后的指南入口。 -->
- <a name="2-安装-python-3"></a>
  <a name="3安装cmake"></a>
  <a name="windows-安装cmake"></a>
  <a name="linux-安装cmake"></a>
  <a name="mac-os-安装cmake"></a>
  <a name="4-根据项目需要下载交叉编译器"></a>
  <a name="5-根据项目需要下载调试器-jlink"></a>
  <a name="6-准备-renode"></a>
  <a name="7-在应用目录构建打包和烧写"></a>
  <a name="构建前准备只需要执行一次执行后环境变量会存储到-pathenvjson中"></a>
  <a name="配置应用"></a>
  <a name="编译项目"></a>
  <a name="打包"></a>
  <a name="加载并启动固件"></a>
  <a name="配置保存"></a>
  <a name="配置文件加载"></a>
  <a name="9-在独立应用中使用-sdk-源码包"></a>
  [配置、构建、打包和运行应用](docs/guides/application-workflow.md)
- [安装、共享和升级 SDK](docs/guides/sdk-setup-upgrade.md)
- <a name="10-配合vs-code插件使用-插件安装"></a>
  <a name="11-在-vs-code-构建烧录和打包"></a>
  <a name="12-在-vs-code-调试"></a>
  <a name="13-clangd-代码补全"></a>
  [用 VS Code 构建和调试](docs/guides/vscode-debugging.md)
- <a name="命令速查全量"></a>[命令参考](docs/reference/cli.md)
- [贡献 SDK](docs/README.md#贡献-sdk) · [文档索引](docs/README.md)

## 许可与第三方组件

仓库根目录目前未声明统一的开源许可证。芯片支持代码、外部组件和随包工具各有许可条件。向工厂或客户分发前，请核对所用组件和工具的授权范围。
