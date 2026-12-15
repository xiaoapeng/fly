# FLY 项目回归检查

`check_standalone_projects.py` 通过公开的生成器和应用启动脚本，在临时目录中验证独立工程。以下命令均从 SDK 根目录运行。在 Windows 使用所选 Python 环境的 `python`，例如 `.\.venv\Scripts\python.exe`。

## 选择检查

准备 Git、Python 3，并在运行脚本的 Python 环境中安装 `kconfiglib` 和 `requests`。构建项目还需要 CMake 3.21 或更新版本、Ninja 或 Make，以及对应工具链。

| 参数 | 覆盖 | 额外要求 |
| --- | --- | --- |
| `--matrix config` | 校验生成配置、架构与调度器，验证必需配置的冲突处理，以及包清单发现和工具菜单的默认提供者规则 | 无 |
| `--matrix arm` | 构建 ARM 板卡与 APP 的兼容组合，并对三个 FRDM-MCXN947 模板执行完整检查 | `arm-none-eabi` 工具链，包括 binutils 和 newlib |
| `--matrix host` | 生成并构建当前宿主平台的最小工程，运行可执行文件并检查启动日志与退出状态 | Linux 用原生 GCC，macOS 用 Apple Clang，Windows 用 MinGW-w64 GCC |
| `--matrix renode` | 核对编译生成的 BIN 与归档字节、SHA-256，在真实 Renode 进程中验证 RTT 启动日志和连续心跳，并验证两个 FRDM nanosig 模板的初始化失败回滚 | ARM 工具链和 Renode 1.17.0，可用 `--renode /path/to/renode` 指定可执行文件 |
| 无参数 | 验证三个 FRDM-MCXN947 模板的生成、SDK 锁定安装、CMake 入口、编译、VS Code 配置和固件包 | ARM 工具链 |
| `--sdk-setup-only` | 验证独立 Git 工程的 SDK 安装、版本更新和应用启动脚本 | 无 |
| `--image-links-only` | 验证固件包目录的符号链接或 Windows 目录联接 | 无 |

构建矩阵和 FRDM 模板检查默认使用 Debug，可传 `--build-type Release`。用 `--startup-only-licensed` 运行 ARM 或 Renode 矩阵时，临时工程会跳过需要人工确认许可的厂商归档，仍检查启动代码和模板。这个选项可复现 PR 和夜间 ARM 作业的归档设置。 [CI 流程](../../docs/CI.md)

```sh
python3 tool/test/check_standalone_projects.py --matrix config
python3 tool/test/check_standalone_projects.py --matrix arm --startup-only-licensed
python3 tool/test/check_standalone_projects.py --matrix arm --build-type Release --startup-only-licensed
python3 tool/test/check_standalone_projects.py --matrix host
python3 tool/test/check_standalone_projects.py --matrix renode --build-type Release --startup-only-licensed
python3 tool/test/check_standalone_projects.py
```

新增板卡时，在 `templates/boards/` 中登记板卡包。回归脚本用生成器的包解析器发现兼容的板卡与 APP，并通过架构清单确定 ISA 和宿主平台。配置矩阵逐个校验兼容组合的 `defconfig` 和架构配置，并验证生成器能发现新登记的模板。配置、ARM 和宿主矩阵会报告各板卡的实际覆盖和跳过原因。依赖缺失、依赖环、未知能力名和文件冲突会中止矩阵，每块参测板卡至少要有一个兼容的组合。 [模板和板卡](../../templates/README.md) · [Kconfig 规则](../../docs/reference/kconfig-rules.md)

FRDM-MCXN947 的配置回归覆盖三个默认模板，包括菜单里的可用选项。尝试关闭必需的 nanosig 或切换到另一种调度器时，`loadconfig` 应报出声明约束的包和冲突选项，并保留原配置和生成的配置文件。独立测试包通过自己的清单声明必需项，并用模拟菜单保存检查冲突配置的处理。ARM 回归还会直接运行 CMake 配置和增量构建验证冲突拦截，恢复有效配置后重建，并验证 APP 与 BOOT 原样归档、容量边界和符号文件。

