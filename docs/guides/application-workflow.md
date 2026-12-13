# 创建、构建和运行应用

在 SDK 目录运行 `fly.sh`，在生成的应用根目录运行 `build.sh`。Windows 使用相同子命令的 `fly.bat` 和 `build.bat`。已有应用可以从安装锁定的 SDK 开始。 [SDK 安装与升级](sdk-setup-upgrade.md) · [命令参考](../reference/cli.md)

## 准备环境

新建应用前，先安装 Git、Python 3.8 或更新版本、CMake 3.21 或更新版本，然后克隆 SDK。

```sh
git clone https://github.com/xiaoapeng/fly.git
cd fly
```

将 Python 加入 `PATH`，或用 `FLY_PYTHON` 为启动脚本指定初始解释器。带齐参数的创建命令和 `setup` 只需要 Python 标准库。

首次打开生成菜单或配置、构建应用时，FLY 会在所选 SDK 目录的 `.venv` 中准备 `kconfiglib` 和 `requests`。指向同一个 SDK 目录的多个应用共用这份环境，应用执行 `distclean` 后仍可复用。各自安装 SDK 的应用使用各自的 `.venv`。

SDK 环境创建或安装失败时，如果启动用的 Python 已装齐依赖，FLY 会提示并继续使用它。设置 `FLY_AUTO_SETUP_PY=0` 可跳过自动安装，直接使用已有的 SDK 环境或已装齐依赖的启动解释器。Windows 的生成菜单和 `menuconfig` 还需要在实际使用的环境中安装 `windows-curses`。

