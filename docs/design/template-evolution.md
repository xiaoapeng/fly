# FLY SDK 与生成工程演进计划

阶段 7 已统一 SDK 与生成工程的目录命名。阶段 8 按首次使用评审结果逐项改善生成工程。每次只推进一个阶段。先用当前版本复现问题，再实现改动，在 SDK 仓库外重新生成应用验收。验收通过后记录提交和证据，再决定是否进入下一阶段。本文基线为 `master` 的 `3805f12`，以下目录是建议目标，实施进度见表。

目标是让用户打开工程就知道在哪里写业务、接硬件、改参数和发布固件。遵循[基础组件与组合层的职责](architecture.md#基础组件与组合层的职责)，板卡、应用和示例可以组合具体组件。保留现有 Board MCUboot 适配、Shell 示例直接依赖和通用固件清单，不引入独立适配包或通用依赖求解器。

## 问题与交付顺序

编号沿用本轮生成工程评审。1–4 有工程或编译命令验证，其中宿主双入口在 macOS 实测，Linux 和 Windows 仅静态核对。5–9 来自静态评审，实施前先验证实际影响。

| 阶段 | 解决的问题 | 用户能看到的结果 | 状态 |
| --- | --- | --- | --- |
| 1 | 1 小容量自动优化，2 编译参数相互影响 | 用户选择的优化等级生效，应用与组件各自管理警告 | 已实施，验收记录见 [PR #52](https://github.com/xiaoapeng/fly/pull/52) |
| 2 | 3 时间接口声明与链接不一致 | 当前配置公开的时间接口可直接调用，FreeRTOS 独占 SysTick | 已实施，验收记录见 [PR #52](https://github.com/xiaoapeng/fly/pull/52) |
| 3 | 4 宿主双入口，7 普通模板残留启动确认逻辑 | 所有平台都从 `app/main.c` 修改业务，仅选中启动功能时生成确认代码 | 已实施 |
| 4 | 6 应用源码注册分散，9 运行参数入口不清晰 | 添加业务只改一份源码清单，能找到栈、堆和事件环的生效值 | 已实施 |
| 5 | 8 普通固件版本与签名版本混淆 | 修改一次应用发布版本，就能从产物确认结果 | 已实施 |
| 6 | 5 SDK 装配流程复制进应用 | APP 和 BOOT 各自定义目标、分区和版本，根工程声明签名与打包 | 已实施，见 [PR #55](https://github.com/xiaoapeng/fly/pull/55) 和 [完整回归](https://github.com/xiaoapeng/fly/actions/runs/50615876932) |
| 7 | 集合目录和工具链命名不统一 | SDK 与生成工程同步迁移，命令和工具包 ID 保持不变 | 已实施，见 [PR #56](https://github.com/xiaoapeng/fly/pull/56) 和 [跨平台回归](https://github.com/xiaoapeng/fly/actions/runs/50637647284) |
| 8 | 工程定制方法不易发现 | 按当前配置提供运行命令、组件查询和发布说明 | 8.1–8.6 已实施，见[阶段 8 验收记录](#阶段-8-验收记录) |
| 9 | 复核工程与 SDK 的职责边界 | 明确升级时哪些文件由用户维护，哪些行为随 SDK 更新 | 01–04 已实施，见[阶段 9 验收记录](#阶段-9-验收记录) |

## 目标目录与职责

目录树列出稳定入口和代表性文件。可选项按工程组合生成。保留现有名称的目录无需为了形式统一而迁移。

### SDK 仓库

```text
fly/
├── fly.sh / fly.bat                创建工程、列包、诊断和密钥命令
├── Kconfig                         SDK 配置入口
├── arch/                           芯片与宿主架构
│   └── <架构或厂商>/                启动文件、器件宏、物理 Flash 几何、底层驱动和补丁
├── packages/                       可复用组件，各自维护构建规则、配置和接口
│   ├── nanosig/
│   ├── schedulers/freertos/
│   ├── mcuboot/
│   ├── mcuboot-shell/
│   ├── nsshell/
│   └── segger-rtt/
├── cmake/                          SDK 通用装配、配置、链接、打包和外部源码管理
│   ├── fly-configure.cmake         在 project() 前应用工程参数、准备配置和工具链
│   ├── fly-sdk.cmake               加载架构、组件和应用装配逻辑
│   ├── application.cmake           读取清单、装配目标、注册产物和工具动作
│   └── toolchains/                 编译器与目标 ABI
├── templates/                      生成工程时的输入
│   ├── scaffold/                   根文件、启动脚本和最小 SDK 引导
│   ├── apps/                       各应用入口、业务示例和共享模块
│   ├── boards/                     板卡初始化、链接布局、默认分区和组件适配
│   ├── features/                   可选功能和组合示例
│   ├── logging/                    固件侧日志后端
│   └── tools/                      J-Link、Renode 等工具包及模型
├── tools/                          SDK 工具与验证脚本
│   ├── python/                     生成、构建调度、分区、归档、诊断和 IDE 支持
│   └── tests/                      单元、生成、构建、仿真和实板验收脚本
├── resources/                      镜像源配置及仓库资源
├── docs/                           使用指南、接口、设计取舍和验收说明
├── .github/workflows/              CI 和完整回归
├── AGENTS.md                       仓库协作与验证规范
└── README.md                       首次上手入口
```

`dl/`、`.venv/` 和构建缓存由本地环境管理。集合目录用复数，单一工程实体保留 `app/`、`board/`、`boot/`。沿用 `arch/`、`cmake/`、`include/` 和现有发布入口 `image/`。工具包源码位于 `templates/tools/`，通用调度器位于 `tools/python/`。

### 生成工程

以带 NanoSig、MCUboot 和 RTT Shell 的 MCU 应用为例。普通裸机的 `app/` 最小可只保留 `main.c` 和 `CMakeLists.txt`。宿主工程不生成 MCU 分区和烧录配置。

```text
my-app/
├── app/                            用户拥有的应用
│   ├── main.c                      APP 入口，管理任务和生命周期
│   ├── CMakeLists.txt              APP 目标、源码、组件依赖及 MCU 分区与版本
│   ├── Kconfig                     按需定义应用配置项
│   ├── include/                    应用头文件
│   ├── biz/                        业务、自检和升级确认策略
│   ├── mid/                        控制台、日志接入等应用中间件
│   └── drv/                        有应用私有驱动时再创建
├── board/                          项目板卡代码与适配入口
│   ├── board.c / board.cmake       硬件初始化和板级构建
│   ├── include/board/              当前配置可用的板级接口
│   ├── time.c / flash.c            按板卡和配置提供
│   └── *.ld 或 *.ld.in             板卡自带的链接脚本或模板
├── boot/                           仅选中 MCUboot 时生成
│   ├── main.c                      用户可编辑的 BOOT 入口
│   ├── CMakeLists.txt              BOOT 目标、分区、版本和 APP 关联
│   └── public.pem / README.md      验签公钥和启动、升级说明
├── fw_send.py                      仅升级 Shell 示例提供
├── tools/                          工程引导与随附工具
│   ├── cmake/                      最小 SDK 定位与构建引导
│   ├── python/                     安装、恢复和诊断所需的启动代码
│   └── packs/                      所选包清单及工程随附的工具实现
├── CMakeLists.txt                  工程参数、引入子目录、按需签名和打包
├── Kconfig / defconfig             配置树入口和工程保存的配置
├── partitions.json                 支持分区的板卡提供默认值，应用决定实际布局
├── fly.project.json                工程组成与各动作的默认提供者
├── fly.lock                        SDK 来源和版本锁定
├── build.sh / build.bat            构建、运行、烧录和调试入口
├── README.md                       只展示本工程可执行的操作
├── .vscode/                        编辑器任务和调试配置
├── build/                          可重新生成的配置和构建中间文件
└── image/                          固件归档、导出文件和运行记录
```

应用保存创建时复制的文件。板卡可以通过 `FLY_BOARD_MCUBOOT_PORT` 引用 SDK 中的板卡适配脚本，无需把整份适配目录复制到应用。SDK 本地路径、开发私钥和构建产物不随源码分享。升级前先区分[应用保存的文件和 SDK 实现](architecture.md)，不能假定更新 `fly.lock` 会替换模板文件。

## 分阶段实施与验收

### 阶段 1　让编译参数遵循用户选择

[编译参数专项与容量验收](../../tools/tests/README.md#选择检查)覆盖小容量和常规板卡。实测 STM32F103C6 的裸机 NanoSig 可正常链接，FreeRTOS + NanoSig 在 Debug 和 Release 下超出 Flash，显式选择 MinSizeRel 后链接成功。不同工具链和功能组合的大小可能不同。

- **复现**　在 STM32F103C6 和 FRDM-MCXN947 上生成相同的裸机 NanoSig 应用。核对 [NanoSig 模板](../../templates/apps/shared/nanosig/pack.json)的 32 KiB 分支、[根 CMake](../../templates/scaffold/CMakeLists.txt)和[组件选项传播](../../cmake/package.cmake)，记录应用、NanoSig、FreeRTOS 各自的编译命令。
- **改动**　删除容量触发的 `-Os`。工具链负责 CPU 和 ABI，根 CMake 声明构建类型默认值，用户显式优化选项优先。阶段 1 先隔离应用与组件的警告，阶段 6 将自研源码统一到工程警告设置。核对所有调用方后删除失去用途的排除列表，保留必要的调试符号和 ABI 一致性。
- **验收**　分别构建 Debug、Release、MinSizeRel，再显式指定优化等级。逐目标核对 `compile_commands.json` 中实际生效的参数及顺序。另用 FreeRTOS 工程核对组件警告。32 KiB 超限应报告实际链接错误，禁止自动降级或吞掉失败。CI 如需验证小容量工程能运行，可显式另跑适合的构建类型，同时保留用户配置检查。

### 阶段 2　让时间接口与硬件资源一致

- **复现**　在 STM32F103C6 普通裸机中，于 `board_init()` 后调用 `board_time_init()`，确认原有链接失败并追查[时基装配](../../templates/boards/shared/cortex-m-timebase/timebase.cmake)。
- **改动**　支持时基的裸机工程按同一条件提供声明、实现和链接。普通裸机与 NanoSig 共用板级装配规则，应用继续决定初始化时机。FreeRTOS 保持对 SysTick 的独占。
- **验收**　普通裸机能调用初始化和读时接口，裸机 NanoSig 心跳正常，FreeRTOS 仅有一份有效 SysTick 处理函数。不支持的组合不能暴露可调用却无法链接的声明。检查头文件、链接映射以及实际运行结果。

### 阶段 3　统一入口，按需放入启动逻辑

[裸机 APP 包](../../templates/apps/baremetal/pack.json)按平台和启动能力选出一份 `app/main.c`。宿主、普通 MCU 和试运行确认三个入口各自可直接阅读，板卡保留架构检查。两个 MCU 入口共用的初始化和空闲循环只有几行，暂时允许重复。若将来新增多种确认策略或共同启动流程变长，再评估抽取公共逻辑。旧工程保留已复制的文件；需要新布局时生成新工程，迁移业务代码并检查实际启动输出。

- **复现**　对三种宿主工程检查 [应用源码选择](../../templates/scaffold/app/CMakeLists.txt) 和编译数据库。修改 `app/main.c` 的输出，确认实际执行的是哪份源码。比较有无 MCUboot 时的裸机入口。
- **改动**　宿主初始化保留在板卡侧，去掉用 `board/app_main.c` 覆盖应用入口的机制。未选择启动功能时，普通裸机和宿主入口不携带 BOOT 确认代码。按需生成启动确认逻辑，保留应用自检、重试和确认时机。
- **验收**　Linux、macOS、Windows 分别修改 `app/main.c` 并运行，输出必须跟随修改。检查 MCU 三种模板都只有一个应用入口。生成无 BOOT、带 BOOT 和 Shell 示例，验证普通启动、确认成功、自检失败后回滚。BOOT 自己的复位入口不计入 APP 入口。

### 阶段 4　统一源码注册，明确资源配置归属

生成器在新建时把选中的应用源码写入一份清单。此后由应用维护，避免每次配置扫描目录时把未启用的文件重新编进来。组件负责传递模块库依赖。已验证的资源参数保留原入口和单位，只有出现需要跨模板统一覆盖的参数时再考虑增加 Kconfig 选项。

- **复现**　新增一个业务模块，记录当前需要查阅的 `app/CMakeLists.txt`、`configure.cmake`、`nanosig.cmake`。逐项核对应用任务栈、FreeRTOS 堆、broker 栈和事件环的默认值、覆盖位置、单位与最终值。
- **改动**　用户源码由 `app/CMakeLists.txt` 统一注册，框架内部构建归组件，硬件时基归板卡。已有 Kconfig 参数继续由工程配置管理，任务和事件环的局部策略可留在应用源码。生成 README 指明当前组合的参数入口。仅在确有用户配置需求时增加选项。
- **验收**　新增、删除业务模块只改一份源码清单，增量重建后检查模块注册、初始化顺序和回滚。分别修改一项 Kconfig 参数和一项源码参数，验证实际生效值及单位。对比普通与 MCUboot 工程的栈、堆默认值，避免无意改变资源预算。

### 阶段 5　让发布版本与产物一致

- **复现**　分别修改根工程的 `FLY_FIRMWARE_VERSION` 和旧签名工程的 `FLY_MCUBOOT_VERSION`，对照普通包、完整签名包和 APP 单包的实际版本。
- **改动**　为每种工程保留一个明确的 APP 发布版本入口。先确定普通三段版本、签名构建号与 CI 显式覆盖之间的映射，保留签名构建号表达能力。BOOT 版本仍独立维护。没有实际作用的变量不再展示或阻止配置。
- **验收**　只改版本并增量构建，核对归档清单、签名镜像头与设备报告的 APP 版本。完整包和 APP 单包必须一致，BOOT 版本不变。验证 CI 覆盖、清除覆盖、非法值、未改版本的重复打包及历史归档导出。

### 阶段 6　把通用装配流程留在 SDK

- **复现**　用一份生成后已修改业务代码的应用切换 SDK，定位哪些通用装配逻辑仍由旧模板执行。区分必须在 SDK 可用前运行的引导代码与可迁回 SDK 的构建流程。
- **改动**　按[工程装配顺序](../../templates/README.md#工程装配)划分职责。根 CMake 保留 SDK 引导、工程参数、子目录、装配调用和显式签名与发布声明。APP 和 BOOT 在各自目录创建目标并绑定分区与版本。SDK 负责通用构建流程。旧工程[一次性迁移](../guides/sdk-setup-upgrade.md#同步-cmake-工程骨架)。
- **模板验收**　对比宿主、普通 MCU、MCUboot 工程。确认宿主无需固件分区，普通 MCU 只声明 APP，MCUboot 工程可独立修改两个目标的名称与版本。修改构建参数、LTO 和工程警告后核对实际编译命令，确保自研源码使用工程警告，第三方源码不受影响。新增业务源码只改应用清单，应用可直接定义 CMake 目标和[自定义发布包](../guides/application-workflow.md#配置固件分区)。
- **行为验收**　核对日志冲突诊断、组件整体与单独链接、工具动作、符号文件、默认包和命名包。对照 [MCUboot 目标](../guides/mcuboot-workflow.md#查看启动与发布目标)确认 BOOT 独立构建，两个发布包复用同一签名目标。通过 `FILES` 附带自定义 OTA 文件，验证签名原文不变且 J-Link 导出不包含附件。宿主验证程序运行，MCUboot 验证工厂包和 APP 单包、烧录、启动、升级及回滚。
- **升级验收**　从无本地路径覆盖的干净克隆恢复 SDK。分别验证命令行、直接 CMake、Make、Ninja、VS Code 和备用构建目录。切换 SDK 后通用修复生效，用户源码不被覆盖。对旧工程给出一次性迁移步骤，核对离线构建、错误恢复和历史包读取。

### 阶段 7 统一 SDK 与生成工程的目录命名

SDK 集合目录统一命名，生成工程使用 `tools/`。目录迁移一次完成，保留现有工具职责、公开命令、包 ID 和固件格式。

| 对象 | 路径变化 | 职责 |
| --- | --- | --- |
| SDK | `tool/` → `tools/` | Python 调度与工具入口 |
| 验证脚本 | `tool/test/` → `tools/tests/` | 单元测试、工程矩阵与验收 |
| SDK 组件 | `package/` → `packages/` | 组件注册与构建 |
| 调度器 | `package/scheduler/` → `packages/schedulers/` | 保持原有 Kconfig 选择与链接逻辑 |
| 资源 | `resource/` → `resources/` | 镜像配置与文档图片 |
| 工具链 | `cmake/tool_chain/` → `cmake/toolchains/` | 编译器与 ABI 设置 |
| 工程骨架 | `templates/scaffold/tool/` → `templates/scaffold/tools/` | SDK 安装、定位、诊断与恢复 |
| 生成工程 | `tool/` → `tools/` | 引导文件、所选包清单及随工程复制的工具 |
| 工具包源文件 | 保留 `templates/tools/` | J-Link、Renode 等工具包实现，包 ID 仍为 `tool/jlink`、`tool/renode` |

1. **建立基线**　在仓库外生成宿主、普通 MCU 和 MCUboot 工程，记录启动命令、工具选择、生成文件及发布清单。区分文件路径、Python 包名和工具包 ID，避免全局替换。
2. **同步迁移**　更新 SDK 与工程启动器、Python 导入、CMake、清单复制路径、IDE、CI、测试、协作规范和文档。已有工程按[目录迁移说明](../guides/sdk-setup-upgrade.md#迁移工程工具目录)更新。保留业务代码和签名密钥，不提供旧路径别名。
3. **验收**　分别验证新工程和迁移后的工程。用包含空格的路径验证 Windows 与 POSIX 启动器，从干净克隆恢复锁定的 SDK，检查直接 CMake、Make、Ninja 和 IDE。按工程能力验证宿主运行、固件构建、签名、打包、Renode、J-Link 烧录、RTT、GDB、OTA 与回滚。确认自定义附件仍能生成。扫描旧路径，除迁移说明等历史记录外，运行和构建均不再依赖旧目录。

### 阶段 8　改善生成工程的使用体验

8.1 在 FRDM-MCXN947 Core 0 上生成裸机、FreeRTOS + NanoSig、带 MCUboot Shell 的 FreeRTOS + NanoSig 工程，完成创建、签名打包和 Renode 启动体验。下列编号对应本轮 15 项评审发现。

| 步骤 | 问题 | 改动与验收 |
| --- | --- | --- |
| [8.2](https://github.com/xiaoapeng/fly/pull/57) · [回归](https://github.com/xiaoapeng/fly/actions/runs/50654265584) | 03、04 | 打包后只推荐能运行该固件的工具。普通工程只生成存储区配置，MCUboot 保留启动区、槽和存储区。 |
| [8.3](https://github.com/xiaoapeng/fly/pull/58) · [回归](https://github.com/xiaoapeng/fly/actions/runs/50709803809) | 05、11、13 | `./build.sh components` 查询 CMake 实际注册的可链接组件。`make-img --list` 同时列出固件包目标和导出工具。帮助显示当前平台的公开启动命令、setup 和 doctor，隐藏内部调度参数。 |
| 8.4 | 10 | 固件包文件名保留所有现有字段，在版本后、短哈希前加入本地时间 `YYYYMMDD-HHMMSS`。复用通用包首次生成的 UTC `created_at`，核对缓存命中、离线重导出和同秒不同内容。 |
| 8.5 | 07、09、15 | 根工程、APP 和 BOOT 的 CMake 用简短中文注释说明职责。生成的中文 README 以约 100～130 行介绍完整工程，列出常用修改入口和各产物用途。专项说明按需放入工程 `docs/`，精简工程只展示适用内容。 |
| 8.6 | 全部 | 从生成的文档出发，验证三类工程的配置、组件链接、固件发布、调试、OTA 和故障恢复。运行跨平台回归及实板验收。 |

保留版本覆盖缓存、构建类型目录隔离和资源配置归属（01、02、08）。本轮不调整目标改名方式、分享提示和业务目录（06、12、14）。

#### 阶段 8 验收记录

8.4–8.6 见 [PR #59](https://github.com/xiaoapeng/fly/pull/59) 和[跨平台回归](https://github.com/xiaoapeng/fly/actions/runs/50712028961)。通用 ZIP 和 J-Link ZIP 取同一份清单的创建时间，按导出时的本地时区显示。[命名规则与示例](../guides/application-workflow.md#zip-文件名)

从新生成的裸机、FreeRTOS + NanoSig、FreeRTOS + NanoSig + MCUboot Shell 三份工程的 README 出发，逐项运行环境检查、组件与固件查询、打包和 Renode 启动。验证了分区配置错误恢复、修改心跳周期、重复发布、离线重导出及 APP 单包的启动限制。FRDM-MCXN947 Core 0 实板用 MinSizeRel 和 LTO 验证烧录、RTT、GDB、升级确认和未确认回滚。测试后读回整片 Flash，与原始备份一致。

#### 8.2 验收场景

- 用完整包和依赖已安装 BOOT 的 APP 单包核对终端推荐。后者不应推荐 Renode，保留可用的 J-Link 指令。未打包时仍可用 doctor 检查环境。工具按固件要求判断，通用层不按包名、工具名或启动方案分支。
- 检查普通工程的 `partitions.json` 只含 `storage`，初始 APP 仍占全部可用 Flash。带启动功能的工程保留板卡默认布局。对照 `./build.sh partitions` 和实际归档，核对自定义存储区、槽大小和签名镜像。

### 阶段 9　复核生成工程与 SDK 的职责边界

- **本轮范围**　01 查询保留已有构建配置，02 单独构建 BOOT 校验 SDK，03 调试索引跟随 CMake 实际输出路径，04 APP 显式链接 MCUboot 运行支持。保留 05 直接写目标名和 06 板卡引用 SDK 内部路径的做法。
- **任务**　对比新生成和已定制的工程，检查重复复制的逻辑、隐式依赖、固定目标名称及 SDK 升级时必须手工修改的文件。
- **验收**　用实际升级或改名操作验证影响，按用户影响和修改成本排序。先交付评审结论，只有可复现的问题才进入后续改动计划。

#### 阶段 9 验收记录

[PR #60](https://github.com/xiaoapeng/fly/pull/60) 记录完整矩阵、首次失败与复测结果。[跨平台回归](https://github.com/xiaoapeng/fly/actions/runs/50861262209) 覆盖 Windows、Linux、macOS、ARM 和 RV32。

- 查询组件、跨类型列包后重新打包，签名版本仍为 `2.3.4+5`。错误 SDK 下独立构建 BOOT 被拒绝，恢复后可单独构建。
- 同时改名 APP、BOOT 和签名目标，设置 ELF 输出名 `sensor.v2`。核对动作索引、VS Code、工厂包和 APP 单包，Renode 启动并连接 GDB。无调试提供者的工程只验索引、ELF 和独立符号，另用 J-Link 工程验证 IDE 写入失败后自动重试。
- FRDM-MCXN947 Core0 使用 MinSizeRel 和 LTO，验证通用包与 J-Link 包、烧录、RTT、GDB、v1 升级确认 v2 和未确认 v3 回滚 v2。恢复后整片 2 MiB Flash 与备份一致。
- STM32F103x6 的 FreeRTOS + NanoSig 在本机 Debug、Release 分别超出 9,144 和 5,384 字节。单独验证 MinSizeRel，保留用户的优化选择。

## 每阶段如何收尾

1. 按[仓库验证规范](../../AGENTS.md#验证改动)先跑配置矩阵，再按影响面跑宿主、ARM、RV32、专项测试和增量切换。未验证的组合须注明原因，禁止以默认优化覆盖用户选项来换取通过。
2. 涉及发布、启动、时基或工具链路时，按影响范围核对[固件包](../../tools/tests/README.md#固件包验收)、Renode 和[实板](../../tools/tests/manual_board_checks.md)。分开记录编译链接、归档内容、仿真和实板结果。首次失败与复跑结果都要保留。
3. 更新受影响的接口、示例和迁移说明。在进度表中写明阶段状态、PR 和验收记录。若复现结果不支持原判断，记录保留现状的依据，结束该项。

## 暂不纳入本轮

NanoSig 注册段分布在 13 份链接脚本或模板和 1 份 Nordic 补丁中。板卡负责放置位置，NanoSig 负责注册契约。只有在实际修改证明重复维护造成遗漏，并验证空段、排序、对齐、可加载区和第三方脚本兼容性后，再决定是否抽出共享片段。本轮不调整链接布局，也不扩展 Renode Flash 控制器模型。
