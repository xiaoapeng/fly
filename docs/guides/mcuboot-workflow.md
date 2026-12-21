# 创建带 MCUboot 的应用

`--mcuboot` 为 **FRDM-MCXN947 Core 0** 的 `baremetal`、`baremetal-nanosig` 或 `freertos-nanosig` 工程生成 Bootloader 和签名 APP，并自动选择 J-Link 和 RTT。需要 Shell 下发固件时，选择 NanoSig 模板和 `--pack support/mcuboot-shell`。不选择 MCUboot 相关功能包时生成普通应用。普通应用生成原生 BIN 和 HEX，构建时无须 MCUboot、签名工具和密钥。

## 创建工程并准备开发密钥

准备包含 Newlib 的完整 Arm GNU Toolchain。实板烧录还需准备 [J-Link 环境](first-run-environment.md#jlink)。如需 J-Link 离线 ZIP，按环境指南用 Git LFS 取齐 SDK 随附的工具。首次生成和构建可能需要联网安装 Python 工具、下载固件依赖。从 SDK 根目录运行以下命令。要使用 FreeRTOS，请把 `--template baremetal-nanosig` 换成 `--template freertos-nanosig`。

```sh
./fly.sh new signed-demo --board frdm-mcxn947-core0 --template baremetal-nanosig --mcuboot
cd ../fly-project/signed-demo
```

Windows 命令提示符使用以下命令，后续在应用目录用 `build.bat` 替换 `./build.sh`，用 `py` 替换 `python3`。

```bat
fly.bat new signed-demo --board frdm-mcxn947-core0 --template baremetal-nanosig --mcuboot
cd ..\fly-project\signed-demo
```

也可以运行 `./fly.sh new`，选择板卡和支持的模板，再勾选 **MCUboot (BOOT + signed APP)**。要执行下文的烧录和日志命令，在菜单中同时勾选 J-Link。普通 MCUboot 工程可在 `menuconfig` 关闭 RTT，Shell 示例必须保留 RTT。

**用 Renode 验证启动**　安装 Renode 1.17.0 并让 `renode` 在 PATH 中可用。从 SDK 根目录运行以下命令，无需连接探针。

```sh
./fly.sh new signed-sim --board frdm-mcxn947-core0 --template baremetal-nanosig --mcuboot --pack tool/renode
cd ../fly-project/signed-sim
./build.sh make-img --no-export
./build.sh flash-run --via renode --duration-ms 4200
./build.sh log --via renode
```

在实时输出和日志回放中依次检查 BOOT 验签成功、跳转到 APP 和连续的 `heartbeat`。仿真每次都从空白机器启动，请使用完整包。调试时可选 APP 符号，启动仍从 BOOT 开始。该板卡的启动模型没有实现 Flash 控制器。存储擦写、OTA 升级和回滚仍需实板验收。

**只生成签名归档**　使用 `--mcuboot --no-tools`，在应用根目录执行 `./build.sh make-img`。检查 `image/Release/` 下的归档包含 BOOT 和签名 APP。此组合不生成 J-Link ZIP，也没有探针烧录和日志命令。

- 默认情况下，生成器为此工程创建 ECDSA-P256 开发密钥。私钥位于已加入忽略规则的 `.fly-dev-keys/private.pem`，用于本机测试。**立即安全离线备份未加密的私钥。** 提交或发布前检查交付内容，以免泄露私钥。
- 若在生成之前已把 `FLY_MCUBOOT_SIGNING_KEY` 设为现有未加密 ECDSA-P256 私钥的绝对路径，生成器会导出并固定对应公钥。之后签名时也应提供原私钥。BOOT 从应用的 `boot/public.pem` 获取信任公钥，安装包和历史归档可以保存公钥。生成新私钥无法恢复原有设备的签名信任。
- 项目使用官方 `imgtool==2.5.0`。缺少工具且启用了自动设置时，生成器会把它装进 SDK 的 `.venv`。离线环境可提前安装相同版本，再用 `FLY_MCUBOOT_IMGTOOL` 提供可执行文件的绝对路径。 [工具安装与配置](../../packages/mcuboot/README.md#安装工具) · [imgtool 官方说明](https://docs.mcuboot.com/imgtool.html)

## 查看启动与发布目标

应用根 `CMakeLists.txt` 依次引入 APP、BOOT，再签名和打包。APP 和 BOOT 在各自的子目录中创建目标、绑定分区并设置版本。

```cmake
add_subdirectory(app .app)
add_subdirectory(boot)

fly_add_mcuboot_image(app_signed TARGET fly_app BOOT_TARGET fly_boot)
fly_add_firmware_image(default TARGETS fly_boot app_signed)
fly_add_firmware_image(app-only TARGETS app_signed)
```

在 `app/CMakeLists.txt` 中，`target_link_libraries(fly_app PRIVATE fly::board fly::packages fly::mcuboot-app)` 显式引入启动确认和板级适配。启用升级时还会编入升级接口。按需链接组件时只替换 `fly::packages`。

[boot/CMakeLists.txt](../../templates/features/mcuboot/CMakeLists.txt) 创建 `fly_boot`，通过 `fly_configure_mcuboot()` 配置板卡适配和信任公钥 `boot/public.pem`。`app_signed` 读取 `fly_app` 的分区和版本以及 `fly_boot` 的布局和信任配置。`default` 和 `app-only` 复用这份签名镜像。

在 [boot/main.c](../../templates/features/mcuboot/main.c) 的 `board_boot_run()` 前添加启动逻辑。新增源码可在 `boot/CMakeLists.txt` 中用 `target_sources(fly_boot PRIVATE product.c)` 加入。进入 `main()` 时已完成 BOOT 的数据段初始化和日志准备，尚未执行 APP 的板卡初始化或启动调度器。保留末尾的 `board_boot_run()`，由它处理升级、回滚、镜像校验和跳转。若 `main()` 返回，BOOT 停机。更改 BOOT 代码后重新生成并安装完整包，再用匹配该 BOOT 的 APP 单包。

## 配置分区大小

在应用根目录编辑 [`partitions.json`](application-workflow.md#配置应用存储分区)，运行 `./build.sh partitions` 查看地址和容量。默认文件如下。

```json
{
  "boot": "64K",
  "slot": "auto",
  "storage": []
}
```

FRDM 的两个 Bank 各有 1024 KiB。先扣除第一个 Bank 的 BOOT，再从第二个 Bank 扣除一个 8 KiB 交换扇区和全部存储区。`auto` 取两边剩余容量的较小值，主次槽镜像区始终等大。下表结束地址不包含在分区内。

| 区域 | 地址范围 | 容量 |
| --- | --- | ---: |
| BOOT | `0x000000–0x010000` | 64 KiB |
| 主槽 | `0x010000–0x100000` | 960 KiB |
| offset 交换扇区 | `0x100000–0x102000` | 8 KiB |
| 次槽镜像区 | `0x102000–0x1F2000` | 960 KiB |
| 尾部未分配 | `0x1F2000–0x200000` | 56 KiB |

每个镜像区末尾保留 8 KiB 状态区。默认签名镜像上限为 952 KiB，含 1 KiB 头和签名等元数据。增加 64 KiB 参数区和 128 KiB 日志区后，自动槽容量为 824 KiB。也可显式指定 `"slot": "704K"`，超出任一 Bank 可用空间时配置失败。构建后可在 `build/cmake/mcuboot/layout.json` 核对签名使用的字节数。

**迁移前先备份签名私钥和板上数据。** 默认不再为其他核预留空间。从 704 KiB 布局迁移时，新增占用区为 `[0xC0000, 0x100000)` 和 `[0x1B2000, 0x1F2000)`。从更早的 192 KiB 布局迁移时，新增占用从 `0x40000` 和 `0x132000` 开始。先迁出这些范围内的内容。改变 BOOT 或槽容量后，使用原密钥重新构建，准备已擦除的交换状态区并首次安装完整 BOOT + APP，不能只下发 APP。

## 首次构建与烧录

默认签名版本为 `1.0.0+0`，格式为 `MAJOR.MINOR.REVISION+BUILD`。在应用目录运行 `./build.sh make-img`，生成包含 BOOT 和 APP 的通用包及 J-Link 离线 ZIP。也可以在配置后分别构建 `fly_boot` 和 `fly_app`，例如 `cmake --build build/cmake --target fly_boot`。

从普通工程切换到 MCUboot 时，使用完整的 `default` 包。首次安装前按产品的烧录流程准备主槽和次槽，确保交换状态区已擦除。J-Link 直烧按归档地址写入分区，不额外清理槽尾。切回普通应用时，在普通工程中运行 `./build.sh make-img` 和 `./build.sh flash-run --via jlink`。再次启用 MCUboot 时使用完整包。

**以下命令会写入并复位连接的目标板。** 核对板卡、探针和供电，在一块已准备好重新烧录的开发板上执行。

```sh
./build.sh flash-run --via jlink
./build.sh log --via jlink
```

`./build.sh log --via jlink` 默认读取 APP 的 RTT。纯裸机启动后输出 `boot ok`。NanoSig 工程首次启动时可看到 `[APP] MCUboot version 1.0.0+0 state=confirmed`。选用 Shell 升级包时，也可以在当前终端输入 `fw status` 查询运行版本和确认状态。重新烧录或启动另一个读取工具前，先退出当前读取工具，释放探针。

要查看 BOOT 的启动、安装、回退或拒绝原因，请解压 `image/<构建类型>/` 下与板上固件匹配的 J-Link ZIP。在解压目录运行 `./log.sh --partition BOOT`，查看 APP 时改用 `./log.sh --partition APP`。Windows 使用 `log.bat --partition BOOT` 或 `log.bat --partition APP`。每次读取都会追加到解压目录的 `log.txt`。仅含 APP 的包没有 BOOT 符号。

生产或其他离线工位可解压 J-Link ZIP，按原包直接烧录。该工位无须配置 FLY、imgtool 或签名私钥。 [J-Link 离线包](application-workflow.md#使用-j-link-离线包)

## 同一次发布的交付方式

| 用途 | 使用的产物 |
| --- | --- |
| 首次安装 | `default` 发布包含 BOOT、签名 APP 及其调试符号。MCXN947 模板把镜像布局标识纳入了 APP 签名校验。 |
| 开发调试 | 在装有匹配 BOOT 的板上，运行 `./build.sh make-img app-only` 和 `./build.sh flash-run app-only --via jlink`，仅替换主槽 APP。调试时使用该 APP 对应的 ELF。 |
| 产品升级 | 从指定发布归档取出 `APP.signed.bin`，原样交给下载服务或更新接口。设备只消费标准 MCUboot 镜像。 |

`default` 与 `app-only` 共用一个签名目标。要发布同一版本的多份产物，保留同一次构建及缓存，并对照两个清单中 APP 的 `bin.sha256`。重复签名可能改变文件摘要，请直接复用已发布归档的签名字节。直接烧录主槽会跳过试启动。工程和离线烧录校验待写的文件，APP-only 还会读取板上 BOOT 核对摘要。两条入口都按归档执行写入，设备正在升级时请先用当前应用的升级接口查询状态，按需要完成确认或回退。

修改对应 `fly_target_partition()` 调用中的 `VERSION` 参数，修改后重新运行 `./build.sh make-img`。

- `app/CMakeLists.txt` 中的 APP 版本默认是 `1.0.0+0`，使用 `MAJOR.MINOR.REVISION+BUILD`。完整包和 APP 单包共用这个签名镜像版本。
- `boot/CMakeLists.txt` 中的 BOOT 版本默认是 `1.0.0`，使用三段数字。它标记完整包中的 BOOT 发布版本，仅修改该值不会改变 BOOT 二进制或 MCUboot 上游版本。

自动化发布可用环境变量 `FLY_APP_VERSION`覆盖签名 APP 版本。构建目录会缓存该值，撤销环境变量后继续使用上次配置的版本。发布前核对本次生成的 `manifest.json` 中 APP 分区的 `version`。

```sh
FLY_APP_VERSION=2.0.0+0 ./build.sh make-img
```

```bat
set "FLY_APP_VERSION=2.0.0+0"
build.bat make-img
```

要恢复 `app/CMakeLists.txt` 中的版本，先清除环境变量（在 POSIX Shell 执行 `unset FLY_APP_VERSION`，在 Windows 命令提示符执行 `set "FLY_APP_VERSION="`）。在已有构建目录的应用根目录执行 `cmake -S . -B build/cmake -U FLY_APP_VERSION`，再运行打包命令。默认模板的 APP 版本应恢复为 `v1.0.0+0`。

## 试启动、确认和回退

创建演示工程时用 `./fly.sh new signed-demo --board frdm-mcxn947-core0 --template baremetal-nanosig --pack support/mcuboot-shell`。这个包会同时选择 MCUboot，生成 RTT 控制台和 `fw_send.py`。用完整 `default` 包安装 V1 后，另行构建 V2，取新包里的 `APP.signed.bin`。

用 Git LFS 取齐 SDK 工具。在 V1 的应用目录运行 `./build.sh log --via jlink`，记下窗口中 `RTT session:` 后的会话名。保持窗口打开，在另一个终端的 V1 应用目录运行下面的命令。将 `12345` 替换为会话名。Windows 使用 `build.bat` 和 `py`。

```sh
python3 fw_send.py --shell-session 12345 /path/to/APP.signed.bin
```

脚本与键盘共用原来的 RTT 会话，板端命令回显、应答和日志继续显示在原窗口。键盘留着半行时，脚本等到该行提交或取消再继续。Flash 擦写时，Shell 依次处理已经提交的命令。`PATH` 中的 `rtt-shell` 优先于 SDK 工具，手动指定时分别用 `log` 的 `--tool rtt-shell=PATH` 和脚本的 `--rtt-shell PATH`。

要自动试启动，在命令中加 `--activate`。传入候选归档目录中的 `APP.signed.bin`，同时保留该目录的 `manifest.json` 和 `symbols/`。脚本在下发前检查归档和 APP 的 RTT 地址，收到 `pending` 后只复位一次，再让原窗口切到候选 APP 的 RTT 地址。看到目标版本依次报告 `trial` 和 `confirmed` 后，脚本退出码为 `0`。自检未通过时可在检查状态后复位，验证 BOOT 回退。

默认只下发和验签，结束时显示 `ready` 并打印试启动和复位命令。中断传输后，可用 `fw status` 查询状态，用 `fw abort` 放弃暂存镜像。

1. 在设备 Shell 中执行脚本打印的 `fw test` 命令，收到 `OK` 并看到 `state=pending` 后，再执行脚本打印的 `fw reset` 命令。**复位命令只发一次。** 设备可能在主机读到应答（ACK）前复位。即使没有收到 ACK，也不要重发，以免在新 APP 确认前再次复位而触发回退。
2. 重新连接 RTT。若新 APP 的 RTT 地址有变化，请在发布 V2 的应用目录重新运行 `./build.sh log --via jlink`。新 APP 在应用事件循环中自检并确认。**重连后核对目标版本号和 `state=confirmed`，两者都符合才算升级完成。** 如果新 APP 也带有演示 Shell，可用 `fw status` 再次查询。

试验回退时，用一个自检不通过的候选版本执行同样的下发。试启动后再次复位，BOOT 应恢复上一个确认过的版本。默认模板的 `board_boot_self_test()` 检查向量表和镜像头。

从旧邮箱工程切换时，在独立目录生成相同板卡和 APP 类型的新工程，沿用原签名密钥并迁入业务源码。用完整 `default` 包替换设备上的 BOOT 和 APP。

## 接入产品和验收恢复

**确认试运行**　NanoSig 模板的 [`app/biz/boot_confirm.c`](../../templates/apps/shared/nanosig/app/biz/boot_confirm.c) 在事件循环启动后调用 `board_boot_confirm()`，无需启用接收器或 Shell。产品可引入 `<board/boot.h>` 并定义 `bool board_boot_self_test(void)`，在必要外设、持久化数据及关键业务满足条件后返回 `true`。NanoSig 定期重试自检。纯裸机模板在 `app/main.c` 初始化后尝试确认，自检未就绪时调用 `board_boot_wait_retry()` 等待事件并重试。保持中断开启，避免在自检和等待之间消费事件，这样自检返回前后到达的一次中断也能触发重试。若就绪条件随时间变化，应用须提供定时或外设中断来唤醒主循环。钩子应允许重复调用。[上游试启动与交换规则](https://docs.mcuboot.com/design.html#boot-swap-types)

**接入自定义传输**　启用 `CONFIG_BOARD_UPDATE`，引入 [`<board/update.h>`](../../templates/boards/shared/boot-api/include/board/update.h)。在应用上下文中串行调用[启动与接收接口](../reference/template-api.md#mcuboot-启动与固件接收)。

1. 首次接收前调用 `board_update_init()`，用 `board_update_get_state()` 检查初始化是否失败。重复初始化会清空进度。
2. 正常启动时将完整签名文件的字节数和 SHA-256 摘要传给 `board_update_begin()`，用 `board_update_write()` 按偏移顺序写入，最后调用 `board_update_finish()` 校验。每一步都应检查返回值，只有 `BOARD_FW_OK` 才继续。用 `board_update_get_info()` 读取接收进度。
3. 调用 `board_update_request_trial()` 成功后，接收器回到空闲，`board_boot_get_state()` 返回 `BOARD_BOOT_PENDING`。保存必要数据后调用 `<board/board.h>` 声明的 `board_reset()`。待重启和试运行期间，`board_update_abort()` 不能撤销试启动。

**发布与恢复**

- 模板的私钥仅用于开发。正式发布使用受控的生产密钥或签名服务，BOOT 构建使用对应的可信公钥。使用外部签名服务时，需要自行接入该服务并按本项目的槽布局生成标准签名镜像。给烧录和交付工位提供已验证的产物，私钥只保留在受控的签名环境。提前设计密钥备份、替换与设备信任迁移方案。 [上游签名与公钥管理](https://docs.mcuboot.com/imgtool.html)
- 产品的持久化区域须与 BOOT、主槽、次槽和交换状态区分开。迁移或更改布局前先备份数据并核对擦除范围。 [从普通工程迁移](sdk-setup-upgrade.md#迁移到-mcuboot-工程)

CI 核对生成、编译、签名和归档产物。试启动及回退用实板上的版本、确认状态和 RTT 记录验收。将脚本复位试验与切断电源的试验各自记录。使用专用测试板，并在每次掉电前写入可读回核对的持久化测试数据。

| 断电时机 | 上电后核对 |
| --- | --- |
| 下载候选 APP | 未完成的候选镜像未进入试启动；已确认版本和持久化测试数据可读回。 |
| 安装候选 APP 的槽交换 | BOOT 恢复交换，最后的启动状态符合试启动规则；记录版本、确认状态和持久化数据。 |
| 未确认版本的回退交换 | BOOT 恢复回退，启动最后一次确认的版本，并保留持久化测试数据。 |

另在设备空闲时验证签名错误、文件损坏、镜像过大或布局不兼容的候选镜像，核对错误原因并读回已确认版本和持久化数据。分别在待试启动和试运行状态验证重复升级被拒绝。

## 历史归档与无私钥导出

当前 SDK 仍可读取、导出兼容格式的历史归档。只发布签名 APP 时，J-Link 直烧要求归档绑定对应的 BOOT，并核对板上 BOOT。历史未绑定 APP-only 仍可导出，烧录请使用与原镜像匹配的发布流程。若迁移到当前模板，请用原信任密钥生成匹配的 `app-only` 包，或在确认允许替换 BOOT 后使用完整包。

**离线 ZIP 带有导出时的启动脚本。** 从历史归档重新导出可使用当前的文件校验和直烧流程。如果当前 SDK 缺少 J-Link 模板包，请恢复同版本的 `templates/tools/jlink/` 和 Git LFS 资源，再重试烧录或导出。

在带 J-Link 的兼容工程里，选择已发布第 3 版归档的 `manifest.json`，例如从原通用 ZIP 完整解压后取得清单。用下面的命令重新导出，保留该包的工件身份、签名字节和对应调试符号。

```sh
./build.sh make-img --via jlink --artifact /path/to/manifest.json
```

导出端仍需 imgtool 2.5.0 校验签名，所需验证公钥随归档保存。接收方可按重新导出的离线 ZIP 内的引导操作。第 1、2 版归档应使用当时兼容的 SDK 和工程复用，或由原工程重新构建、第 3 版重新归档。 [固件格式迁移](sdk-setup-upgrade.md#更新固件包声明)
