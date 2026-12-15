# 首次上手的环境与排错

按本机平台准备编译环境。只编译时完成工具链自检即可。要在电脑上运行固件，再装 [Renode](#renode)。已有板卡和探针时，按 [J-Link](#jlink) 路径准备。以下命令适用于首页的 FRDM-MCXN947 Core 0 示例，其他工程按板卡选择编译器。 [快速开始](../../README.md#快速开始) · [其他工具链](application-workflow.md#工具链)

<a name="windows"></a>

## Windows 11 x64 · 命令提示符与 Ninja

1. 安装用于克隆仓库的 Git、用于启动 FLY 的 Python 3.8+（包含 pip 和 venv），以及生成构建文件的 CMake 3.21+。安装时选中把程序加入 PATH。 [Git](https://git-scm.com/install/windows) · [Python](https://www.python.org/downloads/windows/) · [CMake](https://cmake.org/download/)
2. 解压 x64 Ninja，把包含程序的目录加入 PATH。安装或解压完整的 Windows arm-none-eabi 工具链，把其 bin 目录加入 PATH。 [Ninja](https://github.com/ninja-build/ninja/releases) · [Arm GNU Toolchain](https://developer.arm.com/downloads/-/arm-gnu-toolchain-downloads)
3. 打开新的命令提示符。以下命令应成功，Python 至少为 3.8，CMake 至少为 3.21，pip 显示版本，venv 显示帮助。缺哪个命令就回到相应安装步骤，再重开终端。

~~~bat
git --version
python --version
python -m pip --version
python -m venv --help
cmake --version
ninja --version
~~~

继续做[工具链自检](#arm-check)。按场景再检查 [Windows Renode](#renode-windows) 或 [Windows J-Link](#jlink-windows)。

<a name="macos"></a>

## macOS 26 Apple Silicon · zsh 与 Make

1. 运行 `xcode-select --install` 安装 Xcode Command Line Tools，获取用于克隆的 Git 和执行构建的 Make。已安装时可直接验证。
2. 安装 Python 3.8+ 和 CMake 3.21+，把可执行文件加入 PATH。若 CMake 应用位于 /Applications，当前终端可执行 `export PATH="/Applications/CMake.app/Contents/bin:$PATH"`。 [Python macOS 安装程序](https://www.python.org/downloads/macos/) · [CMake macOS 安装包](https://cmake.org/download/)
3. 下载完整 Arm 工具链的 darwin-arm64-arm-none-eabi 版本。把安装或解压后的 bin 目录放到 PATH 前面。 [Arm GNU Toolchain](https://developer.arm.com/downloads/-/arm-gnu-toolchain-downloads)
4. 在 zsh 核对下列程序。各项都应成功，Python 至少为 3.8，CMake 至少为 3.21。此组合使用 CMake 的 Unix Makefiles。

~~~sh
git --version
python3 --version
python3 -m pip --version
python3 -m venv --help
cmake --version
make --version
~~~

继续做[工具链自检](#arm-check)。按场景再检查 [macOS Renode](#renode-macos) 或 [macOS J-Link](#jlink-macos)。程序无法执行时核对安装位置与 Apple Silicon 版本。

<a name="ubuntu"></a>

## Ubuntu 24.04 LTS x64 · Bash 与 Make

用系统包安装 Git、Python（含 venv 和 pip）、CMake、Make 以及 ARM 工具链。Git 用于克隆，Python 启动 FLY，CMake 配置工程，Make 执行构建，Newlib 为目标固件提供 C 库。 [Ubuntu 的 Newlib 包](https://packages.ubuntu.com/noble/libnewlib-arm-none-eabi)

~~~sh
sudo apt update
sudo apt install git python3 python3-venv python3-pip cmake make gcc-arm-none-eabi binutils-arm-none-eabi libnewlib-arm-none-eabi
git --version
python3 --version
python3 -m pip --version
python3 -m venv --help
cmake --version
make --version
~~~

各项检查应显示版本或帮助。Python 至少为 3.8，CMake 至少为 3.21。此组合使用 CMake 的 Unix Makefiles。安装失败时先恢复 apt 软件源，再重试。

继续做[工具链自检](#arm-check)。按场景再检查 [Ubuntu Renode](#renode-ubuntu) 或 [Ubuntu J-Link](#jlink-ubuntu)。

<a name="arm-check"></a>

## 工具链自检

在一个临时目录新建 `arm-check.c`，写入以下内容。它会编译三个目标头文件，按 FRDM 的 Cortex-M33、硬浮点 ABI 和 Newlib Nano 配置链接，并在链接时使用 C 库函数。

~~~c
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

static uint8_t message[16];
static const char *volatile input = "42";

int main(void)
{
    strcpy((char *)message, input);
    return atoi((char *)message);
}
~~~

Linux / macOS

~~~sh
command -v arm-none-eabi-gcc &&
arm-none-eabi-gcc --version &&
arm-none-eabi-gcc -mcpu=cortex-m33 -mthumb -mfpu=fpv5-sp-d16 -mfloat-abi=hard -c arm-check.c -o arm-check.o &&
arm-none-eabi-gcc -mcpu=cortex-m33 -mthumb -mfpu=fpv5-sp-d16 -mfloat-abi=hard --specs=nano.specs --specs=nosys.specs arm-check.o -o arm-check.elf &&
arm-none-eabi-size arm-check.elf
~~~

Windows 命令提示符

~~~bat
where arm-none-eabi-gcc && arm-none-eabi-gcc --version && arm-none-eabi-gcc -mcpu=cortex-m33 -mthumb -mfpu=fpv5-sp-d16 -mfloat-abi=hard -c arm-check.c -o arm-check.o && arm-none-eabi-gcc -mcpu=cortex-m33 -mthumb -mfpu=fpv5-sp-d16 -mfloat-abi=hard --specs=nano.specs --specs=nosys.specs arm-check.o -o arm-check.elf && arm-none-eabi-size arm-check.elf
~~~

第一项说明 PATH 会选哪个编译器（Windows 的 where 可能列出多个，排首位的优先）。全部成功后会显示新生成的 arm-check.elf 各部分大小。nosys 的系统调用桩可能触发链接警告，以链接退出码和是否生成 ELF 为准。找不到 GCC、编译时缺头文件、链接时缺 nano.specs 或目标库是不同的故障，见[编译器排查](#compiler)。如果以前通过 FLY 登记了工具路径，应用构建时还应核对 SDK 的 .PATH.env.json 和已有的 CMakeCache.txt。

<a name="renode"></a>

## Renode 仿真

按平台下载 [Renode 1.17.0](https://github.com/renode/renode/releases/tag/v1.17.0)。版本检查应显示 Renode v1.17.0。

<a name="renode-windows"></a>

- **Windows x64**。运行 renode-1.17.0.setup.exe，将包含 Renode.exe 的安装目录加入 PATH，在新的命令提示符运行 `where Renode.exe` 和 `Renode.exe --version`。

<a name="renode-macos"></a>

- **macOS Apple Silicon**。打开 renode-1.17.0.osx-arm64-portable.dmg，将 Renode.app 拷入应用程序目录。若安装到 /Applications，执行 `/Applications/Renode.app/Contents/MacOS/renode --version`。FLY 也会在用户的 ~/Applications 查找 Renode。

<a name="renode-ubuntu"></a>

- **Ubuntu x64**。下载 renode-1.17.0.linux-portable.tar.gz。在下载目录运行以下命令，解压到用户目录，为当前终端设置 PATH 并检查版本。

  ~~~sh
  mkdir -p "$HOME/.local/renode-1.17.0"
  tar -xzf renode-1.17.0.linux-portable.tar.gz -C "$HOME/.local/renode-1.17.0" --strip-components=1
  export PATH="$HOME/.local/renode-1.17.0:$PATH"
  renode --version
  ~~~

版本检查通过后，在首页创建命令中加 `--pack tool/renode`。进入应用目录，运行 `./build.sh flash-run --list`（Windows 用 `build.bat flash-run --list`）。列表应显示 Renode 且工具就绪。程序找不到或模型缺失时按[仿真排错](#simulation)恢复。

<a name="jlink"></a>

## J-Link 实板

在 SDK 根目录运行 `./fly.sh packs --board <板卡ID> --template <模板ID>`（Windows 用 `fly.bat packs` 和相同参数），确认目标组合列出 `tool/jlink`。准备兼容探针和 USB 线，按板卡手册检查调试接口、连线和供电。Commander 负责写入与复位，RTT 工具跟踪实板日志，GDB Server 用于调试。只做编译时无须安装这些程序。

先装本机的 [SEGGER J-Link Software and Documentation Pack](https://www.segger.com/downloads/jlink/)，再按平台核对。

<a name="jlink-windows"></a>

- **Windows x64**。运行 x64 安装程序，从开始菜单打开 J-Link Commander。看到 Commander 提示符后输入 exit。需要调试时，将含 JLinkGDBServerCL.exe 的 SEGGER 安装目录加入 PATH，并用 `where JLinkGDBServerCL.exe` 确认。

<a name="jlink-macos"></a>

- **macOS Apple Silicon**。用 arm64 或通用安装包，将 SEGGER 安装目录（通常位于 /Applications/SEGGER/ 下）加入 PATH。运行 JLinkExe，看到提示符后输入 exit。需要调试时用 `command -v JLinkGDBServerCLExe` 核对。

<a name="jlink-ubuntu"></a>

- **Ubuntu x64**。安装 amd64 DEB 包，或解压 x86-64 TGZ 并将其安装目录加入 PATH。运行 JLinkExe，看到提示符后输入 exit。需要调试时用 `command -v JLinkGDBServerCLExe` 核对。

Commander 可在未连接目标板时检查程序能否启动。Windows Commander 和 DLL，以及各平台的 RTT 读取工具，也由 SDK 随附并通过 Git LFS 下载。安装 [Git LFS](https://git-lfs.com/) 后，在 SDK 根目录运行 `git lfs install --local` 和 `git lfs pull`。成功后 templates/tools/jlink/assets/ 内的随附程序是完整文件。缺少资源时先核对 LFS，再回到[实板创建步骤](../../README.md#使用-j-link)。应用的 flash-run --list 和 log --list 应显示 J-Link 的工具就绪状态，连接须另行检查。

## 首次下载的依赖

带齐参数创建普通应用和运行 `setup` 时，先准备 Git 和 Python 标准库即可。首次配置、构建或打开菜单会在 SDK 的 `.venv` 准备 Python 依赖，首次构建还会把芯片和组件源码缓存到 SDK 的 `dl/`。使用同一 SDK 的应用共用这些目录。[选择 Python 或关闭自动安装](application-workflow.md#准备环境) · [MCUboot 签名工具](mcuboot-workflow.md#创建工程并准备开发密钥)

在 SDK 目录运行 `./fly.sh new`（Windows 用 `fly.bat new`）或在应用运行 `./build.sh menuconfig`（Windows 用 `build.bat menuconfig`）可打开菜单。Windows 须在实际使用的 Python 环境装 windows-curses，例如已有 SDK 环境时在 SDK 根目录执行 `.venv\Scripts\python.exe -m pip install windows-curses`。菜单出现后可退出。全参数创建无需 curses。

## 按报错恢复

<a name="creation"></a>

### 创建或选包

- **a path already exists**。原目录会保留，带 && cd 的命令仍停在 SDK 目录。若目录确实是本次示例，进入应用运行 `./build.sh flash-run --list` 或 `build.bat flash-run --list` 核对，继续第二步。否则返回 SDK 目录，将创建命令 new 后及 cd 路径中的 quick-demo 一起换成空闲名称，例如 quick-demo-2。之后都在新应用目录操作。
- **PROVIDER_NOT_FOUND**。在应用根目录运行 `./build.sh flash-run --list` 或 `build.bat flash-run --list`。缺 renode 时保留旧工程，返回 SDK 目录，换个名字带 `--pack tool/renode` 重新创建。旧源码需要自行迁移。
- **AMBIGUOUS_PROVIDER 或列表出现多个运行工具**。从第二步继续，保留 `--via renode` 明确选择。日志动作的默认工具与运行方式独立。

<a name="packaging"></a>

### 打包失败

查看 make_img 的第一处错误。修复后重新执行首页第二步的整条命令。只执行 flash-run 可能使用原来的包。

- **pip 报找不到 kconfiglib 或无匹配发行包**。保留第一次警告和最后一条错误。若上方有 TLS、证书、代理或连接重试，检查当前解释器的包源、代理和 CA 证书，先恢复访问。若已确认包源可达且无法匹配，核对源是否含该包以及 Python 版本。可用 `python3 -m pip config list`（Windows 用 `python -m pip config list`）确认 pip 配置，再用同一解释器看版本。修复后在同一工程重试，保留已有 SDK 和构建文件。分享日志前遮盖凭据。
- **提示模型 .repl 或工具包文件缺失**。在应用根目录核对提示的相对路径。先保存现有修改，用同版应用仓库或匹配 SDK 新生成的例子恢复文件。复查 `./build.sh flash-run --list` 或 `build.bat flash-run --list`，再重试失败的配置、打包或运行步骤。模型随工程提供，重装 Renode 不会补回模型文件。

<a name="sdk"></a>

### 已有应用的 SDK

- **找不到 SDK**。在应用根目录核查 FLY_ROOT、fly/、.fly-root。若 fly.lock 记录了可获取的远端和完整提交，执行 `./build.sh setup` 或 `build.bat setup`。若无法获取，向维护者索取匹配的 SDK 或有效锁文件。SDK 就绪后在原应用中重试构建。
- **SDK 提交与 fly.lock 不匹配**。对照错误中的实际路径、所需提交和实际提交，保留当前改动。将路径指向符合锁定值的工作树，或移开不匹配的手工 SDK 并安装锁定版本。随后重新构建。 [SDK 路径顺序、安装与升级](sdk-setup-upgrade.md#使用本地-sdk)

<a name="compiler"></a>

### 工具链与构建缓存

- **GCC 版本能显示，编译却缺标准头文件或链接缺标准库**。按[自检](#arm-check)确认失败阶段。编译缺 stdint.h、stdlib.h、string.h 时核对目标头文件。链接缺 nano.specs、Newlib Nano 库，或链接器提示 VFP 寄存器参数不兼容时，安装含 FRDM 硬浮点库的完整发行包。检查 PATH 和 SDK 的 .PATH.env.json 排序，SDK 已登记的目录按文件顺序排在终端 PATH 之前。保留文件备份后，将旧条目移出或把正确的 bin 路径放在首位。重新自检，再重试打包。
- **更换编译器后仍使用旧路径**。查看应用 build/cmake/CMakeCache.txt 的 CMAKE_C_COMPILER。先纠正 SDK 已登记目录和 PATH 的次序。distclean 会删除整个 build/ 及其中的配置，image/ 会保留。有自定义配置时，先在应用根目录选一个空闲文件名（例如 saved-config），确认保存成功且文件在 build/ 之外，再清理并恢复。默认示例可直接清理后重新打包。

  Linux / macOS

  ~~~sh
  ./build.sh saveconfig saved-config && test -f saved-config && ./build.sh distclean && ./build.sh loadconfig saved-config
  ~~~

  Windows 命令提示符

  ~~~bat
  build.bat saveconfig saved-config && dir /a:-d saved-config && build.bat distclean && build.bat loadconfig saved-config
  ~~~

  核对恢复的配置，再执行 make_img 并确认新的 CMAKE_C_COMPILER 路径。

<a name="simulation"></a>

### 仿真程序无法运行

- **TOOL_MISSING，列表中有 Renode**。核对 [Renode 安装](#renode)及可执行文件路径。已打包时只需重试仿真，可临时指定程序。将下方路径换成实际安装路径。模型缺失时按[打包排错](#packaging)恢复工程文件。

  ~~~sh
  ./build.sh flash-run --via renode --duration-ms 6000 --tool "renode=/实际路径/renode"
  ~~~

  ~~~bat
  build.bat flash-run --via renode --duration-ms 6000 --tool "renode=C:\实际路径\Renode.exe"
  ~~~

<a name="old-package"></a>

### 修改后仍输出每秒一次心跳

- **改完后心跳仍为 1 秒**。核对当前应用目录，确认已将 `app/biz/heartbeat.c` 中的 `heartbeat_period_us` 改为 `500000u` 并保存。只运行 `flash-run` 会继续使用上次成功的包。在同一应用中重复首页第二步的**整条命令**，确认 `make_img` 成功，再检查新一轮相邻心跳是否相隔约 0.5 秒。 [返回快速开始](../../README.md#快速开始)
