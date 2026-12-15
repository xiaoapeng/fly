# CI 流程

板卡矩阵在临时目录中用 `fly.sh new` 或 `fly.bat new` 生成应用，再从应用根目录运行构建。固件包保存在各应用的 `image/`，源码依赖共用 SDK 的 `dl/` 缓存。

## 检查与触发

| 流水线 | 触发 | 内容 |
|---|---|---|
| `.github/workflows/ci.yml` | PR、push 到 `master`、手动 | 生成配置、ARM Debug 编译和打包、CH582 RV32 Release 编译和打包、三平台原生构建 |
| `.github/workflows/nightly.yml` | 每日 02:17 UTC、手动 | 相同的 ARM 工程和固件包使用 Release 构建 |

快速 CI 在同一分支有新提交时会取消上一次未完成的运行。

## 必需检查

| 检查名 | Runner | 覆盖 |
|---|---|---|
| `kconfig` | Ubuntu x64 | 为受测板卡的各模板组合生成工程，确认配置无警告并选中对应架构和调度器 |
| `arm-build` | Ubuntu x64 | 按架构清单中的 `isa=arm` 构建工程。检查 H750 的编译参数、ELF 浮点属性和打包，以及 FRDM 三个模板的 SDK 锁定安装、VS Code 配置和打包 |
| `host-linux` | Ubuntu x64 | 用系统 GCC 构建生成的 Linux 应用 |
| `host-macos` | macOS arm64 | 用 Apple Clang 构建生成的 macOS 应用 |
| `host-windows` | Windows x64 | 用 MinGW-w64 构建生成的 Windows 应用，另测批处理入口、SDK 锁定安装和 NTFS 目录链接 |

ARM 构建矩阵读取板卡清单和架构 ISA，构建已登记板卡的裸机、裸机+nanosig 和 FreeRTOS+nanosig 组合。配置检查验证各模板的板卡绑定、CPU 构建配置和 APP 所需的 Kconfig，并检查架构目录移动后原配置仍可加载。

PR 和夜间 ARM 作业使用 `--startup-only-licensed`。需要人工确认许可的厂商归档在这些临时应用中跳过，GD32E535 使用 Arm Git 固定版本的 CMSIS Core 头文件检查三个模板的生成、FLY 启动代码和编译链接。验证官方外设库的步骤见[本地回归说明](../tool/test/README.md#gd32e535-官方外设库)。

芯片源码、FreeRTOS 和 nanosig 等外部依赖在 CMake 配置时按版本拉取到 SDK 的 `dl/`。同一个 CI 工作区生成的多个应用复用下载结果，各自保留配置与构建产物。CI 的打包检查验证应用根目录 `image/` 下的固件产物和各目标与构建类型的 `CURRENT.json`，并确认 `distclean` 后仍可访问固件包。

## MCUboot 工程检查

`arm-build` 使用固定的官方 imgtool 2.5.0，生成并构建 FRDM-MCXN947 Core 0 的两个 MCUboot 模板，检查 BOOT + APP 工厂包、APP-only 签名字节一致、版本迭代与无私钥重导出历史归档。另用同一板卡生成普通工程，验证它可以在没有签名工具和密钥时构建和打包。检查使用临时开发密钥，保留测试输出，不上传私钥和测试工程。 [本地 MCUboot 回归](../tool/test/README.md#mcuboot-生成构建和发布包)

自动化验收覆盖主机生成、编译、签名和归档。设备试启动、确认、回退和物理掉电恢复需要独立的实板记录。 [产品接入和实板验收](guides/mcuboot-workflow.md#接入产品和验收恢复)

## 首页快速开始

每个 PR 的 `quick-start` 在 Ubuntu 24.04 x64 上使用 Make 与 Renode 1.17.0。它检出 GitHub 此次待测提交，从当版首页读取创建、打包、运行和编辑步骤，在干净环境验证 FRDM-MCXN947 Core 0 的两轮启动。结果独立展示，仍使用上列五项必需检查。

作业摘要列出提交、阶段、BIN 的 SHA-256、虚拟运行时间和心跳时间。每轮检查编译输出、归档 BIN 和 Renode 内存读回内容是否一致。下载 `quick-start-evidence` 可查看工具版本、终端输出、分区清单、固件、读回证据和 RTT。行为失败与环境未验证分别标记。安装或网络问题修复后，对同一提交重跑。 [本地复现](../tool/test/README.md#quick-start)

## RV32 构建检查

`rv32-build` 独立运行 CH582 回归。作业从 WCH 工具链索引选用 Linux x86_64 的 GCC 15.2.0，工作流固定下载地址并校验 SHA256。回归在临时工程中链接实际的 `arch-ch58x`、厂商启动代码和 ISP 库，生成 ELF 和固件包，并校验分区地址与 BIN 的 SHA-256。 [WCH 工具链索引](https://github.com/openwch/board_manager_files/blob/1ca9500eef50846b88af4a638a9bbc308b5d4b0d/package_ch32v_index.json)

## 分支保护（必需检查 + rebase 合并）

在仓库设置中将上述检查设为 required。以下命令用于分支保护和合并策略的一次性配置。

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

`contexts` 里的名字必须和作业的 `name` 完全一致。改动作业名称时，同步更新分支保护配置。

## PR 规则

开 PR、验证和合并时遵循[仓库协作规范](../AGENTS.md#拉取请求与持续集成)。用 [PR 模板](../.github/pull_request_template.md)记录目标工程、`defconfig`、构建命令、运行证据和未验证项。

## 本地复现

配置检查、ARM、宿主平台、Renode 和 CH582 的本地命令及前置条件见[回归脚本说明](../tool/test/README.md)。
