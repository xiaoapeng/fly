# 使用 MCUboot 签名 APP

适用于已经移植 MCUboot、明确了 Flash 布局和信任公钥的工程。此组件只负责生成和核对未加密、无槽尾填充的标准签名镜像。它不会为板卡生成 Bootloader、安装升级或设置确认状态。未使用签名目标时，无须安装 imgtool 或配置密钥。

**下方地址仅用于说明映射关系。请勿将 Renode 示例或自动化测试夹具烧入实板。**

## 准备开发密钥

已有受信任的密钥对时，沿用原密钥即可。找不到私钥时先从受控备份恢复。**新密钥无法恢复原有设备的信任。** 只有在建立新的签名关系时才运行 `keygen`。以下示例供开发使用，发布密钥请按团队的密钥管理流程保管。

### 安装工具

若 [MCUboot 官方 imgtool](https://docs.mcuboot.com/imgtool.html) 2.5.0 已在 PATH 中，可跳过这一步。也可以单独安装并指定可执行文件。以下命令在 FLY SDK 根目录执行。

macOS 和 Linux 使用以下命令。

```sh
python3 -m venv "$HOME/fly-imgtool"
"$HOME/fly-imgtool/bin/python" -m pip install imgtool==2.5.0
export FLY_MCUBOOT_IMGTOOL="$HOME/fly-imgtool/bin/imgtool"
```

Windows 命令提示符使用以下命令。

```bat
python -m venv "%USERPROFILE%\fly-imgtool"
"%USERPROFILE%\fly-imgtool\Scripts\python.exe" -m pip install imgtool==2.5.0
set "FLY_MCUBOOT_IMGTOOL=%USERPROFILE%\fly-imgtool\Scripts\imgtool.exe"
```

### 首次生成密钥

父目录须已存在，输出目录须尚未创建。可以在 SDK、FLY 应用或 Git 工作树中生成，例如 `./fly.sh keygen --output ./dev-keys`。以下示例将密钥保存在用户主目录下。macOS 和 Linux 运行以下命令。

```sh
./fly.sh keygen --output "$HOME/fly-dev-keys"
```

Windows 命令提示符运行以下命令。

```bat
fly.bat keygen --output "%USERPROFILE%\fly-dev-keys"
```

**立即将未加密的 `private.pem` 安全地离线备份，限制访问。** `keygen` 不会修改 `.gitignore`。提交或发布前请检查暂存文件和交付包，防止误提交、公开或分享私钥。丢失全部副本后，无法再为仅信任该密钥的设备签发新固件。泄露后他人可能冒签固件，应按设备策略更换信任密钥。`public.pem` 可以交给 BOOT 维护者，使用前请通过可信渠道确认来源。

### 在当前终端选择签名密钥

`keygen` 不会修改配置，`make-img` 也不会自动生成或更换密钥。按输出提示将 `FLY_MCUBOOT_SIGNING_KEY` 设为私钥的绝对路径。已有密钥请换成原文件路径。

```sh
export FLY_MCUBOOT_SIGNING_KEY="$HOME/fly-dev-keys/private.pem"
```

```bat
set "FLY_MCUBOOT_SIGNING_KEY=%USERPROFILE%\fly-dev-keys\private.pem"
```

若使用 PowerShell，请用 `$env:FLY_MCUBOOT_SIGNING_KEY = "$HOME\fly-dev-keys\private.pem"` 选择已有私钥。首次生成时使用 `.\fly.bat keygen --output "$HOME\fly-dev-keys"`。若工具未在 PATH 中，请先设置 `$env:FLY_MCUBOOT_IMGTOOL = "$HOME\fly-imgtool\Scripts\imgtool.exe"`。

要观察 Renode 启动日志，请保留当前终端，继续阅读 [MCXN947 Core 0 只读启动示例](../../templates/boards/frdm-mcxn947-core0/mcuboot/renode/README.md)。该示例将 `public.pem` 传给 BOOT 构建命令的 `--public-key`，并将 BOOT 和 APP 的符号一起归档。

## 声明签名目标

假定 Bootloader 占用前 64 KiB，主槽从 `0x10000` 开始，槽长 `0x30000`，槽头占用 `0x400`。此时 APP 的 ELF 首个加载地址应为 **`0x10400`**。请按实际板卡和 Bootloader 设置链接脚本。槽容量需要覆盖头、载荷、签名 TLV 和交换状态预留空间。示例使用 imgtool 默认的 128 个扇区上限。

在应用根目录的 `CMakeLists.txt` 中，保留 `fly_finalize_application()`，将它后面的 `fly_add_firmware_image(default TARGETS "${FLY_PACK_TARGET}")` 替换为以下内容。示例假定已备好与开发公钥匹配的 `boot.bin`。

```cmake
fly_add_mcuboot_image(signed_app TARGET fly_app VERSION 1.2.3+4
    HEADER_SIZE 0x400 SLOT_SIZE 0x30000 ALIGN 8)
fly_add_firmware_image(default IMAGE_NAME "${FLY_FIRMWARE_NAME}" CHIP "${FLY_BOARD_CHIP}"
    FIRMWARE_LIST "BOOT:1.0.0:0x0:0x10000:${CMAKE_CURRENT_SOURCE_DIR}/boot.bin"
    FIRMWARE_TARGETS "APP:0x10000:signed_app")
fly_add_firmware_image(app-release IMAGE_NAME "${FLY_FIRMWARE_NAME}" CHIP "${FLY_BOARD_CHIP}"
    FIRMWARE_TARGETS "APP:0x10000:signed_app")
```

在已启用 J-Link 的工程中执行 `./build.sh make-img --via jlink` 导出双分区包，再执行 `./build.sh make-img app-release --no-export` 生成单分区包。Windows 用 `build.bat`。两个包引用同一个签名目标。输入、版本、布局和公钥未变且本地缓存验签通过时，复用原签名字节。清理构建目录再签名可能改变文件摘要，因此 **OTA 应直接取指定归档中的 `APP.signed.bin`**。

## 复用与排错

- 再次导出时执行 `./build.sh make-img --via jlink --artifact <manifest.json>`。导出端用 imgtool 和归档内的公钥验签，无须私钥。离线包使用者无须安装 imgtool。归档公钥用于一致性检查，设备仍需使用自己信任的公钥。
- 报告版本错误时，请使用 `MAJOR.MINOR.REVISION+BUILD`，四段上限依次为 255、255、65535 和 4294967295。容量不足时请核对两槽布局和状态区。不要删去签名或截断镜像。
- 验签失败时先查明文件或公钥是否被替换。确认构建缓存损坏后，可删除构建目录中对应的 `signed_app.signed.bin` 再打包。已交付的归档请从可信备份恢复。

## 将 APP 绑定到 BOOT 布局

[双槽模板](../../docs/guides/mcuboot-workflow.md#查看启动与发布目标)使用 `BOOT_TARGET fly_boot` 读取工程内 BOOT 的签名参数。自定义 BOOT 需要显式提供参数时，在 `fly_add_mcuboot_image()` 中同时传入 `TRUSTED_PUBLIC_KEY`、`BOOT_TARGET`、`TRAILER_SIZE` 和 `LAYOUT <id>`。也可以由 BOOT 目标的 `FLY_MCUBOOT_LAYOUT` 属性提供 ID。两处都有声明时必须一致。省略整组参数时沿用独立签名流程。

ID 以 ASCII 字母或数字开头，后续可含字母、数字和 `_.:+-`，总长最多 128 字节。更改槽地址或其他不兼容的布局参数时应分配新 ID。新移植的 BOOT 需核对受签名保护的 TLV `0xA0`，其值为 ASCII 文本 `v1|ID|HEADER_SIZE|SLOT_SIZE|ALIGN|TRAILER_SIZE`，各数值以十进制字节数表示，无前导零，末尾无 NUL。生成签名文件后仍需在目标 BOOT 验证升级流程。

FRDM-MCXN947 使用 [offset 布局](../../templates/boards/frdm-mcxn947-core0/mcuboot/layout.json)。默认布局 ID 为 `fly:frdm-mcxn947-core0:offset`。[应用调整容量](../../docs/guides/mcuboot-workflow.md#配置分区大小)时，槽大小已包含在签名 TLV 中，移动主槽起点时另在 ID 后追加 BOOT 容量（如 `:boot-80`，单位 KiB）。仅 TLV 格式带版本号（`geometry-v1` 对应前缀 `v1|`）。从其他布局 ID 迁移时，先备份板上数据和签名密钥，使用原密钥重新生成工程，首次烧录完整的 BOOT + APP 包。确认新 APP 启动后再使用单独的 APP 包。旧 BOOT 无法识别新 TLV。

板卡适配可通过 `LAYOUT_PROFILE` 参数或 BOOT 目标的 `FLY_MCUBOOT_LAYOUT_PROFILE` 属性向签名工具传入布局描述。板卡在 `templates/boards/<板卡>/mcuboot/layout.json` 登记新布局，用 `tlv_format: "geometry-v1"` 选择上述格式。SDK 按布局 ID 提供板卡声明的参数。J-Link 单独写入签名 APP 时，使用已登记的 BOOT 地址核对板上的 BOOT 摘要。没有对应布局时，使用带 BOOT 的完整包或产品自己的升级通道。
