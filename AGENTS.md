# FLY 仓库协作规范

FLY 用 C 编写固件，用 Python 3 调度 CMake 和 Kconfig。**在 SDK 根目录运行 `./fly.sh new` 生成独立应用，在应用根目录运行 `./build.sh`。** Windows 分别用 `fly.bat` 和 `build.bat`。[环境与排错](docs/guides/first-run-environment.md) · [文档索引](docs/README.md)

## 定位改动

先从问题涉及的命令或符号追到实现，确认职责归属和受影响的调用方。已有应用保留生成时复制的文件，回归验证用 SDK 仓库外新建的应用（默认在同级的 `fly-project/`）。

| 改动 | 先看哪里 | 实现约束 |
| --- | --- | --- |
| 芯片、板卡、APP 模板 | [模板接口](docs/reference/template-api.md)、[架构与板卡](templates/README.md#架构与板卡)、[新增板卡或模板](templates/README.md#新增板卡或模板) | 芯片目标提供器件宏、启动文件和默认 `SystemInit`。板卡选择芯片目标，负责初始化和默认内存布局。包在自己的 `pack.json` 声明能力和依赖，生成器与 CI 共用兼容性解析。 |
| 工具、日志、调试 | [工具与动作](templates/README.md#工具与动作) | 探针、模型、GDB 服务和导出归工具包，固件侧日志归日志包。`tools/python/project_actions.py` 按清单和 `fly.project.json` 分派动作。 |
| 组件、调度器、配置 | [组件注册与链接](docs/contributing/add-sdk-package.md)、[Kconfig 规则](docs/reference/kconfig-rules.md) | 可复用组件放在 `packages/`。区分模板必需项与可调默认值。 |
| 构建入口、SDK 锁定或分享 | [工程装配](templates/README.md#工程装配)、[SDK 安装与升级](docs/guides/sdk-setup-upgrade.md) | 命令行和直接运行 CMake 共用 SDK 选择与版本校验。显式指定的路径和解析出的路径分开保存。 |
| 外部源码与补丁 | [Git 源码与补丁](templates/README.md#git-源码与补丁) | 使用 `fly_fetch_git_project()` 返回的源码目录。把定制写成补丁，保持共享缓存 `dl/` 原样。 |
| 分区、打包、签名 | [固件分区](docs/guides/application-workflow.md#配置固件分区)、[MCUboot 工程](docs/guides/mcuboot-workflow.md)、[已有 BOOT 的 APP 签名](packages/mcuboot/README.md) | 应用声明发布包，`tools/python/firmware_payload.py` 生成并校验通用归档。烧录、仿真、导出复用同一份清单和文件。 |

决定能力归属或引入新抽象时，先看[项目设计原则](docs/design/principles.md)。新增、升级、替换或移除 `packages/` 下的组件时，按[组件准入与维护](docs/contributing/package-policy.md)评估并验证。

通用 Python 和 CMake 通过清单字段、目标属性和显式参数读取差异。沿用已有能力时，只在所属包维护数据和源码。

**跨包改动**先按[基础组件与组合层的职责](docs/design/architecture.md#基础组件与组合层的职责)判断依赖应放在哪一层，再[核对调用方和验证路径](docs/design/architecture.md#核对跨包改动)。变更公开契约时，同步更新接口参考、示例和受影响的迁移指南。职责转移或兼容性取舍要[记录依据和复议条件](docs/design/architecture.md#记录取舍与复议条件)。

**写文档**时，开头交代读者的任务和入口，把前提、操作和可观察的完成条件放在一起。只在需要特定配置或排错时引向专项说明。同一规则只维护一处，其他页面链接引用。[生成工程的 README](templates/README.md#生成应用-readme) 只展示当前组合适用的命令和文件。

### 公共接口与资源清理

- 编写、重构或评审 C 源码、公共头文件和示例时，遵循[与生成工程共用的 C 编码规范](templates/scaffold/docs/c-style.md)。SDK 的板级约定和注释示例见[编码与注释规范](docs/contributing/coding-style.md)。
- [MCU 板级接口](docs/contributing/coding-style.md#板级接口)按职责拆分为 `<board/...>`，函数用 `board_*`，类型用 `board_*_t`，枚举值用 `BOARD_<模块>_*`。状态和详情查询分别用 `get_state`、`get_info`。标明时间单位和实际写入量。
- 板卡和所属包提供实现并声明能力，应用直接调用板级接口和原生 `ns_*` 接口。禁止给原生接口套壳或为旧名称添加兼容别名。可选功能用同一开关控制声明、调用、实现和链接。
- C 函数按[失败后果](templates/scaffold/docs/c-style.md#返回值处理)决定是否检查返回值。分阶段获取资源时，默认用 `goto` 向下跳到清理标签，[逆序释放已取得的资源](docs/contributing/coding-style.md#多阶段资源清理)。简单函数可直接返回。
- CMake 公共函数用 `fly_<动词>_<对象>`，SDK 私有函数用 `_fly_` 前缀，应用封装用 `app_` 前缀。
- 改 SDK 命令看 `tools/python/project_new.py`，改应用构建命令看 `tools/python/build.py`。公开命令变更要同步更新帮助、[命令参考](docs/reference/cli.md)和受影响的示例。

## 验证改动

**仅改文档**时，检查差异、相对链接和章节锚点，对照实现或 `--help` 核对改过的命令和示例。脚本会读取[快速开始步骤](tools/tests/README.md#quick-start)和[应用 README 模板](templates/README.md#生成应用-readme)，改到这些内容时补跑对应的专项检查。纯文档改动无需在本地跑配置和构建矩阵。

**改代码、配置或工程生成逻辑**时，在 SDK 根目录按影响范围验证。

1. 先跑 `python3 tools/tests/check_standalone_projects.py --matrix config`。确认受影响的板卡和模板已覆盖，默认配置无 Kconfig 警告。依赖和跳过条件见[回归说明](tools/tests/README.md#选择检查)。
2. 影响 ARM 工程时加跑 `--matrix arm`，影响宿主工程时加跑 `--matrix host`。可选功能支持增量切换时，在同一构建目录关闭后重建，确认编译和链接仍通过。
3. 改打包或布局时，按[固件包验收](tools/tests/README.md#固件包验收)逐分区核对地址、容量、归档字节和清单摘要。[分享应用](docs/guides/sdk-setup-upgrade.md#分享应用)前，从无本地覆盖的干净克隆验证锁定的 SDK。
4. 分开报告工程生成、编译链接、固件包完整性和运行结果。注明宿主、仿真或[实板验收](tools/tests/manual_board_checks.md)的环境、实际观察和未验证项。

## 拉取请求与持续集成

**用户要求先审阅时，改动留在工作区，列出受影响的文件和验证结果。** 交付时按以下顺序执行。

1. 在特性分支上提交。每次提交只做一项独立改动，带齐所需的 Kconfig 和 defconfig。提交说明用表情符号和约定式格式，如 `✨ feat(scope): …`、`🐞 fix(scope): …`、`📃 docs: …`。按 [.gitignore](.gitignore) 排除本地配置、依赖和产物。
2. 所有交付都走 PR，禁止直接向 `master` 推送。**同一交付目标优先用一个 PR，按独立改动拆分提交。** 相互关联的实现、验证和文档集中在同一 PR。确需独立交付或依赖合并顺序时再拆 PR。尽量集中推送已完成本地验证的一组提交，减少重复触发 CI。按 [PR 模板](.github/pull_request_template.md)记录目标、配置、实际命令和运行证据。
3. 核对当前提交的[必需检查](docs/CI.md#必需检查)。严格模式下分支落后时，先变基到最新 `master`，再重跑检查。改检查名时同步更新[分支保护](docs/CI.md#分支保护)中的 `contexts`。
4. 获准合并且必需检查全部通过后，用 `gh pr merge --rebase` 合并。确认已合并，切回本地 `master`，用 `git pull --ff-only` 同步，清理已合并的特性分支并核对最终状态。若切换会覆盖未提交改动或本地 `master` 已分叉，保留现场并报告，禁止自动丢弃改动或重置分支。
