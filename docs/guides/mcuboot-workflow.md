# 创建带 MCUboot 的应用

`--mcuboot` 为 **FRDM-MCXN947 Core 0** 的 `baremetal-nanosig` 或 `freertos-nanosig` 工程生成 Bootloader、签名 APP 和双槽升级示例，并自动选择 J-Link 和 RTT。创建时省略该选项可继续生成普通应用。普通应用生成原生 BIN 和 HEX，构建时无须 MCUboot、签名工具和密钥。

## 创建工程并准备开发密钥

准备包含 Newlib 的完整 Arm GNU Toolchain 和 [J-Link 环境](first-run-environment.md#jlink)。如需 J-Link 离线 ZIP，按环境指南用 Git LFS 取齐 SDK 随附的工具。首次生成和构建可能需要联网安装 Python 工具、下载固件依赖。从 SDK 根目录运行以下命令。要使用 FreeRTOS，请把 `--template baremetal-nanosig` 换成 `--template freertos-nanosig`。

```sh
./fly.sh new signed-demo --board frdm-mcxn947-core0 --template baremetal-nanosig --mcuboot
cd ../fly-project/signed-demo
```

Windows 命令提示符使用以下命令，后续在应用目录用 `build.bat` 替换 `./build.sh`，用 `py` 替换 `python3`。

```bat
fly.bat new signed-demo --board frdm-mcxn947-core0 --template baremetal-nanosig --mcuboot
cd ..\fly-project\signed-demo
```

也可以运行 `./fly.sh new`，选择板卡和支持的模板，再勾选 **MCUboot (BOOT + signed APP, J-Link)**。MCUboot 工程使用 J-Link，生成器会拒绝搭配 Renode 或 `--no-tools`。

- 默认情况下，生成器为此工程创建 ECDSA-P256 开发密钥。私钥位于已加入忽略规则的 `.fly-dev-keys/private.pem`，用于本机测试。**立即安全离线备份未加密的私钥。** 提交或发布前检查交付内容，以免泄露私钥。
- 若在生成之前已把 `FLY_MCUBOOT_SIGNING_KEY` 设为现有未加密 ECDSA-P256 私钥的绝对路径，生成器会导出并固定对应公钥。之后签名时也应提供原私钥。BOOT 从应用的 `mcuboot/public.pem` 获取信任公钥，安装包和历史归档可以保存公钥。生成新私钥无法恢复原有设备的签名信任。
- 项目使用官方 `imgtool==2.5.0`。缺少工具且启用了自动设置时，生成器会把它装进 SDK 的 `.venv`。离线环境可提前安装相同版本，再用 `FLY_MCUBOOT_IMGTOOL` 提供可执行文件的绝对路径。 [工具安装与配置](../../package/mcuboot/README.md#安装工具) · [imgtool 官方说明](https://docs.mcuboot.com/imgtool.html)

## 首次构建与烧录

默认签名版本为 `1.0.0+0`，格式为 `MAJOR.MINOR.REVISION+BUILD`。在应用目录运行 `./build.sh make-img`，生成包含 BOOT 和 APP 的通用包及 J-Link 离线 ZIP。也可以在配置后分别构建 `fly_boot` 和 `fly_app`，例如 `cmake --build build/cmake --target fly_boot`。

**迁移前先核对数据布局并备份。** 本示例占用 BOOT 和主槽 `[0x0, 0x40000)`，升级时还会使用次槽 `[0x100000, 0x132000)`。如果普通工程在这些区域保存了配置、校准值或其他持久化数据，先迁移数据再烧录。工具不能自动区分旧程序与业务数据。

从普通工程切换到 MCUboot 时，使用完整的 `default` 包。工程烧录和新导出的 J-Link 离线包都会检查当前程序和两槽状态。仅当目标明确运行普通 FLY 程序、次槽无待安装标志且主槽最后一个 8 KiB 扇区有残留时，工具会在写入新镜像前将 `[0x3e000, 0x40000)` 这一个扇区恢复为全 `FF`，并读回全部 8192 字节核对。为避免跳过空白数据，此操作需要 J-Link 支持 [SetDisableSkipBlankDataOnProg](https://kb.segger.com/J-Link_Command_Strings#SetDisableSkipBlankDataOnProg)。如果命令失败或校验未通过，请检查 J-Link 版本和板卡状态后再试。这一步不会整片擦除，空白扇区无需处理。

如需切回普通应用，先确认当前版本或完成回退，待状态恢复为 `confirmed`，再在普通工程中运行 `./build.sh make-img` 和 `./build.sh flash-run`。切回后以地址 0 的有效启动向量识别普通程序，无须手动清除旧 APP 头或重刷整片。再次启用 MCUboot 时仍使用完整包。

重刷已识别的普通 FLY 应用时，普通 APP 包仍可在这些地址保存业务数据。迁入 MCUboot 前应按新布局迁移数据。如果次槽尾部已有内容，J-Link 会提示核对布局和备份数据后再继续。自定义启动向量超出当前工具的识别范围时，工具会拒绝状态无法确认的写入。

**以下命令会写入并复位连接的目标板。** 核对板卡、探针和供电，在一块已准备好重新烧录的开发板上执行。

```sh
./build.sh flash-run
./build.sh log
```

`./build.sh log` 默认读取 APP 的 RTT。首次启动时可看到 `[APP] MCUboot version 1.0.0+0 state=confirmed`。如果错过了启动消息，按 Ctrl+C 退出，然后用 `python3 mcuboot.py status` 查询运行版本和确认状态。切换日志、烧录或升级前都要先退出当前读取工具，释放探针。

要查看 BOOT 的启动、安装、回退或拒绝原因，请解压 `image/exports/jlink/default/` 下与板上固件匹配的 J-Link ZIP。在解压目录运行 `./log.sh --partition BOOT`，查看 APP 时改用 `./log.sh --partition APP`。Windows 使用 `log.bat --partition BOOT` 或 `log.bat --partition APP`。每次读取都会追加到解压目录的 `log.txt`。仅含 APP 的包没有 BOOT 符号。

生产或其他离线工位可解压 J-Link ZIP，按原包直接烧录。该工位无须配置 FLY、imgtool 或签名私钥。 [J-Link 离线包](application-workflow.md#使用-j-link-离线包)

## 同一次发布的交付方式

| 用途 | 使用的产物 |
| --- | --- |
| 首次安装 | `default` 发布包含 BOOT、签名 APP 及其调试符号。MCXN947 模板把镜像布局标识纳入了 APP 签名校验。 |
| 开发调试 | 在装有匹配 BOOT 且 APP 已确认、无升级事务的板上，运行 `./build.sh make-img app-only` 和 `./build.sh flash-run app-only`，仅替换主槽 APP。调试时使用该 APP 对应的 ELF。 |
| 产品升级 | 从指定发布归档取出 `APP.signed.bin`，原样交给下载服务或更新接口。设备只消费标准 MCUboot 镜像。 |

`default` 与 `app-only` 共用一个签名目标。要发布同一版本的多份产物，保留同一次构建及缓存，并对照两个清单中 APP 的 `bin.sha256`。重复签名可能改变文件摘要，请直接复用已发布归档的签名字节。直接烧录主槽会跳过试启动流程。烧录器在待试启动、试运行或状态未知时会拒绝继续写入，先完成确认或回退。

新发布可以在同一终端指定版本。构建目录会缓存该值。若有多个终端或构建目录，请显式核对每次发布的版本。

```sh
FLY_MCUBOOT_VERSION=2.0.0+0 ./build.sh make-img
```

```bat
set "FLY_MCUBOOT_VERSION=2.0.0+0"
build.bat make-img
```

## 试启动、确认和回退

生成工程自带 `mcuboot.py` 和经 J-Link 的演示下载通道。运行脚本的 Python 和 J-Link 动态库须使用匹配的架构。自动查找失败时，用 `JLINK_LIBRARY` 指定共享库绝对路径。多探针环境可用 `python3 mcuboot.py --serial <探针序列号> status` 选择开发板。

从首次安装且状态为 `confirmed` 的 V1 开始。每次构建成功后再继续。未传入镜像路径时，`upgrade` 读取本应用最近发布的 `default` 包。测试历史版本或有并行打包时，给 `upgrade` 传入指定归档的 `APP.signed.bin`。

```sh
python3 mcuboot.py status
FLY_MCUBOOT_VERSION=2.0.0+0 ./build.sh make-img
python3 mcuboot.py upgrade
python3 mcuboot.py confirm
python3 mcuboot.py reset
python3 mcuboot.py status
FLY_MCUBOOT_VERSION=3.0.0+0 ./build.sh make-img
python3 mcuboot.py upgrade
python3 mcuboot.py reset
python3 mcuboot.py status
```

逐步核对版本和状态。V2 首次升级后应处于 `trial`，自检通过、显式确认和复位后应为 V2 `confirmed`。V3 试启动后直接复位，预期回到已确认的 V2。也可以先用 `download [APP.signed.bin]` 验证并暂存镜像，再用 `request-test` 请求试启动并复位。

查看 [FRDM-MCXN947 实板 RTT 截图](images/mcuboot-mcx-rtt.png)。BOOT 的 `Installing trial image` 表示正在安装试启动镜像，`Restoring confirmed image` 表示正在恢复已确认的镜像。APP 最后输出 `2.0.0+0 state=confirmed`，表明已回到确认过的 V2。BOOT 和 APP 的日志分次读取，截图按读取顺序展示。

## 接入产品和验收恢复

- 演示通道位于 `app/biz/update.c` 和 `mcuboot.py`。用产品实际的网络或通信协议接收签名文件，调用 SDK 的 [更新接口](../../package/mcuboot/mcxn947/fly_update.h)。在应用上下文串行调用 `fly_update_begin`（完整文件的长度与 SHA-256）、`fly_update_write`（连续写入）、`fly_update_finish`（完整性和签名检查），通过后再请求试启动和复位。
- 应用接入自己的业务自检与确认时机。示例的默认自检只检查 APP 向量表和镜像头等启动条件。产品应在必要外设、持久化数据及关键业务满足条件后才调用 `fly_update_confirm`。下载失败、待试启动和试运行时应向用户提示当前状态。 [上游的试启动与交换规则](https://docs.mcuboot.com/design.html#boot-swap-types)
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

当前 SDK 仍可读取、导出兼容格式的历史归档。如果旧签名 APP 单独发布且未绑定 `offset-v1` 布局和对应的 BOOT，当前 SDK 和新导出的离线脚本会拒绝直接烧录到任何 MCX 板，包括普通应用板和空板。要复用原镜像，请使用对应版本的 SDK 和匹配的 BOOT。若迁移到当前模板，请用原信任密钥生成匹配的 `app-only` 包，或在确认允许替换 BOOT 后使用完整包。

**升级 SDK 不会更新已经发出的独立 J-Link 离线 ZIP。** 加入 MCUboot 保护前导出的旧包不会检查设备是否正在升级或回退。即使烧写普通 APP，也请先用当前 SDK 从原归档重新导出，再用于 MCUboot 设备。如果当前 SDK 缺少 J-Link 模板包，请恢复同版本的 `templates/tools/jlink/` 和 Git LFS 资源，再重试烧录或导出。

在带 J-Link 的兼容工程里，选择已发布第 3 版归档的 `manifest.json`，例如从原通用 ZIP 完整解压后取得清单。用下面的命令重新导出，保留该包的工件身份、签名字节和对应调试符号。

```sh
./build.sh make-img --via jlink --artifact /path/to/manifest.json
```

导出端仍需 imgtool 2.5.0 校验签名，所需验证公钥随归档保存。接收方拿到已包含升级状态检查的新离线 ZIP 后，可直接使用包内引导。第 1、2 版归档应使用当时兼容的 SDK 和工程复用，或由原工程重新构建、第 3 版重新归档。 [固件格式迁移](sdk-setup-upgrade.md#更新固件包声明)
