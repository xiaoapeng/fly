# CI 流程

每个 PR 都运行配置、ARM、Linux 和 Windows 四项快检，以及[首页快速开始](#首页快速开始)。合并前核对当前提交的[必需检查](#必需检查)。推送到 `master` 不再重复触发 CI。本地按[改动范围](../AGENTS.md#验证改动)选择检查。

## 检查与触发

| 工作流 | 触发 | 覆盖 |
|---|---|---|
| [ci.yml](../.github/workflows/ci.yml) | PR | 全量配置、单元测试、FRDM 三个模板、Linux 和 Windows 宿主构建、`quick-start` |
| [ci.yml](../.github/workflows/ci.yml) | 手动或由 `nightly.yml` 调用 | 保留 PR 覆盖，ARM 扩展为完整 Debug 矩阵，另跑 [macOS、MCUboot、RV32 和平台专项](#手动与夜间检查) |
| [nightly.yml](../.github/workflows/nightly.yml) | 北京时间每天 02:17（前一日 18:17 UTC）或手动 | 并行运行完整 `ci.yml` 和 `arm-release` 的 ARM Release 矩阵 |

更新 PR 时，`ci.yml` 会取消同一 PR 上一次未完成的运行。`quick-start` 单独报告结果，未列入分支保护的必需检查。

## 必需检查

分支保护保留以下五个检查名。PR 中 `host-macos` 按作业条件跳过，不申请 macOS 运行机。核对其余四项均通过。在 macOS 开发机上可用 `python3 tools/tests/check_standalone_projects.py --matrix host` 验证本机改动。

| 检查名 | Runner | PR 覆盖 |
|---|---|---|
| `kconfig` | Ubuntu x64 | 用 `--matrix config` 检查所有板卡的兼容模板组合，确认配置无警告并选中对应架构和调度器 |
| `arm-build` | Ubuntu x64 | 先运行 `unittest discover`，再调用不带参数的 `check_standalone_projects.py`。检查 SDK 锁定安装，按 Debug 配置并行构建和打包 FRDM-MCXN947 Core 0 的三个模板，核对板级接口、CMake 入口和 VS Code 配置，并运行[编译参数专项](../tools/tests/README.md#选择检查) |
| `host-linux` | Ubuntu x64 | 用系统 GCC 构建并运行 Linux 应用 |
| `host-macos` | macOS arm64 | PR 显示跳过，手动和夜间全量运行时执行 |
| `host-windows` | Windows x64 | 用 MinGW-w64 构建并运行 Windows 应用 |

宿主作业使用 `--matrix host`，核对本机工具链、启动日志和退出状态。各矩阵在临时目录用 `fly.sh new` 或 `fly.bat new` 生成应用。兼容组合、跳过原因与配置冲突见[模板与配置验收](../tools/tests/README.md#模板与配置验收)。

## 手动与夜间检查

**夜间结果不阻塞 PR 合并。** 其他板卡或特定平台的问题可能到夜间才暴露。涉及板级移植、工具链、签名、离线导出或 Windows 启动脚本等高风险改动时，可在合并前对已推送的分支运行 `gh workflow run nightly.yml --ref <分支>`。在 Actions 中核对待测提交、完整 CI 和 ARM Release 两组结果。若无需 ARM Release，可改用 `gh workflow run ci.yml --ref <分支>`。

- **ARM**　`arm-build` 运行完整 Debug 矩阵和 [MCUboot 专项](#mcuboot-工程检查)。`arm-release` 仅在 `nightly.yml` 中运行。两个矩阵都覆盖 `isa=arm` 的兼容组合。32 KiB 板卡的容量超限和独立 MinSizeRel 验证见[矩阵说明](../tools/tests/README.md#选择检查)。另查 STM32H750 的编译参数、ELF 浮点属性和打包。
- **RV32**　[`rv32-build`](#rv32-构建检查) 编译和打包 CH582 Release 固件。
- **macOS 和 Windows**　macOS 用 Apple Clang 构建并运行宿主应用。两个平台都检查通用 ZIP、J-Link 导出和离线启动器。Windows 另查 `fly.bat` 密钥生成与访问控制、SDK 锁定安装、应用启动脚本和 NTFS 目录联接。

ARM Debug 和 Release 全量矩阵均传 `--startup-only-licensed`，跳过需要人工确认许可的厂商归档。GD32E535 使用 Arm Git 固定版本的 CMSIS Core 头文件检查三个模板的生成、FLY 启动代码和编译链接。[官方外设库验证](../tools/tests/README.md#gd32e535-官方外设库)需在本地单独执行。

芯片源码、FreeRTOS 和 nanosig 等外部依赖在 CMake 配置时按版本拉取到 SDK 的 `dl/`。同一个 CI 工作区生成的多个应用复用下载结果，各自保留配置与构建产物。CI 的打包检查验证应用根目录 `image/` 下的固件产物和各目标与构建类型的 `manifest.json`，并确认 `distclean` 后仍可访问固件包。

## MCUboot 工程检查

PR 的 `arm-build` 不单独安装官方 imgtool，缺少该工具时相关单元测试会跳过。

手动和夜间运行时，`arm-build` 安装官方 imgtool 2.5.0，执行签名、密钥和工程专项测试。作业生成并构建 FRDM-MCXN947 Core 0 的两个 MCUboot 模板，检查 BOOT + APP 工厂包、APP-only 签名字节一致、版本迭代与无私钥重导出历史归档。另用同一板卡生成普通工程，验证它可以在没有签名工具和密钥时构建和打包。检查使用临时开发密钥，保留测试输出，不上传私钥和测试工程。 [本地 MCUboot 回归](../tools/tests/README.md#mcuboot-生成构建和发布包)

自动化验收覆盖主机生成、编译、签名和归档。设备试启动、确认、回退和物理掉电恢复需要独立的实板记录。 [产品接入和实板验收](guides/mcuboot-workflow.md#接入产品和验收恢复)

## 首页快速开始

`quick-start` 在 Ubuntu 24.04 x64 上使用 Make 与 Renode 1.17.0。它检出 GitHub 此次待测提交，从当版首页读取创建、打包、运行和编辑步骤，在干净环境验证 FRDM-MCXN947 Core 0 的两轮启动。非 PR 运行还会用 Renode [检查标准 MCUboot 签名工程启动](../tools/tests/README.md#mcuboot-生成构建和发布包)。

作业摘要列出提交、阶段、BIN 的 SHA-256、虚拟运行时间和心跳时间。每轮检查编译输出、归档 BIN 和 Renode 内存读回内容是否一致。下载 `quick-start-evidence` 可查看工具版本、终端输出、分区清单、固件、读回证据和 RTT。行为失败与环境未验证分别标记。安装或网络问题修复后，对同一提交重跑。 [本地复现](../tools/tests/README.md#quick-start)

## RV32 构建检查

`rv32-build` 仅在手动或夜间运行时检查 CH582。作业从 WCH 工具链索引选用 Linux x86_64 的 GCC 15.2.0，工作流固定下载地址并校验 SHA-256。回归在临时工程中链接实际的 `arch-ch58x`、厂商启动代码和 ISP 库，生成 ELF 和固件包，并校验分区地址与 BIN 的 SHA-256。 [WCH 工具链索引](https://github.com/openwch/board_manager_files/blob/1ca9500eef50846b88af4a638a9bbc308b5d4b0d/package_ch32v_index.json)

<a name="分支保护必需检查--rebase-合并"></a>

## 分支保护

仅在维护仓库设置时使用下列命令。它们会写入 `master` 分支保护和仓库合并策略。先核对现有设置，确保保留仍需生效的规则。`contexts` 只包含[必需检查](#必需检查)表中的作业名。

```sh
# 必需检查 + 严格模式（分支落后 master 时必须先 rebase 再跑一遍）
gh api -X PUT "repos/:owner/:repo/branches/master/protection" --input - <<'JSON'
{
  "required_status_checks": {
    "strict": true,
    "contexts": ["kconfig", "arm-build", "host-linux", "host-macos", "host-windows"]
  },
  "enforce_admins": true,
  "required_pull_request_reviews": null,
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON

# 合并方式：只允许 Rebase and merge；合并后自动删分支
gh api -X PATCH "repos/:owner/:repo" \
  -F allow_rebase_merge=true \
  -F allow_squash_merge=false \
  -F allow_merge_commit=false \
  -F delete_branch_on_merge=true
```

改名后，核对工作流中的作业 `name`、上表、配置示例和远端 `contexts` 一致。

```sh
gh api repos/:owner/:repo/branches/master/protection/required_status_checks --jq '{strict, contexts}'
```

## PR 规则

用 `gh pr checks <PR号> --required` 查看当前 PR 的必需检查。提交和合并步骤见[仓库协作规范](../AGENTS.md#拉取请求与持续集成)。用 [PR 模板](../.github/pull_request_template.md)记录各阶段的验证结果。

## 本地复现

[配置与构建矩阵](../tools/tests/README.md#选择检查) · [固件包验收](../tools/tests/README.md#固件包验收) · [实板验收](../tools/tests/manual_board_checks.md)
