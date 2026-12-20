# FLY 项目回归检查

`check_standalone_projects.py` 通过公开的生成器和应用启动脚本，在临时目录中验证独立工程。除另有说明外，以下命令从 SDK 根目录运行。

## 选择检查

仅改文档时，按[文档验证要求](../../AGENTS.md#验证改动)选择检查。

准备 Git 和 Python 3.8+。运行矩阵的解释器需要装有 `kconfiglib` 和 `requests`。已有 SDK 虚拟环境时，可把命令中的 `python3` 换成 `.venv/bin/python`（Windows 用 `.\.venv\Scripts\python.exe`）。构建还需 CMake 3.21+、Ninja 或 Make 及对应工具链。

改代码或配置时，先检查生成配置，再按改动选择构建或运行检查。配置、ARM 和宿主矩阵按板卡汇总 `checked` 和 `skipped`。逐项确认目标组合有 `PASS`，遇到 `SKIP` 时核对跳过原因。

```sh
python3 tools/tests/check_standalone_projects.py --matrix config
```

下表参数传给 `python3 tools/tests/check_standalone_projects.py`。

| 参数 | 覆盖 | 额外要求 |
| --- | --- | --- |
| `--matrix config` | 校验生成配置、架构与调度器，验证必需配置的冲突处理，以及包清单发现和工具菜单的默认提供者规则 | 无 |
| `--matrix arm` | 构建 ARM 板卡与 APP 的兼容组合，并对三个 FRDM-MCXN947 模板执行完整检查 | `arm-none-eabi` 工具链，包括 binutils 和 newlib |
| `--matrix host` | 检查当前宿主平台的 `doctor`，编译链接最小工程，验证启动日志和退出状态，再修改 `app/main.c` 并增量构建，确认输出随之改变 | Linux 用原生 GCC，macOS 用 Apple Clang，Windows 用 MinGW-w64 GCC |
| `--matrix renode` | 核对编译生成的 BIN 与归档字节、SHA-256，在真实 Renode 进程中验证 RTT 启动日志和连续心跳，并验证两个 FRDM nanosig 模板的初始化失败回滚和仅移除清单条目后的增量重建 | ARM 工具链和 Renode 1.17.0，可用 `--renode /path/to/renode` 指定可执行文件 |
| 无参数 | 检查 SDK 锁定安装，并行验证三个 FRDM-MCXN947 模板的生成、CMake 入口、编译、VS Code 配置和固件包 | ARM 工具链 |
| `--sdk-setup-only` | 验证独立 Git 工程的 SDK 安装、版本更新和应用启动脚本 | 无 |
| `--image-links-only` | 验证固件包目录的符号链接或 Windows 目录联接 | 无 |

在有 ARM 工具链的环境运行 `python3 tools/tests/check_compile_options.py`，核对 STM32F103x6 与 FRDM-MCXN947 的 Debug、Release、MinSizeRel 的优化等级、调试信息、断言宏、LTO 和显式覆盖选项。该检查读取编译数据库，不依赖链接成功。核对 `PROJECT_WARNING_OPTIONS` 更改和清空后，业务和板卡源码随设置变化，NanoSig 和 FreeRTOS 内核保留各自的警告设置。

ARM 和 Renode 矩阵先按请求的构建类型执行。仅当 STM32F103x6 的 FreeRTOS + NanoSig 示例在 Debug 或 Release 出现单独的 Flash 容量错误时，报告超限字节数，再独立验证 MinSizeRel。后者通过只代表 MinSizeRel 可用。用户工程的构建命令不会自动重试。

专项脚本见[首页快速开始](#quick-start)、[MCUboot 发布包](#mcuboot-生成构建和发布包)、[双槽升级与恢复](#mcuboot-双槽升级与中断恢复仿真)、[单槽启动](#mcuboot-单槽启动与双分区-rtt)和 [CH582 RV32](#ch582-rv32)。

### 复现 CI 作业

**宿主失败排查**　`--matrix host` 分开报告环境诊断、编译链接和启动结果。`doctor` 失败后仍尝试构建，构建失败时跳过启动。任一阶段失败都会使矩阵失败。CMake 版本探测输出包含耗时，排查超时时请对照日志中的实际路径和 CI 后续启动耗时。

**PR**　`kconfig` 用 `--matrix config` 检查全部兼容组合。复现 `arm-build` 时先跑[单元测试](#单元测试与实板验证)，再运行不带参数的脚本检查 FRDM 三个模板。Linux 和 Windows 分别运行 `--matrix host`。macOS 开发机可用同一命令本地验证。每个 PR 还会单独运行[首页快速开始](#quick-start)。

```sh
python3 tools/tests/check_standalone_projects.py
python3 tools/tests/check_standalone_projects.py --matrix host
```

**手动和夜间**　脚本默认使用 Debug 构建。完整 `ci.yml` 使用 ARM Debug 矩阵，`nightly.yml` 还并行运行 ARM Release 矩阵。两者都用 `--startup-only-licensed` 跳过需人工确认许可的厂商归档，仍检查启动代码和模板。高风险改动可在合并前[手动验证分支](../../docs/CI.md#手动与夜间检查)，同时覆盖 macOS 宿主构建、MCUboot、RV32 和平台专项。

```sh
python3 tools/tests/check_standalone_projects.py --matrix arm --startup-only-licensed
python3 tools/tests/check_standalone_projects.py --matrix arm --build-type Release --startup-only-licensed
```

**本地仿真**　验证所有已登记的 Renode 组合时，可用相同的许可设置运行完整仿真矩阵。

```sh
python3 tools/tests/check_standalone_projects.py --matrix renode --build-type Release --startup-only-licensed
python3 tools/tests/check_standalone_projects.py --matrix renode --build-type MinSizeRel --startup-only-licensed
```

### 模板与配置验收

- **兼容性**　回归脚本和生成器共用包解析器，根据架构清单选择 ISA 和宿主平台。每块参测板卡至少要有一个兼容的 APP。依赖缺失、依赖环、未知能力名和文件冲突会中止矩阵。[新增板卡或模板](../../templates/README.md#新增板卡或模板)
- **默认配置**　每个兼容组合的 `loadconfig defconfig` 无警告，生效的架构、CPU 配置和模板必需项符合清单。另用独立测试包验证新清单能被发现。
- **配置冲突**　FRDM-MCXN947 模板和测试包覆盖菜单、配置导入和必需项冲突。检查拒绝原因、原配置和生成文件，见 [Kconfig 规则 R6](../../docs/reference/kconfig-rules.md#r6-新增应用配置)。ARM 回归还检查直接运行 CMake 和增量构建时能拦截冲突，恢复有效配置后能重建。
- **板级接口**　[清单测试](test_template_packs.py)核对 MCU 工程的 `<board/board.h>`、`<board/log.h>`、`board/reset.c` 和 `board/log.c` 由 `support/board-api` 唯一提供。带时基的板卡从 `support/cortex-m-timebase` 引入时基文件。宿主工程不引入这两个包。
- **日志和时基**　[板级测试](test_board_api.py)用宿主 C 编译器验证空后端返回 0、短写透传实际字节数且不重试。无参数检查和 ARM 矩阵都会核对 FRDM-MCXN947 三个模板的 ELF 符号，确认普通裸机和裸机 NanoSig 编译时基库、FreeRTOS 仅使用内核节拍，并在同一裸机构建目录关闭再开启 RTT，逐次核对日志后端。Renode 矩阵在 STM32F103C6 普通裸机中调用时间接口，读到首个毫秒后才报告启动成功。

## 固件包验收

改打包或布局时，对照[普通 MCU 与自定义分区](../../docs/guides/application-workflow.md#配置固件分区)和 [MCUboot 发布目标](../../docs/guides/mcuboot-workflow.md#查看启动与发布目标)，在新生成的应用中运行 `./build.sh make-img <包名>`。有 `default` 包时可省略包名。按本次输出定位 `manifest.json`，逐项检查第 3 版清单的 `partitions`。

1. **地址与容量**　将 `address`、`capacity` 与[分区声明](../../docs/guides/application-workflow.md#配置固件分区)及链接布局核对。分区互不重叠，`bin.size` 不超过容量。MCUboot 签名 APP 的 ELF 加载地址等于槽起始地址加镜像头长度。
2. **归档字节**　普通 MCU 的 `default` 只含 `fly_app`。MCUboot 的 `default` 包含 `fly_boot` 和 `app_signed`，`app-only` 只含 `app_signed`。按 `bin.path` 读取文件，实测长度和 SHA-256 应分别等于 `bin.size` 和 `bin.sha256`。普通分区逐字节对比构建生成的 BIN 或外部原件，签名 APP 对比签名工具的输出。
3. **发布文件**　核对 ZIP 中的 BIN 和配套符号与归档一致。用 `./build.sh make-img --artifact <清单路径>` 复验该归档。涉及 MCUboot 时，继续检查[签名与无私钥导出](#mcuboot-生成构建和发布包)。

<a name="quick-start"></a>

## 首页快速开始冒烟

脚本直接读取[首页](../../README.md#快速开始)中以 `quick-start:` 开头的四组标记（`create`、`run`、`edit` 和 `rerun`）内的内容，以及[工具链自检](../../docs/guides/first-run-environment.md#工具链自检)中的 C 和 shell 代码块。改示例后，可先在 SDK 根目录运行 `python3 -m unittest discover -s tools/tests -p 'test_quick_start.py'` 检查首页步骤的解析。

完整验证需要 Make、[编译工具和 Renode 1.17.0](../../docs/guides/first-run-environment.md)。在空工作目录中将待测提交检出为 `fly/`，保持工作树干净，确保没有 `.venv`、`dl/`、`.PATH.env.json`、`.git.mirror-source.json` 或与 `fly/` 同级的 `fly-project/quick-demo/`。在 **`fly/` 的上一级目录**执行下列命令，macOS 使用 zsh 时追加 `--shell zsh`。

~~~sh
python3 fly/tools/tests/check_quick_start.py --sdk fly --expected-sha "$(git -C fly rev-parse HEAD)" --evidence quick-start-evidence
~~~

脚本按同版首页创建 FRDM-MCXN947 Core 0 的 `quick-demo`，执行两次打包与 6000 毫秒仿真，轮次之间只修改心跳间隔。每轮核对编译生成的 BIN、归档和 Renode 内存读回的长度及 SHA-256。查看证据目录的 `report.json` 和两轮 `result.json`。失败时按报告中的阶段定位对应日志，第一轮证据仍会保留。退出码 0 表示通过，1 表示行为失败，2 表示环境未验证。 [PR 作业](../../docs/CI.md#首页快速开始)

## MCUboot 生成、构建和发布包

准备完整的 `arm-none-eabi` 工具链、CMake、Make 或 Ninja 以及 Git LFS。从 SDK 根目录运行以下命令。`imgtool` 单独安装固定的官方 2.5.0，SDK 的 Python 环境继续按常规方式准备。

```sh
git lfs pull
tools=$(mktemp -d)
python3 -m venv "$tools/imgtool"
"$tools/imgtool/bin/python" -m pip install imgtool==2.5.0
python3 tools/tests/check_mcuboot_project.py --imgtool "$tools/imgtool/bin/imgtool"
```

检查通过公开命令生成 FRDM-MCXN947 Core 0 的三种应用并执行 ARM 编译。纯裸机使用 `--mcuboot --no-tools`，确认 BOOT 和 APP 不含 RTT，APP 保留试启动确认函数。两种 nanosig 工程默认使用 J-Link。核对 `default` 工厂包自动导出的 J-Link ZIP、BOOT 和签名 APP，并与 `app-only` 包中同一次发布的签名 APP 对比。检查镜像版本、签名和归档内容，再移走私钥并删除旧离线 ZIP，从指定历史归档重新导出。测试使用临时开发密钥，CI 保留命令输出，不上传测试密钥或测试工程。

验证 SDK 装配逻辑升级时，在已安装构建依赖的 Python 环境中复用上面的 imgtool，执行以下命令。

```sh
python3 tools/tests/check_sdk_assembly_upgrade.py --imgtool "$tools/imgtool/bin/imgtool"
```

脚本用本地 Git 仓库模拟两版 SDK。从干净克隆恢复开发密钥，用 SDK A 构建自定义裸机应用。随后只更新 `fly.lock` 并运行 `./build.sh setup`，在原构建目录重新打包。签名 APP 中的业务字符串应随 SDK B 的编译定义变化，应用源码、版本、分区、密钥和历史 ZIP 应保持不变。

单独验证标准签名工程在 Renode 中启动时，安装 Renode 1.17.0，复用上面的 imgtool 环境执行以下命令。检查会用完整 BOOT 和 APP 归档验证启动日志和回放中的验签、跳转与连续心跳。

```sh
python3 tools/tests/check_mcuboot_project.py --imgtool "$tools/imgtool/bin/imgtool" --renode-only renode
```

该启动检查不覆盖 Flash 擦写。验证升级逻辑用下文的双槽仿真，验证只读启动用单槽仿真。设备试启动、确认、回退和物理断电恢复另存[实板验收记录](../../docs/guides/mcuboot-workflow.md#接入产品和验收恢复)。

## MCUboot 双槽升级与中断恢复仿真

先按[发布包检查](#mcuboot-生成构建和发布包)准备工具并保留 `$tools`，再准备 Renode 1.17.0，从 SDK 根目录执行。Renode 已在 PATH 时可省略 `--renode`。

```sh
python3 tools/tests/check_mcuboot_swap.py --imgtool "$tools/imgtool/bin/imgtool" --renode /path/to/renode
# 80 KiB BOOT、512 KiB 双槽，同时核对主槽后空闲区和 Flash 尾部
python3 tools/tests/check_mcuboot_swap.py --imgtool "$tools/imgtool/bin/imgtool" --renode /path/to/renode --custom-layout
```

默认生成裸机 nanosig 工程。加 `--template freertos-nanosig` 可在 V1 至 V3 的每一步读取应用任务最少剩余栈字数和整个 FreeRTOS 堆最少剩余字节数。两个数值从每次启动重新统计，任何一项为零时检查失败。测试驱动不含业务负载和 RTT Shell，仿真结果不能直接用来缩减实板的栈或堆。

脚本在临时目录生成 FRDM-MCXN947 Core 0 工程和一次性开发密钥。V1 至 V3 启用接收接口，用测试驱动替代默认的自动确认模块。驱动从 Renode 额外映射的内存读取候选镜像，直接调用[启动与固件接收接口](../../docs/reference/template-api.md#mcuboot-启动与固件接收)，分别检查启动状态、接收状态和 MCUboot 槽尾记录。

- 同钥签名但布局错误、签名损坏的镜像均不能进入试启动。待试启动和试运行期间接收器为空闲，`board_update_abort()` 返回 `BOARD_FW_E_BUSY`，不能取消升级。
- 下载中断后仍运行 V1，安装中断后试启动 V2。V2 覆盖 `board_boot_self_test()`，首次确认返回 `BOARD_FW_E_SELF_TEST`，启动状态保持试运行，接收器仍空闲。自检通过后再次确认，重启保留 V2。未确认的 V3 在回退中断后恢复 V2。
- V4 使用生成时的 `defconfig` 和 `boot_confirm.c`，关闭接收器和 Shell。脚本从 RTT 核对试运行、自检后自动确认和复位后保持确认的状态。

每次下载完成后核对次槽候选镜像摘要。脚本还会读回主槽签名镜像，并多次核对主槽后的空闲区（如有）和次槽之后的存储与空闲区域的 SHA-256。命令输出包含各阶段状态和注入地址，进程退出后临时目录自动清理。

测试工程在链接时将 K4 的扇区擦除和短语编程替换为 Renode 映射内存操作，保留 MCUboot 交换算法和板端更新逻辑。中断在指定写擦命令完成后触发系统复位。该检查不连接探针，无法验证芯片 ROM、真实 Flash 控制器、写擦过程中掉电或物理断电恢复。请勿将仿真固件写入实板。

### 直接调用更新接口

改 `board_update_*` 接口或接入自有传输时，用[双槽仿真](#mcuboot-双槽升级与中断恢复仿真)的工具运行[接口检查](check_mcuboot_direct.py)。该脚本通过环境变量指定 imgtool，用 `board_update_get_info()` 读取进度，用 `board_boot_get_info()` 读取当前版本。测试应在擦除前读到下载状态，首次写入后读到已接收 32 字节、总长 2048 字节，第二次写入模拟失败后读到错误状态，调用 `board_update_abort()` 后回到空闲并清空进度。

```sh
FLY_MCUBOOT_IMGTOOL="$tools/imgtool/bin/imgtool" python3 tools/tests/check_mcuboot_direct.py --renode /path/to/renode
```

## MCUboot 单槽启动与双分区 RTT

在 macOS 或 Linux 上准备完整的 Arm GNU Toolchain、CMake、Make 或 Ninja 和 Renode 1.17.0。从 SDK 根目录执行以下命令。已有对应版本的干净 MCUboot 工作树时，可直接使用它的路径。

```sh
work=$(mktemp -d)
git clone --depth 1 --branch v2.5.0 https://github.com/mcu-tools/mcuboot.git "$work/mcuboot"
git -C "$work/mcuboot" submodule update --init --depth 1 -- ext/mbedtls-3.6.0
python3 -m venv "$work/tools"
"$work/tools/bin/python" -m pip install imgtool==2.5.0
python3 tools/tests/check_mcuboot_rtt.py --mcuboot "$work/mcuboot" --imgtool "$work/tools/bin/imgtool"
```

Renode 未加入 PATH 时，追加 `--renode /path/to/renode`。检查会在临时目录生成 FRDM-MCXN947 Core 0 的 baremetal-nanosig 应用，用两把一次性测试密钥生成可信和不受信的两份归档，随后删除测试私钥。首次构建会按普通工程流程准备 SDK 的 Python 环境和依赖缓存。

从输出的 `Evidence` 目录查看每种场景的 `boot-rtt.log`、`app-rtt.log`、`sram.bin` 和 `observed.json`。仿真从 0 冷启动，6 秒内无人读取，暂停后直接从内存解析两个 SEGGER RTT 控制块。除了正常交接，还覆盖头、载荷、签名损坏，缺签名、TLV 长度错误、不受信任的签名密钥以及签名有效但栈指针越界。两份自洽归档另用 `flash-run` 和 `log` 验证终端、保存日志与回放，见 `app/*-terminal.log`、`app/image/logs/` 和 `app/*-replay.log`。

此检查仅验证[只读启动模型](../../templates/boards/frdm-mcxn947-core0/mcuboot/renode/README.md)，不连接硬件，也不覆盖升级与掉电恢复。请勿将测试镜像写入实板。

## GD32E535 官方外设库

在 GD32E535 应用目录运行 `./build.sh build`，按提示确认许可并下载官方库到同一 SDK 的缓存。然后在 SDK 根目录运行普通 ARM 矩阵。该矩阵还会让 GD32E535 裸机工程的板级初始化调用官方 GPIO 和 RCU 驱动，检查编译和链接。普通 Renode 矩阵验证使用官方库构建的默认固件。

```sh
python3 tools/tests/check_standalone_projects.py --matrix arm
python3 tools/tests/check_standalone_projects.py --matrix renode --build-type Release
```

## CH582 RV32

CH582 回归使用 WCH RISC-V GCC 15.2.0、CMake 和 Ninja。将工具链的 `bin/` 加入 `PATH` 后运行以下命令。在临时目录中编译和打包 RV32 裸机程序，并检查 ELF、APP 分区地址、BIN 内容和 SHA-256。 [CI 工具链来源](../../docs/CI.md#rv32-构建检查)

```sh
python3 tools/tests/check_ch582.py
```

## 单元测试与实板验证

PR 的 `arm-build` 用第一条命令运行单元测试。缺少官方 imgtool 时，依赖它的用例会跳过。验证签名和归档请另跑 [MCUboot 专项](#mcuboot-生成构建和发布包)。

模板测试使用临时工程，Git 补丁测试使用本地仓库。链接布局测试使用 ARM GNU 工具链，覆盖 Flash 和 SRAM 模块表的地址、排序和对齐。Renode 协议测试使用模拟子进程校验分区摘要和虚拟时间。

```sh
python3 -m unittest discover -s tools/tests -p 'test_*.py'
python3 -m unittest discover -s tools/tests -p 'test_project_actions.py'
python3 -m unittest discover -s tools/tests -p 'test_image_payload.py'
python3 -m unittest discover -s tools/tests -p 'test_git_source_cache.py'
```

烧录、RTT 启动日志和 VS Code 调试按板卡与探针环境执行。 [FRDM-MCXN947 实板验收](manual_board_checks.md)
