# FLY

<a name="项目介绍"></a>

FLY 是一套面向单片机的固件构建、打包、烧录和调试工具。它使用 CMake 构建，使用 Kconfig 选择组件，并支持在 Linux、macOS 和 Windows 上交叉编译。项目起初用于维护 [eventhub-os](https://github.com/xiaoapeng/eventhub_os) 的验证示例。

| 你现在的情况 | 从这里开始 |
| --- | --- |
| 没有开发板 | [先跑仿真（推荐）](#快速开始) |
| 有开发板和 J-Link | [使用 J-Link](#使用-j-link) |
| 要验证签名、试启动和回退 | [创建带 MCUboot 的应用](docs/guides/mcuboot-workflow.md) |
| 已经有 FLY 应用 | [构建已有应用](#构建已有应用) |

<a name="使用教程"></a>

## 快速开始

在电脑上用 Renode 仿真 FRDM-MCXN947 Core 0。先运行裸机固件，再改一行 C 代码，观察心跳加快。全程无需开发板、探针或 IDE。

### 准备环境

按你的平台安装 Git、Python 3.8+（含 venv 和 pip）、CMake 3.21+、Ninja 或 Make、完整的 Arm GNU Toolchain（`arm-none-eabi`，含 Newlib Nano）与 Renode 1.17.0。

[Windows 命令提示符](docs/guides/first-run-environment.md#windows) · [macOS](docs/guides/first-run-environment.md#macos) · [Ubuntu](docs/guides/first-run-environment.md#ubuntu)

首次打包会下载 Python 和固件依赖。请联网，在有写入权限的空目录打开终端。每一步成功后再继续。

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

Windows 11（命令提示符，cmd.exe）

```bat
git clone --depth 1 https://github.com/xiaoapeng/fly.git && cd fly
```

```bat
fly.bat new quick-demo --board frdm-mcxn947-core0 --template baremetal-nanosig --pack tool/renode && cd ..\fly-project\quick-demo
```
<!-- /quick-start:create -->

看到 `Created` 和工程路径后，终端应位于 `fly-project/quick-demo`。接下来都在这个目录操作。`fly/` 是 SDK，刚创建的 `fly-project/quick-demo/` 才是要修改的应用。`--pack tool/renode` 为工程选入仿真工具包。

[目录重名或选包错误](docs/guides/first-run-environment.md#creation)

### 第二步　打包并运行

<!-- quick-start:run -->
Linux / macOS

```sh
./build.sh make-img && ./build.sh flash-run --via renode --duration-ms 6000
```

Windows 命令提示符

```bat
build.bat make-img && build.bat flash-run --via renode --duration-ms 6000
```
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

```text
[    0.500000] [ SYS] heartbeat
[    1.000000] [ SYS] heartbeat
[    1.500000] [ SYS] heartbeat
```

比较每轮前两条心跳的时间戳。第一轮 `2.0 − 1.0 = 1.0` 秒，第二轮 `1.0 − 0.5 = 0.5` 秒。间隔减半说明刚才修改的代码已运行。

从应用目录运行 `./build.sh log --via renode`（Windows 用 `build.bat log --via renode`）可回看当前固件最近一次仿真的 RTT 日志。

[修改后仍为 1 秒](docs/guides/first-run-environment.md#old-package) · [应用结构与组件配置](docs/guides/application-workflow.md#配置并构建)

## 使用 J-Link

本例使用支持 J-Link 的 FRDM-MCXN947 Core 0 和 `baremetal`。先准备本机的编译工具、J-Link、探针和板卡。也可在板卡清单中选择其他支持的组合。

[实板环境与连接](docs/guides/first-run-environment.md#jlink) · [板卡列表](templates/README.md#板卡与宿主平台)

从有写入权限的空目录开始。已经克隆 SDK 时，直接在 `fly/` 执行第二行。

```sh
git clone --depth 1 https://github.com/xiaoapeng/fly.git && cd fly
./fly.sh new board-demo --board frdm-mcxn947-core0 --template baremetal --pack tool/jlink && cd ../fly-project/board-demo
```

```bat
git clone --depth 1 https://github.com/xiaoapeng/fly.git && cd fly
fly.bat new board-demo --board frdm-mcxn947-core0 --template baremetal --pack tool/jlink && cd ..\fly-project\board-demo
```

在应用目录运行 `./build.sh make-img` 或 `build.bat make-img`，把固件打包到 `image/`。确认探针、板卡、供电和连接正确后再执行下一条。**这条命令会写入连接的目标板，并复位启动。**

```sh
./build.sh flash-run --via jlink
```

```bat
build.bat flash-run --via jlink
```

用 `./build.sh log --via jlink`（Windows 用 `build.bat log --via jlink`）读取实板实时 RTT。默认示例成功启动时会输出 `boot ok`。

## 使用 MCUboot

新建 FRDM-MCXN947 Core 0 的 `baremetal-nanosig` 或 `freertos-nanosig` 工程时，可加 `--mcuboot` 自动选择 J-Link 并生成 BOOT、签名 APP 和升级示例。用 `make-img` 构建和发布，再用示例验证首次烧录、试启动确认和回退。 [创建和验证步骤](docs/guides/mcuboot-workflow.md)

## 构建已有应用

**升级提示**　当前 SDK 按原样打包 BIN，只接受第 3 版固件清单。已有应用若引用 `factory-data` 或使用第 1、2 版归档，请先[更新工程并重新打包](docs/guides/sdk-setup-upgrade.md#更新固件包声明)。

准备 Git、Python、CMake、构建工具和应用对应的编译器。从已有应用的根目录开始。若本机已有匹配的 SDK，直接执行 `build`。若缺 SDK 且 `fly.lock` 指定了可获取的版本，先运行 `setup`。

Linux / macOS

```sh
./build.sh setup
./build.sh build
./build.sh capabilities
```

Windows 命令提示符

```bat
build.bat setup
build.bat build
build.bat capabilities
```

编译产物位于 `build/cmake/`。`capabilities` 显示工程启用的动作及工具状态。可打包的嵌入式应用运行 `./build.sh make-img`（Windows 用 `build.bat make-img`）后，固件包位于 `image/`。

[解决 SDK 缺失或版本不符](docs/guides/sdk-setup-upgrade.md) · [编译环境](docs/guides/first-run-environment.md)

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