<a name="quick-start"></a>

## 首页快速开始冒烟

准备[编译工具和 Renode 1.17.0](../../docs/guides/first-run-environment.md)。脚本使用 Make，在一个有写入权限的空工作目录内检出待测版本为 `fly/`，无需预建 SDK 虚拟环境或依赖缓存。从该工作目录执行下面的命令。macOS 的 zsh + Make 组合追加 `--shell zsh`。

~~~sh
python3 fly/tool/test/check_quick_start.py --sdk fly --expected-sha "$(git -C fly rev-parse HEAD)" --evidence quick-start-evidence
~~~

脚本按同版首页创建 FRDM-MCXN947 Core 0 的 `quick-demo`，执行两次打包与 6000 毫秒仿真，轮次之间只修改心跳间隔。每轮核对编译生成的 BIN、归档和 Renode 内存读回的长度及 SHA-256。查看证据目录的 `report.json` 和两轮 `result.json`。失败时按报告中的阶段定位对应日志，第一轮证据仍会保留。退出码 0 表示通过，1 表示行为失败，2 表示环境未验证。 [PR 作业](../../docs/CI.md#首页快速开始)

## MCUboot 生成、构建和发布包

准备完整的 `arm-none-eabi` 工具链、CMake、Make 或 Ninja 以及 Git LFS。从 SDK 根目录运行以下命令。`imgtool` 单独安装固定的官方 2.5.0，SDK 的 Python 环境继续按常规方式准备。

```sh
git lfs pull
tools=$(mktemp -d)
python3 -m venv "$tools/imgtool"
"$tools/imgtool/bin/python" -m pip install imgtool==2.5.0
python3 tool/test/check_mcuboot_project.py --imgtool "$tools/imgtool/bin/imgtool"
```

检查通过公开命令生成 FRDM-MCXN947 Core 0 的裸机加 nanosig 和 FreeRTOS 加 nanosig 工程并执行 ARM 编译。核对 `default` 工厂包自动导出的 J-Link ZIP、BOOT 和签名 APP，并与 `app-only` 包中同一次发布的签名 APP 对比。检查镜像版本、签名和归档内容，再移走私钥并删除旧离线 ZIP，从指定历史归档重新导出。测试使用临时开发密钥，CI 保留命令输出，不上传测试密钥或测试工程。

这个冒烟测试覆盖生成、编译、签名和离线包完整性。试启动、确认、回退和实际断电恢复由实板验收记录。另有下文的 Renode 只读启动和 RTT 检查。

## MCUboot 双槽升级与中断恢复仿真

在上节工具基础上准备 Renode 1.17.0，从 SDK 根目录执行。Renode 已在 PATH 时可省略 `--renode`。

```sh
python3 tool/test/check_mcuboot_swap.py --imgtool "$tools/imgtool/bin/imgtool" --renode /path/to/renode
```

脚本在临时目录生成 FRDM-MCXN947 Core 0 裸机 nanosig 工程和一次性开发密钥，签出三个版本。它通过 SRAM 邮箱传输固件，检查同钥签名但布局错误、签名损坏的镜像不能进入试启动，再验证下载中断后仍运行 V1、安装中断后试启动 V2、确认后重启保留 V2，以及未确认的 V3 在回退中断后仍恢复 V2。各阶段读回主槽签名镜像，并多次核对业务数据、Core 1 和次槽之后区域的 SHA-256。命令输出包含各阶段状态和注入地址，进程退出后临时目录自动清理。

测试工程在链接时将 K4 的扇区擦除和短语编程替换为 Renode 映射内存操作，保留 MCUboot 交换算法和板端更新逻辑。中断在指定写擦命令完成后触发系统复位。该检查不连接探针，无法验证芯片 ROM、真实 Flash 控制器、写擦过程中掉电或物理断电恢复。请勿将仿真固件写入实板。

## MCUboot 单槽启动与双分区 RTT

在 macOS 或 Linux 上准备完整的 Arm GNU Toolchain、CMake、Make 或 Ninja 和 Renode 1.17.0。从 SDK 根目录执行以下命令。已有对应版本的干净 MCUboot 工作树时，可直接使用它的路径。

```sh
work=$(mktemp -d)
git clone --depth 1 --branch v2.5.0 https://github.com/mcu-tools/mcuboot.git "$work/mcuboot"
git -C "$work/mcuboot" submodule update --init --depth 1 -- ext/mbedtls-3.6.0
python3 -m venv "$work/tools"
"$work/tools/bin/python" -m pip install imgtool==2.5.0
python3 tool/test/check_mcuboot_rtt.py --mcuboot "$work/mcuboot" --imgtool "$work/tools/bin/imgtool"
```

Renode 未加入 PATH 时，追加 `--renode /path/to/renode`。检查会在临时目录生成 FRDM-MCXN947 Core 0 的 baremetal-nanosig 应用，用两把一次性测试密钥生成可信和不受信的两份归档，随后删除测试私钥。首次构建会按普通工程流程准备 SDK 的 Python 环境和依赖缓存。

从输出的 `Evidence` 目录查看每种场景的 `boot-rtt.log`、`app-rtt.log`、`sram.bin` 和 `observed.json`。仿真从 0 冷启动，6 秒内无人读取，暂停后直接从内存解析两个 SEGGER RTT 控制块。除了正常交接，还覆盖头、载荷、签名损坏，缺签名、TLV 长度错误、不受信任的签名密钥以及签名有效但栈指针越界。两份自洽归档另用 `flash-run` 和 `log` 验证终端、保存日志与回放，见 `app/*-terminal.log`、`app/image/logs/` 和 `app/*-replay.log`。

此检查仅验证[只读启动模型](../../package/mcuboot/renode_mcxn947/README.md)，不连接硬件，也不覆盖升级与掉电恢复。请勿将测试镜像写入实板。

## GD32E535 官方外设库

在 GD32E535 应用目录运行 `./build.sh build`，按提示确认许可并下载官方库到同一 SDK 的缓存。然后在 SDK 根目录运行普通 ARM 矩阵。该矩阵还会让 GD32E535 裸机工程的板级初始化调用官方 GPIO 和 RCU 驱动，检查编译和链接。普通 Renode 矩阵验证使用官方库构建的默认固件。

```sh
python3 tool/test/check_standalone_projects.py --matrix arm
python3 tool/test/check_standalone_projects.py --matrix renode --build-type Release
```

## CH582 RV32

CH582 回归使用 WCH RISC-V GCC 15.2.0、CMake 和 Ninja。将工具链的 `bin/` 加入 `PATH` 后运行以下命令。在临时目录中编译和打包 RV32 裸机程序，并检查 ELF、APP 分区地址、BIN 内容和 SHA-256。 [CI 工具链来源](../../docs/CI.md#rv32-构建检查)

```sh
python3 tool/test/check_ch582.py
```

## 单元测试与实板验证

单元测试通过 `unittest` 发现。模板测试使用临时工程，Git 补丁测试使用本地仓库。链接布局测试使用 ARM GNU 工具链，覆盖 Flash 和 SRAM 模块表的地址、排序和对齐。Renode 协议测试使用模拟子进程校验分区摘要和虚拟时间。

```sh
python3 -m unittest discover -s tool/test -p 'test_*.py'
python3 -m unittest discover -s tool/test -p 'test_project_actions.py'
python3 -m unittest discover -s tool/test -p 'test_image_payload.py'
python3 -m unittest discover -s tool/test -p 'test_git_source_cache.py'
```

烧录、RTT 启动日志和 VS Code 调试按板卡与探针环境执行。 [FRDM-MCXN947 实板验收](manual_board_checks.md)