Windows 安装 CMake 后，将其加入 `PATH` 并重新打开终端。Debian 和 Ubuntu 可运行 `sudo apt install cmake`，macOS 可运行 `brew install cmake`。安装后用 `cmake --version` 检查版本，并按平台准备 Ninja 或 Make。 [CMake 下载](https://cmake.org/download/)

### 工具链

板卡清单决定芯片和编译器。生成应用的 README 会列出所选工具链。宿主平台目标使用原生编译器，嵌入式目标需要交叉编译器。 [板卡和宿主平台](../../templates/README.md#板卡与宿主平台)

| 架构或芯片 | 编译器前缀 | 下载 |
| --- | --- | --- |
| ARM Cortex-M，包括 MCXN947、STM32 和 GD32 Cortex-M | `arm-none-eabi` | [Arm GNU 工具链](https://developer.arm.com/downloads/-/gnu-rm) |
| CH58x | `riscv32-wch-elf` 或 `riscv-none-elf`（旧版 MounRiver） | [WCH 工具链索引](https://github.com/openwch/board_manager_files/blob/main/package_ch32v_index.json) · [MounRiver 下载](https://www.mounriver.com/download/) |
| GD32VF103 | `riscv-none-embed` | [xPack 工具链](https://github.com/xpack-dev-tools/riscv-none-embed-gcc-xpack/releases/tag/v10.2.0-1.2) |

将工具链的 `bin/` 加入 `PATH`。也可以在应用根目录运行 `./build.sh add_path_env "/path/to/toolchain/bin"`，以同样方式登记调试工具的目录。FLY 将路径记录在 SDK 的 `.PATH.env.json` 中，供后续命令搜索。

### J-Link 实板工具

J-Link 工具包使用的 Windows Commander、配套 DLL 和各平台的 RTT 读取工具位于 SDK 的 `templates/tools/jlink/assets/`，由 Git LFS 管理。macOS 和 Linux 的 Commander 以及各平台的 GDB Server 由本机的 SEGGER 安装提供。在 Windows 开始菜单搜索 J-Link Commander，或在 Linux 终端运行 `JLinkExe`，可以检查本机安装的 Commander 是否可用。 [SEGGER 下载](https://www.segger.com/downloads/jlink/)

![在 Windows 开始菜单搜索 J-Link Commander](../../resource/image0.png)

### Renode 仿真工具

选用 `tool/renode` 时，安装 Renode 1.17.0 并加入 `PATH`，也可运行时传入 `--tool renode=/path/to/renode`。在生成菜单中选择板卡和 APP 后查看可用模型。 [模型限制与仿真验证](../../templates/README.md#renode-验证)

## 从模板创建工程

在 SDK 根目录的终端运行 `./fly.sh new` 打开菜单。默认工程目录是 SDK 同级的 `fly-project/my-app`。**Project path** 接受绝对路径、相对于命令启动目录的路径和 `~`，最后一级目录名决定工程名和固件名。命令行可用 `--output <目录>` 指定路径。

用 `./fly.sh packs --board frdm-mcxn947-core0 --template baremetal-nanosig` 查看这个组合可选的工具包和动作。命令行创建默认选择板卡和 APP，可重复传入 `--pack`。下面同时加入 J-Link 和 Renode，并把 `log` 的默认提供者设为 Renode。

```sh
./fly.sh new sensor-lab --board frdm-mcxn947-core0 --template baremetal-nanosig \
  --pack tool/jlink --pack tool/renode --default log=renode
```

生成的工程是独立 Git 仓库。所选板卡、APP、工具包和动作默认值记录在应用的 `fly.project.json`。 [模板和应用目录](../../templates/README.md)

## 配置并构建

以下命令在应用根目录执行。首次构建会自动加载 `defconfig`。用 `menuconfig` 调整配置后，`saveconfig` 默认写回 `defconfig`，也可指定其他文件名。`loadconfig` 接受绝对或相对路径。

```sh
./build.sh menuconfig
./build.sh saveconfig
./build.sh saveconfig xxconfig
./build.sh loadconfig defconfig
./build.sh build Debug -j 8
```

还可显式选择 `Release` 或 `MinSizeRel`。直接执行 `./build.sh` 或 `./build.sh -j 44` 会沿用上次的构建类型，首次默认使用 `Release`。Windows 示例为 `build.bat build Release -j 8`。

应用根目录的 `CMakeLists.txt` 声明固件、调试和打包目标，`app/CMakeLists.txt` 登记应用源码、头文件目录和可选应用配置。SDK 在 `project()` 启用编译语言前选择工具链。嵌入式工程从 `app/main.c` 启动，业务和中间件分别放在 `app/biz/` 与 `app/mid/`，公开头文件放在 `app/include/biz/` 与 `app/include/mid/`。通过 `#include "board.h"` 调用板级接口，板级头文件位于 `board/include/`，构建配置来自 `board/board.cmake`。

生成的配置位于 `build/config/`。使用应用构建脚本时，嵌入式 ELF 和 BIN 分别位于 `build/cmake/fly_app` 和 `build/cmake/fly_app.bin`。CMake 的默认构建和打包目标会生成缺失的 BIN 和 HEX。手动指定 `fly_app` 时构建的是 ELF 链接目标，单独生成 BIN 和 HEX 可以构建 `fly_app_images`。

### 直接运行 CMake

安装 SDK 和工具链后，可从应用根目录直接构建。首次配置自动生成 Kconfig 输出。Windows 使用 MinGW-w64 和 Ninja 时，首次配置加 `-G Ninja`。

```sh
cmake -S . -B build/cmake -DCMAKE_BUILD_TYPE=Debug
cmake --build build/cmake
```

## 打包固件

构建完成后运行 `./build.sh make_img`。通用固件目录和 ZIP 位于 `image/<target>/<build-type>/`，每次发布的目录名为 `<artifact-id>`，内含 `manifest.json`、最终 BIN、ELF 和分离的调试文件。相同目标和构建类型下的 `CURRENT.json` 指向最近发布的包。输入和归档校验一致时复用已有包，归档缺失或损坏时重新打包。

`./build.sh distclean` 清理 `build/`，固件包仍可通过 `--artifact /path/to/manifest.json` 使用。选用 J-Link 时，运行 `./build.sh make_img --via jlink` 生成含 J-Link 脚本和 SDK 二进制资源的离线 ZIP，也可加 `--artifact` 导出指定归档。直接通过 CMake 构建的应用可以构建 `default_make_img` 目标打包。

### 配置固件分区

应用根目录通过 `fly_add_firmware_image()` 声明固件包。对本工程编译的固件，使用 `FIRMWARE_TARGETS`，每项写为 `NAME:VERSION:ADDRESS:CAPACITY:CMAKE_TARGET`。在定义每个可执行目标的 `CMakeLists.txt` 中调用 `fly_add_target_bin(<目标>)`。打包目标会自动建立构建依赖，并从该目标获取 BIN、ELF 和 `.debug`。

例如，工程已有 `bootloader` 可执行目标和匹配的链接布局。先在它的定义目录调用 `fly_add_target_bin(bootloader)`，再在应用根目录的打包声明中列出 APP 和 BOOT。`BOOT_FLASH_ADDRESS` 和 `BOOT_FLASH_SIZE` 取自工程的分区布局。

```cmake
fly_add_firmware_image(default
    IMAGE_NAME "${FLY_FIRMWARE_NAME}"
    BOARD_ID "${FLY_BOARD_ID}" CHIP "${FLY_BOARD_CHIP}" CORE_ID "${FLY_BOARD_CORE_ID}"
    BOARD_MANIFEST "${FLY_BOARD_MANIFEST}"
    FIRMWARE_TARGETS
        "APP:${FLY_FIRMWARE_VERSION}:${FLY_FLASH_ADDRESS}:${FLY_FLASH_SIZE}:${FLY_PACK_TARGET}"
        "BOOT:1.2.3:${BOOT_FLASH_ADDRESS}:${BOOT_FLASH_SIZE}:bootloader"
)
```

预编译的外部 BIN 使用 `FIRMWARE_LIST`，每项写为 `NAME:VERSION:ADDRESS:CAPACITY:BIN`。路径可以是绝对路径。相对路径以打包声明所在的 CMake 构建目录为基准，应用根目录声明时通常是 `build/cmake/`。可用 `EXTERNAL_SYMBOLS BOOT <ELF 路径> <调试文件路径>` 为外部 BOOT 分区提供配套符号。若 ELF 没有 `.gnu_debuglink`，可用 `-` 代替调试文件路径。两种分区可放进同一个包。现有 `FIRMWARE_LIST` 配合 `SYMBOLS`、`DEPENDS` 的声明仍可使用。

地址和容量支持十进制或十六进制。分区须符合板卡存储布局，彼此不得重叠，起始地址须按 8 字节对齐。打包器校验带填充和尾部的最终 BIN 容量、CRC 及配套 ELF 的加载地址。若调整 APP 起始地址，同时更新应用链接脚本和板卡的 `FLY_FLASH_ADDRESS`、`FLY_FLASH_SIZE`。工具包通过 `pack.json` 注册各自的导出动作。

## 烧录或仿真

应用需选用相应的 J-Link 或 Renode 工具包并生成固件包。用 `capabilities` 查看当前工程的包、动作和工具就绪状态，自动化可加 `--json`。也可用 `flash-run --list`、`log --list` 或 `debug --list` 单独查询。在只有一个提供者的情况下可省略 `--via`。有多个提供者时，运行命令时用 `--via` 选一个，或创建应用时指定默认值。生成菜单中的初始值为 **Automatic**，命令行创建时可用 `--default ACTION=PROVIDER` 指定。

```sh
./build.sh capabilities
./build.sh flash-run --list
./build.sh flash-run --via jlink
./build.sh flash-run --via renode
./build.sh flash-run --via renode --duration-ms 6000
```

两种方式共用同一个包。J-Link 烧录实板，复位并启动。Renode 将最终 BIN 加载到仿真 Flash，实时输出 RTT，并将日志保存在 `image/logs/renode/`。按 `Ctrl+C` 结束仿真，或用 `--duration-ms` 在指定虚拟时间后结束，取值范围为 1 至 60000 毫秒。

在另一个终端运行 `./build.sh log --via renode` 可跟随实时日志，仿真结束后也可用它回看保存的日志。日志终端里的 `Ctrl+C` 只结束查看。如果为 `log` 设置了 Renode 默认提供者，可以直接运行 `./build.sh log`。

### 检查启动日志

三个嵌入式模板默认启用 `CONFIG_FACTORY_DATA_SUPPORTED`。当项目选用了 RTT 日志工具包时，启动日志会显示固件名、版本、分区和地址、镜像和尾部长度、CRC32、Git 版本和时间。找不到有效尾部时输出 `Firmware info unavailable`，然后继续启动。

| FRDM-MCXN947 Core 0 模板 | 启动验收信号 |
| --- | --- |
| `baremetal` | 板级初始化后 RTT 输出 `boot ok` |
| `baremetal-nanosig` | 裸机事件循环每秒在 RTT 通道 0 输出 `heartbeat` |
| `freertos-nanosig` | FreeRTOS 应用任务每秒在 RTT 通道 0 输出 `heartbeat` |

参见 [nanosig 应用运行时](../../templates/README.md#nanosig-应用运行时)和 [VS Code 调试](vscode-debugging.md)。

## 使用 SDK 依赖

Git 依赖在首次构建时解析到完整提交。构建后，用 `./build.sh package_update -l` 查看实际使用的提交与源码目录。若依赖选择的是分支或标签，执行 `./build.sh package_update <依赖名>` 可刷新当前应用的选择。用完整提交可以固定依赖版本。

FLY 为 EventHub、ehshell、ehip、ehip-tools 和 argparse 固定了默认提交。更新 SDK 时可以获得新版默认依赖。

应用补丁可放在 `patches/<依赖名>/<完整提交>/`，例如 `patches/nanosig/<完整提交>/010-local.patch`。同一目录下的补丁按文件名顺序应用。不同补丁集在 SDK 的 `dl/` 中有各自的缓存目录，使用相同 SDK 的应用可以复用缓存。 [补丁和 Git 缓存](../../templates/README.md#git-源码与补丁)
