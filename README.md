# FLY

<a name="项目介绍"></a>

FLY 是一套面向单片机的固件构建、打包、烧录和调试工具。它使用 CMake 构建，使用 Kconfig 选择组件，并支持在 Linux、macOS 和 Windows 上交叉编译。项目起初用于维护 [eventhub-os](https://github.com/xiaoapeng/eventhub_os) 的验证示例。

<a name="使用教程"></a>

## 快速开始

<a name="1-clone项目到本地"></a>
<a name="8-从模板创建独立工程"></a>

### 新建应用

本例使用 FRDM-MCXN947 Core 0 和 `baremetal-nanosig` 模板。先安装 Git、Python 3.8 或更新版本、CMake 3.21 或更新版本以及 Ninja 或 Make，并将 `arm-none-eabi` 工具链加入 PATH。 [环境安装](docs/guides/application-workflow.md#准备环境)

```sh
git clone https://github.com/xiaoapeng/fly.git
cd fly
./fly.sh new sensor-node --board frdm-mcxn947-core0 --template baremetal-nanosig
cd ../fly-project/sensor-node
./build.sh build Debug
./build.sh make_img
```

Windows 在 SDK 目录运行 `fly.bat new`，进入应用目录后运行 `build.bat build Debug` 和 `build.bat make_img`。首次构建加载应用的 `defconfig`，打包产物保存在应用的 `image/`。

直接运行 `./fly.sh new` 可通过菜单选择板卡、模板与工具包。需要烧录、调试或仿真时，可在生成时加入 J-Link 或 Renode。 [选包与工程路径](docs/guides/application-workflow.md#从模板创建工程) · [板卡列表](templates/README.md#板卡与宿主平台)

### 构建已有应用

安装 Git、Python 3.8 或更新版本、CMake 3.21 或更新版本、Ninja 或 Make，以及应用所需的工具链。克隆应用后，从应用根目录执行以下命令。`setup` 根据应用的 `fly.lock` 安装 SDK。

```sh
./build.sh setup
./build.sh build Debug
```

Windows 使用 `build.bat setup` 和 `build.bat build Debug`。如果应用用了本地 SDK 路径，或提示版本与锁文件不一致，参见 [SDK 安装与升级](docs/guides/sdk-setup-upgrade.md)。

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
