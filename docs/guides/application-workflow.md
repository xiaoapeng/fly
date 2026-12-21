# 创建、构建和运行应用

在 SDK 目录运行 `fly.sh`，在生成的应用根目录运行 `build.sh`。Windows 使用相同子命令的 `fly.bat` 和 `build.bat`。已有应用可以从安装锁定的 SDK 开始。 [SDK 安装与升级](sdk-setup-upgrade.md) · [命令参考](../reference/cli.md)

## 准备环境

新建应用前，先安装 Git、Python 3.8 或更新版本、CMake 3.21 或更新版本，然后克隆 SDK。

```sh
git clone https://github.com/xiaoapeng/fly.git
cd fly
```

将 Python 加入 `PATH`，或用 `FLY_PYTHON` 为启动脚本指定初始解释器。带齐参数创建普通应用和运行 `setup` 时，Python 只需标准库。生成 [MCUboot 工程](mcuboot-workflow.md#创建工程并准备开发密钥)还需 imgtool 2.5.0，默认可自动安装。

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

![在 Windows 开始菜单搜索 J-Link Commander](../../resources/image0.png)

### Renode 仿真工具

选用 `tool/renode` 时，安装 Renode 1.17.0 并加入 `PATH`，也可运行时传入 `--tool renode=/path/to/renode`。在生成菜单中选择板卡和 APP 后查看可用模型。 [模型限制与仿真验证](../../templates/README.md#renode-验证)

## 从模板创建工程

在 SDK 根目录的终端运行 `./fly.sh new` 打开菜单。默认工程目录是 SDK 同级的 `fly-project/my-app`。**Project path** 接受绝对路径、相对于命令启动目录的路径和 `~`，最后一级目录名决定工程名和固件名。命令行可用 `--output <目录>` 指定路径。

在 **Features** 和 **Tools** 中，带复选框的条目可以手动选择，`required by` 表示已由其他选项自动引入，`unavailable with` 表示与当前选择不兼容。当前板卡或 APP 不支持的选项不显示。例如，选中 **MCUboot update demo** 会自动带上 MCUboot 和 J-Link，仍可同时勾选 Renode。多个工具提供同一动作时，可在菜单中指定默认工具，或运行时用 `--via` 选择。在同一次菜单操作中取消演示功能，可恢复之前的手动选择。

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

在生成工程根目录的 `CMakeLists.txt` 中修改 `PROJECT_FLAGS_DEBUG`、`PROJECT_FLAGS_RELEASE` 或 `PROJECT_FLAGS_MINSIZEREL`，再构建对应类型即可。MCU 和宿主工程共用这三组默认参数，分别为 `-O0 -g`、`-O3 -g -DNDEBUG`、`-Os -g -DNDEBUG`。它们同时作用于 C、C++ 和汇编。已通过 [CMake 单独指定的语言参数](#直接运行-cmake)优先，清除该覆盖值后恢复工程默认值。

根目录的 `PROJECT_WARNING_OPTIONS` 统一配置应用、板卡和 SDK 自研源码的警告，第三方源码沿用各自的设置。修改后在 `build/cmake/compile_commands.json` 对比业务源码和第三方库的编译命令。

链接时优化（LTO）默认在 Debug 和 Release 关闭，在 MinSizeRel 对 APP、BOOT 和组件开启。要关闭它，把根 `CMakeLists.txt` 中的 `CMAKE_INTERPROCEDURAL_OPTIMIZATION_MINSIZEREL` 设为 `OFF`。也可以配置时传入 `-DCMAKE_INTERPROCEDURAL_OPTIMIZATION_MINSIZEREL=OFF`，缓存值优先。MCUboot 的 `image_validate.c` 单独禁用 LTO，以保留板卡通过链接器接入的镜像校验。

Flash 容量不会改变优化等级。如果链接报告 `FLASH overflowed`，根据超出的字节数决定是否裁剪功能、调整布局或显式运行 `./build.sh build MinSizeRel`。例如，STM32F103C6 的 32 KiB Flash 可能放不下 Debug 或 Release 的 FreeRTOS + NanoSig 示例。

### 管理应用源码

在 `app/biz/` 新建 `sensor.c`，在 `app/CMakeLists.txt` 已有的 `target_sources` 列表里添加一行 `"biz/sensor.c"`。运行 `./build.sh build`（Windows 用 `build.bat build`），在 `build/cmake/compile_commands.json` 中确认出现该文件。移除这行并重建后，即使源码仍在磁盘上，也不会再编译。删除心跳示例时一起移除清单里的 `"biz/heartbeat.c"`。新建工程时选中的确认、日志和控制台实现承担相应功能，修改时保留需要的行为。

如果要把传感器实现编成独立静态库，可在 `app/CMakeLists.txt` 使用下面的写法，并从原有源码清单移除同一文件。链接 APP 时沿用 `PRIVATE` 关键字。

```cmake
add_library(sensor STATIC biz/sensor.c)
target_link_libraries(fly_app PRIVATE sensor)
```

根目录负责工程参数、子目录、签名和打包。`app/CMakeLists.txt` 创建可执行目标，并用 `fly_configure_application(fly_app)` 选定命令行和 IDE 使用的主应用。给目标改名时，同步修改应用目录中的目标引用和根目录的签名、打包声明。重新构建后，检查 `build/cmake/actions.json` 的 `target` 和 `elf_path`，以及 VS Code 调试配置。分区名仍然是 `APP`。

仅修改可执行文件名时，可在 `app/CMakeLists.txt` 中设置 `set_target_properties(fly_app PROPERTIES OUTPUT_NAME "sensor-$<CONFIG>" SUFFIX ".elf")`。例如 Release 构建会生成 `sensor-Release.elf`，独立符号文件仍按目标名生成 `fly_app.debug`。CMake 在生成阶段将实际路径写入 `actions.json`。构建主目标时会根据新索引刷新 VS Code 调试配置。只运行了 `cmake -S` 时，可执行 `./build.sh vscode Release` 立即刷新默认构建目录的调试配置。

默认的 `fly::board` 提供板级实现、启动文件、链接脚本和已选择的板级日志输出。`fly::packages` 链接 Kconfig 已启用的组件。若仅需其中几项，用具体组件替换 `fly::packages`。例如在启用了这些组件的 FreeRTOS + NanoSig 工程中使用下面的声明。

```cmake
target_link_libraries(fly_app PRIVATE
    fly::board
    fly::freertos
    fly::nanosig
    fly::rtt
    fly::nsshell
)
```

组件会传递必要的依赖。需要 MCUboot Shell 的 `fw` 命令时，还应保留 `fly::mcuboot-shell`。[组件注册和链接规则](../contributing/add-sdk-package.md)

SDK 在 `project()` 启用编译语言前选择工具链。嵌入式工程从 `app/main.c` 启动，业务和中间件分别放在 `app/biz/` 与 `app/mid/`，应用公开头文件放在 `app/include/`。

板级构建配置来自 `board/board.cmake`。按需从 `board/include/board/` 引入[板级接口](../reference/template-api.md#应用可调用的接口)，例如用 `#include <board/board.h>` 调用 `board_init()`，用 `#include <board/log.h>` 调用 `board_log_write_str()`。

生成的配置位于 `build/config/`。使用应用构建脚本时，嵌入式 ELF 和 BIN 分别位于 `build/cmake/fly_app` 和 `build/cmake/fly_app.bin`。CMake 的默认构建和打包目标会生成缺失的 BIN 和 HEX。使用 Unix Makefiles 或 Ninja 时，如果缺少配套的 `fly_app.debug`，重新构建或打包会重新链接 ELF 并提取调试信息。

手动指定 `fly_app` 只构建 ELF 链接目标。使用 Makefile 生成器时，重新链接成功后会清除旧的 BIN 和 HEX，避免同一秒内的两次构建误用旧镜像。需要 BIN 和 HEX 时，请构建 `fly_app_images` 或运行默认构建。

### 直接运行 CMake

安装 SDK 和工具链后，可从应用根目录直接构建。首次配置自动生成 Kconfig 输出。Windows 使用 MinGW-w64 和 Ninja 时，首次配置加 `-G Ninja`。

```sh
cmake -S . -B build/cmake -DCMAKE_BUILD_TYPE=Debug
cmake --build build/cmake
```

要给 Release 的 C 源码指定优化等级，可以在同一目录执行以下命令。它会替换整组 Release C 参数，因此示例同时保留调试信息和发布构建的 `NDEBUG`。C++ 和汇编各有自己的 CMake 参数。

```sh
cmake -S . -B build/cmake -DCMAKE_BUILD_TYPE=Release "-DCMAKE_C_FLAGS_RELEASE=-O1 -g -DNDEBUG" -DCMAKE_EXPORT_COMPILE_COMMANDS=ON
cmake --build build/cmake
```

在 `build/cmake/compile_commands.json` 核对各源文件实际使用的参数。通用 `CFLAGS` 只在首次配置时初始化全局参数，后面的构建类型参数仍可能覆盖它。用 `cmake -S . -B build/cmake -U CMAKE_C_FLAGS_RELEASE` 恢复该项默认值。

## 打包固件

在应用根目录运行 `./build.sh make-img` 即可构建并打包模板预设的 `default` 固件包。发布其他包时，把包名作为位置参数传入，例如 `./build.sh make-img app-release`。Windows 使用 `build.bat` 和相同的参数。

普通 MCU 工程在 `app/CMakeLists.txt` 中设置 `fly_target_partition(fly_app APP VERSION "0.1.0")` 的版本，默认值为 `0.1.0`。修改三段数字后重新执行 `make-img`，核对清单中的 APP 版本。带 MCUboot 的工程见[签名 APP 和 BOOT 版本](mcuboot-workflow.md#同一次发布的交付方式)。

FLY 原样归档每个分区的 BIN，包括供应商提供的文件。打包、导出和加载都使用相同的字节。固件名、分区版本、Git 提交和打包时间保存在 `manifest.json` 中。每个分区的 `bin` 记录文件路径、字节数和 SHA-256，可用来核对交付文件。

要从模板创建能升级的双槽应用，请参阅 [创建带 MCUboot 的应用](mcuboot-workflow.md)。已有 MCUboot 的工程可以[显式签名 APP](../../packages/mcuboot/README.md)。先声明签名目标，再用 `FIRMWARE_TARGETS "APP:0x10000:signed_app"` 引用它。这里的 `0x10000` 是示例槽起始地址，ELF 加载地址还要加上镜像头长度。版本与槽容量由签名目标提供。开发、生产和 OTA 均可直接使用归档里的 `APP.signed.bin`。重新导出签名归档时需要 imgtool 2.5.0 验签，无须私钥。普通工程无须配置签名工具。

默认包位于 `image/<构建类型>/`，其他包位于 `image/<构建类型>/<包名>/`。打开对应目录即可找到当前发布的 BIN、`manifest.json` 和同级的通用及离线 ZIP。`symbols/` 按分区保存配对的 ELF 和调试文件，例如 `APP.elf` 与 `APP.debug`。

重新发布同一包会更新当前文件，保留历史 ZIP。要固定某次发布，请将对应的通用 ZIP 解压到独立目录，用 `--artifact` 指向解压后的 `manifest.json`。仅复制当前清单无法保留其引用的文件。输入和归档校验一致时复用已有包，缺失或损坏的 ZIP 可从校验通过的当前文件重建。

应用只选择了 J-Link 或同时选择 J-Link 和 Renode 时，`./build.sh make-img` 同时生成通用 ZIP 和 J-Link 离线 ZIP。Renode 提供仿真动作。只需要通用包时可用 `./build.sh make-img --no-export`，需要明确选择时用 `./build.sh make-img --via jlink`。对于多个导出工具，生成应用时可以用 `--default export=jlink` 设定默认值。直接构建 CMake 的 `default_make_img` 生成通用包。

`./build.sh distclean` 清理 `build/` 后，已发布的固件包仍可用 `make-img --artifact /path/to/manifest.json` 校验。追加 `--via jlink` 从这份归档导出离线 ZIP。当前 SDK 只接受 `schema_version` 为 `3` 的归档。遇到旧版清单时，请[更新工程并重新打包](sdk-setup-upgrade.md#更新固件包声明)。

### ZIP 文件名

文件名依次包含固件名、构建类型、自定义包名（省略 `default`）、按名称排序的分区及版本、本地时间、工件 ID 前 8 位和打包方式。模板默认固件名与工程名相同。若应用显式设置了 `IMAGE_NAME`，文件名使用该值。离线脚本或工具变化导致重名时，延长工件 ID 并附加导出内容 ID。

```text
quick-demo_Release_APP-v1.2.3_20261221-100004_499fe714_firmware.zip
quick-demo_Release_APP-v1.2.3_20261221-100004_499fe714_jlink.zip
quick-demo_Release_app-only_APP-v1.0.0+0_20261221-100008_bfe2419a_firmware.zip
```

时间字段 `YYYYMMDD-HHMMSS` 取自首次生成通用包时写入 `manifest.json` 的 UTC 时间 `created_at`，按导出机器的本地时区显示。缓存命中或离线重导出时沿用原时间。同一秒生成的不同内容由工件 ID 区分。跨时区传递时请按清单中的 ID 核对归档。

文件名最多 200 个 ASCII 字符，含 `.zip`。超长字段按剩余空间保留前缀和摘要，空间不足时仅保留摘要。例如，发布包名 `production-release-with-remote-telemetry` 缩短为 `production-release-eb475945`。名称冲突时会延长 ID。Windows 下若项目根目录本身很长，可把工程放到更短的路径。

发布时，文件系统需要支持硬链接或排他重命名。若当前目录不支持，请把工程放到支持其中一种操作的本地文件系统后重试。

交互终端会分别显示本次通用 ZIP 和离线导出的实际文件名与绝对路径。解压通用 ZIP 后，可用 `--artifact` 指向其中的 `manifest.json`。完整工件 ID 保存在清单和命令的 JSON 响应中。 [CLI 参考](../reference/cli.md#固件动作参数)

### 使用 J-Link 离线包

解压完整的离线 ZIP。Windows 双击 `burn.bat` 烧录，或双击 `log.bat` 查看 RTT。烧录成功后结果停留约 10 秒，失败会停留并保留工具的报错。日志结束时会显示保存路径并等待确认。自动化可加 `--nowait` 跳过停留。Commander 返回非零时，脚本保留它的退出码。Linux/macOS 用 `./burn.sh` 和 `./log.sh`，需要本机安装 SEGGER J-Link 软件。可用 `JLINK_EXE` 指定 Linux/macOS 烧录工具的位置。Windows 使用随包的 Commander 和 DLL。收包方可直接使用解压后的离线文件，无须安装 FLY。

烧录请使用 `burn.bat` 或 `burn.sh`。启动器先核对 `download.jlink` 的 SHA-256，防止命令缺失。请保留原文件和换行格式。若提示校验失败，请重新解压完整的新离线 ZIP。旧工程升级时先[同步 J-Link 提供者](sdk-setup-upgrade.md#同步-j-link-离线导出)再导出。

离线启动器与工程内的 `flash-run --via jlink` 均使用 Commander 的 [LoadFile 编程与校验](https://kb.segger.com/J-Link_Commander#LoadFile)，出错即停。执行完所有分区、复位和启动命令后，Commander 会在本次临时目录创建日志。仅当日志非空且工具返回 0 时，FLY 才报告成功。新导出的 `download.jlink` 由离线启动器读取，再生成本次烧录命令。

若看到 `verification not confirmed` 或烧录中断，设备可能已部分写入。即使 Commander 显示 `Script processing completed.`，也请先核对设备和固件，检查探针连接、目标供电与临时目录写入权限，再重新执行完整烧录。要确认业务程序已运行，请查看 RTT 启动日志。

日志实时显示并追加到解压目录的 `log.txt`。每次启动日志都会写入会话时间。地址取自这份归档的 ELF 或配套调试文件，历史包再导出时也沿用其对应符号。只有一个不同地址时会自动使用，并显示对应分区。多个地址时会列出分区、版本和地址。用 `log.bat --partition APP` 或 `./log.sh --partition APP` 选择分区，或用 `--scan` 让 RTT 工具扫描。没有可用地址时直接走扫描。RTT 读取器即时保存完整日志行，结束时追加已显示但尚未换行的末段。按 Ctrl+C 结束会话。读取故障和日志落盘故障会给出诊断并返回非零状态。

### 配置应用存储分区

在新生成的 FRDM-MCXN947 Core 0 应用中编辑根目录的 `partitions.json`，运行 `./build.sh partitions`（Windows 用 `build.bat partitions`）查看结果，无须编译或连接板卡。板卡创建工程时只复制一次模板。之后以应用文件为准。普通工程默认只有 `"storage": []`。例如要在尾部划出参数区和日志区，可改为以下内容。

```json
{
  "storage": [
    {"name": "params", "size": "64K"},
    {"name": "logs", "size": "128K"}
  ]
}
```

普通工程只用 `storage`，其余空间给 APP。启用 MCUboot 时，将上例的 `storage` 数组填入工程，保留原有的 `boot` 和 `slot`，它们决定[双槽布局](mcuboot-workflow.md#配置分区大小)。容量可用正整数字节或以 `K`、`M` 结尾的整数，分别按 1024 和 1048576 换算。每个分区的起止位置都要落在实际擦除边界上。FRDM 的擦除单位为 8 KiB。

顶层字段顺序不影响布局。MCUboot 的 offset 布局固定按 BOOT、主槽、交换扇区、次槽排列。工具按 `storage` 数组顺序从 Flash 末尾向低地址分配，第一项紧贴末尾。没有存储区时填 `[]`。上例的 `params` 从 `0x1F0000` 开始，`logs` 从 `0x1D0000` 开始。名称以英文字母开头，可含数字和下划线，转大写后不能重名或与接口常量冲突。`reserved` 作为分区名也可读写。存储区不参与固件打包，构建不会初始化其内容。发布新包时，自定义镜像和命中缓存的镜像也会按声明容量检查与存储区的重叠。历史归档按自身清单校验，烧录前需对照设备当前分区。

**已有设备请先备份数据。** 新分区追加在列表末尾可保持现有分区地址。调整数组顺序或容量可能改变已有分区地址，工具不会搬迁数据，即使槽大小没变，签名校验也不会识别数据布局变化。先比较旧版和新版的分区表，再安排数据迁移。

保存后执行 `./build.sh make-img`。只要 `storage` 非空，应用就可以通过 [`<board/flash.h>`](../reference/template-api.md#应用存储接口) 使用分区标识。例如以下函数读取参数区开头的数据。

```c
#include <board/flash.h>

static board_flash_result_t read_params(void *data, uint32_t size)
{
    return board_flash_read(BOARD_FLASH_PARAMS, 0, data, size);
}
```

### 配置固件分区

普通 MCU 工程在根 `CMakeLists.txt` 中按目标名发布 APP。`TARGETS` 从目标读取分区信息。应用的构建子目录使用 `.app`，这样可执行文件可以命名为 `app`。宿主工程只需第一行，无需发布固件。MCUboot 工程使用[同一签名目标生成两种包](mcuboot-workflow.md#查看启动与发布目标)。

```cmake
add_subdirectory(app .app)
fly_add_firmware_image(default TARGETS fly_app)
```

每次调用 `fly_add_firmware_image()` 声明一份可独立发布的固件包。包名请避开 `symbols`、`manifest.json`、以点结尾的名称及 `.bin`、`.zip` 后缀，防止与默认包文件冲突。一个包可以包含多个分区。`IMAGE_NAME` 和 `CHIP` 默认取 `FLY_FIRMWARE_NAME` 和 `FLY_BOARD_CHIP`。

| 名称 | 示例 | 用途 |
| --- | --- | --- |
| 包名 | `boot-release` | `fly_add_firmware_image()` 的第一个参数。用于 `make-img boot-release`、CMake 目标 `boot-release_make_img` 和发布目录 `image/<构建类型>/boot-release/`。 |
| `IMAGE_NAME` | `${FLY_FIRMWARE_NAME}` | 用于清单和 ZIP 文件名的固件名称。多个包可以共用这个名称。 |
| 分区名和版本 | `BOOT`、`1.2.3` | 分区记录的前两个字段。清单将示例版本记为 `v1.2.3`。 |
| 分区起始地址和容量 | `${BOOT_FLASH_ADDRESS}`、`${BOOT_FLASH_SIZE}` | 分区记录的第三、四个字段。容量按字节计，BIN 大小可以等于分区容量。 |
| CMake 可执行目标 | `bootloader` 或 `fly_app` | `FIRMWARE_TARGETS` 记录的第五个字段。打包时从该目标获取 BIN、ELF 和 `.debug`，并自动安排构建依赖。 |

`TARGETS` 适用于已提供分区名、地址、版本和容量的目标。自建目标可通过 `FIRMWARE_TARGETS` 显式传入这些信息，格式为 `NAME:VERSION:ADDRESS:CAPACITY:CMAKE_TARGET`。`fly_configure_application(fly_app)` 已注册主应用的 BIN。新增可执行目标时，在定义目标的同一个 `CMakeLists.txt` 中注册一次。例如，在 `boot/CMakeLists.txt` 定义并配置 `bootloader` 后添加下面一行，再在应用根目录的打包声明前加入 `add_subdirectory(boot)`。

```cmake
fly_add_target_bin(bootloader)
```

普通 MCU 工程从下面三个示例中选一个，替换 `fly_add_firmware_image(default TARGETS fly_app)`。先按实际分区布局在根目录设置 `BOOT_FLASH_ADDRESS` 和 `BOOT_FLASH_SIZE`，并让 Bootloader 的链接地址与 `BOOT_FLASH_ADDRESS` 一致。使用工程内目标的前两个方案还需要上面的 `bootloader` 注册。

| 发布方式 | 命令 | 产物位置 |
| --- | --- | --- |
| APP 和 BOOT 同包 | `./build.sh make-img` | `image/<构建类型>/` 下的一份 ZIP |
| APP 和 BOOT 独立发布 | `./build.sh make-img app-release`、`./build.sh make-img boot-release` | `image/<构建类型>/app-release/` 和 `image/<构建类型>/boot-release/` 各有归档和 `manifest.json` |
| 内建 APP 加外部 BOOT 同包 | `./build.sh make-img` | `image/<构建类型>/` 下的一份 ZIP，包含两个分区 |

#### 同包发布 APP 和 BOOT

```cmake
fly_add_firmware_image(default
    TARGETS fly_app
    FIRMWARE_TARGETS
        "BOOT:1.2.3:${BOOT_FLASH_ADDRESS}:${BOOT_FLASH_SIZE}:bootloader"
)
```

#### 独立发布 APP 和 BOOT

每个包各声明一个分区。两个命令分别构建对应分区，并更新各自的当前指针。此方案只注册两个命名包，执行 `make-img` 时请选其一。

```cmake
fly_add_firmware_image(app-release TARGETS fly_app)
fly_add_firmware_image(boot-release
    FIRMWARE_TARGETS
        "BOOT:1.2.3:${BOOT_FLASH_ADDRESS}:${BOOT_FLASH_SIZE}:bootloader"
)
```

```sh
./build.sh make-img app-release
./build.sh make-img boot-release
```

#### 同包发布内建 APP 和外部 BOOT

将预编译的原始 BOOT BIN 放在应用根目录的 `vendor/bootloader.bin`。`FIRMWARE_LIST` 用于外部 BIN，每项写为 `NAME:VERSION:ADDRESS:CAPACITY:BIN`。示例用 `${CMAKE_CURRENT_SOURCE_DIR}` 指向源码树中的文件。若直接写相对路径，CMake 以打包声明所在的构建目录为基准，应用根目录声明时通常是 `build/cmake/`。

```cmake
fly_add_firmware_image(default
    TARGETS fly_app
    FIRMWARE_LIST
        "BOOT:1.2.3:${BOOT_FLASH_ADDRESS}:${BOOT_FLASH_SIZE}:${CMAKE_CURRENT_SOURCE_DIR}/vendor/bootloader.bin"
)
```

此处 BOOT 只随包提供 BIN，无法用归档定位 BOOT 源码行。可用 `EXTERNAL_SYMBOLS BOOT <ELF 路径> <调试文件路径>` 为外部 BOOT 分区提供配套符号。若 ELF 没有 `.gnu_debuglink`，可用 `-` 代替调试文件路径。现有 `FIRMWARE_LIST` 配合 `SYMBOLS`、`DEPENDS` 的声明仍可使用。

地址和容量支持十进制或十六进制。同一包内的分区名称须唯一，地址范围不得重叠。打包器核对 BIN 大小与分区容量，校验文件摘要。有配套 ELF 时，还会核对加载地址和 BIN 内容，检查调试文件是否匹配。

按实际设备或仿真模型的存储布局和对齐要求选择分区地址。若调整 APP 起始地址，同时更新应用链接脚本和板卡的 `FLY_FLASH_ADDRESS`、`FLY_FLASH_SIZE`。工具包通过 `pack.json` 注册各自的导出动作。

### 附带自定义 OTA 文件

要把服务器要求的 OTA 文件放进通用固件包，在工程根 `CMakeLists.txt` 的 `fly_add_mcuboot_image(app_signed ...)` 后替换原来的两条打包声明。示例使用应用自己的 `tools/ota.py`，给签名镜像的副本增加 8 字节包头。

```cmake
# 服务器 OTA 格式。两个发布包共用一份签名后的副本。
function(app_add_ota_package signed_target output)
    get_target_property(signed_bin "${signed_target}" FLY_FIRMWARE_BIN_FILE)
    add_custom_target(ota_package
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tools/ota.py"
                "${signed_bin}" "${output}"
        BYPRODUCTS "${output}"
        VERBATIM)
    add_dependencies(ota_package "${signed_target}")
endfunction()

set(OTA_FILE "${CMAKE_CURRENT_BINARY_DIR}/firmware.ota")
app_add_ota_package(app_signed "${OTA_FILE}")

# 工厂包和 OTA 升级包
fly_add_firmware_image(default TARGETS fly_boot app_signed
    FILES "${OTA_FILE}" DEPENDS ota_package)
fly_add_firmware_image(app-only TARGETS app_signed
    FILES "${OTA_FILE}" DEPENDS ota_package)
```

`tools/ota.py` 内容如下。

```python
"""给上传服务器的副本添加 8 字节包头，保留 MCUboot 签名镜像原文。"""
from pathlib import Path
import sys

HEADER = bytes.fromhex("AA AA AA AA BB BB BB BB")

if __name__ == "__main__":
    signed, output = map(Path, sys.argv[1:])
    output.write_bytes(HEADER + signed.read_bytes())
```

运行 `./build.sh make-img --build-type MinSizeRel` 后，检查 `image/MinSizeRel/firmware.ota` 和通用 ZIP 根目录中的同名文件。跳过前 8 字节后，内容应与 `APP.signed.bin` 完全相同。运行 `./build.sh make-img app-only --build-type MinSizeRel --no-export` 可单独生成升级包。

`FILES` 接受多个非空文件，相对路径以当前 CMake 源码目录为准。生成文件建议传构建目录的绝对路径，用 `DEPENDS` 指定生成目标。附件只保留文件名，请避开同名文件、分区 BIN、`manifest.json`、`symbols` 和同级包目录。取消声明后会清理上次发布的未修改副本，历史 ZIP 保留。

通用清单的 `files` 记录文件名、大小和 SHA-256。附件参与包完整性校验，不占用分区，烧录和仿真只使用 `partitions`。J-Link 离线包省略附件，包内清单按实际内容计算 ID，ZIP 名和导出回执仍指向来源包。服务器协议由应用维护，只有需要新的可烧录区域时才增加分区。

## 烧录或仿真

应用需选用相应的 J-Link 或 Renode 工具包并生成固件包。用 `capabilities` 查看当前工程的包、动作和工具就绪状态，自动化可加 `--json`。也可用 `flash-run --list`、`log --list` 或 `debug --list` 单独查询。在只有一个提供者的情况下可省略 `--via`。有多个提供者时，运行命令时用 `--via` 选一个，或创建应用时指定默认值。生成菜单中的初始值为 **Automatic**，命令行创建时可用 `--default ACTION=PROVIDER` 指定。

```sh
./build.sh capabilities
./build.sh flash-run --list
./build.sh flash-run --via jlink
./build.sh flash-run --via renode
./build.sh flash-run --via renode --duration-ms 6000
```

两种方式共用同一个包。J-Link 烧录实板，复位并启动。Renode 按清单地址将最终 BIN 加载到仿真内存，实时输出 RTT，并将日志保存在 `image/logs/renode/`。按 `Ctrl+C` 结束仿真，或用 `--duration-ms` 在指定虚拟时间后结束，取值范围为 1 至 60000 毫秒。

在另一个终端运行 `./build.sh log --via renode` 可跟随实时日志，仿真结束后也可用它回看保存的日志。日志终端里的 `Ctrl+C` 只结束查看。如果为 `log` 设置了 Renode 默认提供者，可以直接运行 `./build.sh log`。

### 检查启动日志

选用带 RTT 日志的工具包后，按模板检查以下启动信号。需要核对所选固件的版本、分区和地址时，查看本次归档的 `manifest.json`。

启用 RTT 后，可在应用目录运行 `./build.sh menuconfig`，进入 **Target Packages → SEGGER RTT** 配置上下行通道数和 0 号通道的缓冲区大小。默认上下行各 1 个通道，0 号通道的上行缓冲区为 1024 字节，下行为 16 字节。额外通道的缓冲区由应用提供，并通过 SEGGER RTT 接口注册。

| FRDM-MCXN947 Core 0 模板 | 启动验收信号 |
| --- | --- |
| `baremetal` | 板级初始化后 RTT 输出 `boot ok` |
| `baremetal-nanosig` | 裸机事件循环每秒在 RTT 通道 0 输出 `heartbeat` |
| `freertos-nanosig` | FreeRTOS 应用任务每秒在 RTT 通道 0 输出 `heartbeat` |

参见 [nanosig 模块生命周期](../../templates/README.md#nanosig-模块生命周期)和 [VS Code 调试](vscode-debugging.md)。

## 使用 SDK 依赖

Git 依赖在首次构建时解析到完整提交。构建后，用 `./build.sh package_update -l` 查看实际使用的提交与源码目录。若依赖选择的是分支或标签，执行 `./build.sh package_update <依赖名>` 可刷新当前应用的选择。用完整提交可以固定依赖版本。

在应用目录运行 `./build.sh package_mirror -l` 查看镜像。FLY 用 SDK 的 [resources/git.mirror-source.json](../../resources/git.mirror-source.json) 初始化应用的 `build/.git.mirror-source.json`。`distclean` 清理该目录后，镜像选择也会重置。

应用补丁可放在 `patches/<依赖名>/<完整提交>/`，例如 `patches/nanosig/<完整提交>/010-local.patch`。同一目录下的补丁按文件名顺序应用。不同补丁集在 SDK 的 `dl/` 中有各自的缓存目录，使用相同 SDK 的应用可以复用缓存。 [补丁和 Git 缓存](../../templates/README.md#git-源码与补丁)
