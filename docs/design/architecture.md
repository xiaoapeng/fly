# FLY 架构与演进

**先区分应用里保存的文件和构建时使用的 SDK。** [生成器](../../tools/python/project_new.py)按选包结果把工程骨架、包文件和清单复制到应用。应用保存 `fly.project.json` 和 `tools/packs/`，构建时从[选定的 SDK](../guides/sdk-setup-upgrade.md#使用本地-sdk)加载架构和组件。只更新 `fly.lock` 不会替换已复制的文件。

以 FRDM-MCXN947 的 MCUboot 工程为例。[`board/boot.h`](../../templates/boards/shared/boot-api/include/board/boot.h) 随工程生成。[板级 CMake](../../templates/boards/frdm-mcxn947-core0/board.cmake)指定适配脚本，[启动工程](../../templates/features/mcuboot/CMakeLists.txt)调用引擎从 SDK 加载 [`port.cmake`](../../templates/boards/frdm-mcxn947-core0/mcuboot/port.cmake)。升级后若声明与实现不匹配，用相同选项生成新工程，对照[迁移步骤](../guides/sdk-setup-upgrade.md#迁移早期板卡工程)核对两边的版本。

## 基础组件与组合层的职责

**基础组件之间保持解耦，允许板卡、应用和示例工程作为胶水层组合具体组件。** 基础组件通过公共接口或固件清单协作。组合层可以明确选择具体实现，适配代码可以了解它所连接的双方。

例如，板卡可以提供 MCUboot 的 Flash 和启动适配，OTA Shell 示例可以同时选用 MCUboot 和 J-Link。MCUboot 不应限定烧录工具，J-Link 依据固件清单和烧录前置条件执行写入，无需解析 MCUboot 镜像格式。

评审时，试着替换组合中的一个实现。若公共契约不变，另一侧的基础组件也应无需修改。已有接口足以完成组合时，组合层可以直接选用具体组件。多个组合出现重复的适配逻辑时，再评估是否提取公共接口。

## 从现象定位职责

沿调用链找到首次偏离预期的阶段。按下表修改决定行为的源文件，用生成结果验证。

| 现象或变更 | 决定行为的位置 | 可核对的结果 |
| --- | --- | --- |
| 无法选中某组合、生成时缺文件或重名 | 所属包的 `pack.json` 声明能力、依赖和目标路径。[包解析器](../../tools/python/template_packs.py)负责通用规则 | [清单测试](../../tools/tests/test_template_packs.py)覆盖兼容组合。新工程中每个目标文件只有一个来源 |
| 默认值不生效、切换配置后仍链接旧实现 | [包清单](../../templates/README.md#包清单与生成结果)区分初值与必需项，[Kconfig](../reference/kconfig-rules.md#r5-区分初始配置和必需配置)解析最终值，[CMake](../reference/template-api.md#cmake-扩展点)选择源码和链接目标 | 先检查 `build/config/.config`，再对照 `build/cmake/compile_commands.json` 和 ELF 符号，确认源码是否编译、符号是否保留 |
| 板级调用异常、模块退出后资源仍在使用 | [公开头文件](../reference/template-api.md#应用可调用的接口)约定调用条件，板卡或功能包提供实现，应用入口管理运行顺序 | 核对调用方和各实现的返回值、资源所有者与失败路径，检查[运行日志](../../tools/tests/README.md#选择检查) |
| 固件内容或烧录结果异常 | 应用声明分区，[打包器](../../tools/python/firmware_payload.py)生成并校验归档，[工具包](../reference/template-api.md#工具动作)执行选定动作 | 按[固件包验收](../../tools/tests/README.md#固件包验收)核对地址和归档字节，再确认工具使用的清单、分区和提供者 |

## 核对跨包改动

- **改板级接口**　例如修改 `board_log_write()`，从[声明](../../templates/boards/shared/board-api/include/board/log.h)追到[默认实现](../../templates/boards/shared/board-api/log.c)、[RTT 后端](../../templates/logging/rtt/sink.c)和 [nanosig 调用方](../../templates/apps/shared/nanosig/app/mid/nanosig_log.c)。[日志测试](../../tools/tests/test_board_api.py)应能区分空后端和短写，并核对字符串接口返回实际写入量。
- **改可选依赖**　以 RTT 为例，[FRDM 回归](../../tools/tests/check_standalone_projects.py)在同一裸机构建目录关闭 RTT 再开启，两次都应链接成功，ELF 中的 `_SEGGER_RTT` 符号应先消失再恢复。对[要求 RTT 的 Shell 示例](../../templates/features/mcuboot-shell/pack.json)，关闭后应在配置阶段被拒绝。
- **改资源生命周期**　修改 nanosig 入口时，用[失败模块](../../tools/tests/fixtures/nanosig_rollback.c)检查回滚。Renode 日志应显示中间件先于驱动退出，驱动退出时默认 loop 仍可用。后续模块不启动，心跳不触发。入口再按[清理规则](../contributing/coding-style.md#多阶段资源清理)处理 loop 和运行时。

按[影响范围](../../AGENTS.md#验证改动)选择检查。提交前分别说明新工程结果、已有应用是否需要迁移，以及哪些行为只在仿真或实板上验证过。

## 记录取舍与复议条件

职责转移、公开契约变化或兼容性取舍会影响后续实现时，在对应设计页写清约束、选择、代价、验证依据和重新评估的条件。仅局部实现变化时，把理由写在代码旁。现行接口维护在[参考文档](../reference/template-api.md)，升级操作维护在[迁移指南](../guides/sdk-setup-upgrade.md#升级-sdk)。已有结论被替代时，在旧页标明替代去向，并更新[文档索引](../README.md)。

**增量构建的规则校验**　[工程指纹](../../tools/python/project_actions.py)在 CMake 缓存中保留一份已知规则摘要，覆盖已选包声明的 CMake 入口和工程构建配置。CLI 在配置阶段检查一次，以便发现时间戳未前进的规则变化。普通依赖由 CMake 跟踪。用户另行包含的脚本若在同步时保留了旧时间戳，打包前应先用 `cmake -S . -B build/cmake` 重新配置。若需要自动识别这类变更，再评估扩展输入范围。[打包入口](../../tools/python/build_actions.py)仍查询 CMake File API，避免 Make 在发现新目标前退出。

**动作与调试**　每个 CMake 构建目录保存自己的 `actions.json`，和缓存一起切换。消费方核对构建目录、类型、动作、默认提供者和 ELF 路径。VS Code 工作区由多个构建目录共享，已有默认索引时，其他目录的配置不覆盖默认调试入口。[IDE 绑定](../../tools/python/project_ide.py)按板卡、调试配置、启动片段和实际绑定内容区分任务。修改初始配置的注释无需换一套任务。启动前仍独立校验有效构建配置及 ELF 和调试文件摘要，避免仅重新配置就让旧符号生效。只有多个构建目录需要同时出现在同一工作区时，才考虑额外的配置选择机制。

**板级接口的边界**　应用入口、nanosig 日志适配和 [APP 确认模块](../../templates/apps/shared/nanosig/app/biz/boot_confirm.c)都要输出日志。将字节输出放在 `<board/log.h>` 后，调用方只依赖板级契约，具体后端可以随选包变化。事件循环的所有权仍在应用入口，直接调用 `ns_*` 能看清谁启动、谁回滚。迁移旧工程需要同时更新头文件、实现和调用方。引入新接口前，先确认它代表板卡能力还是组件自身的操作。

**工程装配**　[生成工程](../../templates/scaffold/CMakeLists.txt)保留 SDK 引导、编译参数、目标组合和发布声明。APP 和 BOOT 子目录分别创建可执行目标并绑定分区与版本。分区目标和宿主共用一次 SDK 校验。MCUboot 由 BOOT 配置共享引擎及公钥，APP 显式链接 `fly::mcuboot-app` 取得运行支持。板卡在加载链接脚本前设置 APP 地址与容量，根目录负责组合签名。若将来多个 BOOT 使用不同信任配置，再评估按实例划分引擎。目标改名需要同步修改引用它的 CMake 调用，调试工具从 CMake 写出的 `actions.json` 取实际目标和 ELF 路径，避免另行维护一份清单名称。当前只有一份主应用调试索引。若需同时调试多个独立 APP，再评估按目标索引。旧工程需[一次性同步骨架](../guides/sdk-setup-upgrade.md#同步-cmake-工程骨架)。

**固件发布模板**　支持包维护初始 APP 版本、直接链接的运行支持和发布片段，生成器只在创建应用时写入。已有工程保留自己的声明，无需迁移版本号或密钥。密钥初始化和签名格式校验仍由 SDK 明确选择受信任的实现。出现多个功能需要共同定义默认发布包时，再讨论合并顺序和冲突处理。

**组件链接**　Kconfig 选择可用组件，应用用 `target_link_libraries()` 链接 `fly::packages` 或单个[组件目标](../contributing/add-sdk-package.md)。CMake 的接口库间接依赖 OBJECT 库时只传递使用要求，[组件注册](../../cmake/package.cmake)还会转发对象文件，以保留启动代码和注册段。板卡通过 `fly::board` 提供硬件依赖。组件如果改为静态库，需重新验证未被显式引用的注册项是否保留。

**日志后端的取舍**　`board_log_write()` 返回后端接受的字节数。[SDK 装配入口](../../cmake/fly-sdk.cmake)拒绝同时启用多个后端，调用方能据此判断短写。代价是无法直接组合多个输出。若出现同一固件必须同时写入两个通道的需求，再评估由单个后端分发或放宽装配约束，并先确定两端写入量不同时应返回什么。

**启动与升级**　[引擎](../../packages/mcuboot/engine.cmake)组装上游库、可信公钥和接收器，板卡提供布局、Flash、跳转和默认自检。应用控制试启动确认时机及任务栈。通过选包决定链接哪份实现，出现运行时切换需求时再评估动态分派。复位代码完成运行环境初始化后调用 [BOOT 入口](../../templates/features/mcuboot/main.c)。用户在调用 `board_boot_run()` 前添加启动逻辑，板卡保留镜像检查和跳转。BOOT 的发布标记与上游库版本分开，只有需要在设备上读取该标记时再考虑写入镜像。签名 APP 仅缓存显式覆盖，避免默认值被缓存后修改工程版本无效。发布包通过 `FLY_RELEASE_VERSION_ENV` 声明触发重配的同名环境变量和 CMake 缓存项。签名目标通过 `FLY_FIRMWARE_IMAGE_FORMAT` 和 `FLY_FIRMWARE_IMAGE_METADATA` 交付格式和元数据。

**发布目录**　[打包器](../../tools/python/firmware_payload.py)管理当前固件、符号和清单。各工具读取同一份清单并独立导出同级 ZIP。固定路径方便用户直接获取 BIN，代价是再次发布会替换当前文件，需要复现历史版本时使用独立解压的 ZIP。只有需要并行使用多份未解压的历史产物时再考虑额外索引。

**烧录前校验**　SDK 只调度内置的[签名镜像校验](../../packages/mcuboot/release.py)。校验模块返回无需回读、需核对的 BOOT 地址与长度及摘要、或无法核对。J-Link 在线和离线路径都执行同一要求。无法核对时允许存档，禁止写入。新增镜像格式时先验证其签名、符号和烧录前置条件，再扩展 SDK 允许的格式。

**共享 RTT 会话**　`rtt-shell` 持有探针，按命令行仲裁 IPC 与键盘，把同一份设备输出交给终端和脚本。升级脚本持有镜像校验、应答匹配和试启动流程，确认由 APP 自检决定。共用板端行编辑器时，键盘的未提交输入可以延迟自动化，Flash 操作期间普通命令也依次处理。若产品要求普通命令在擦写期间仍有确定的响应时限，再评估设备端独立的接收路径。 [共享会话的操作和验证](../guides/mcuboot-workflow.md#试启动确认和回退)

### 应用分区与物理 Flash

FRDM 工程只在创建时复制板卡分区模板，避免 SDK 更新静默覆盖应用的配置。[芯片描述](../../arch/mcxn947/flash.json)提供实际擦除边界，[分区解析器](../../tools/python/partitions.py)从尾部为应用分配存储，[MCUboot 包](../../packages/mcuboot/mcuboot_layouts.py)按 offset 交换要求确定 BOOT、主槽、交换扇区和次槽的顺序及自动槽容量。分区预览和构建共用计算结果。仅存储数组顺序影响用户分区地址，避免 JSON 键排序改变布局。增加第二种交换策略时再评估是否需要统一策略接口。板级存储接口和启动引擎各自检查可访问范围，共用芯片擦写实现。普通工程没有存储需求时不链接驱动。

应用自行管理持久数据迁移。分区顺序决定地址，签名只绑定镜像布局。当前按连续内部 Flash 分配，跨设备或非连续地址出现实际需求时再考虑显式位置约束。用[分区测试](../../tools/tests/test_partitions.py)核对非均匀边界，用[双槽仿真](../../tools/tests/README.md#mcuboot-双槽升级与中断恢复仿真)核对升级期间的存储保护。
