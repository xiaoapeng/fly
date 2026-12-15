# 使用 MCUboot 签名 APP

适用于已经移植 MCUboot、明确了 Flash 布局和信任公钥的工程。此组件只负责生成和核对未加密、无槽尾填充的标准签名镜像。它不会为板卡生成 Bootloader、安装升级或设置确认状态。未使用签名目标时，无须安装 imgtool 或配置密钥。

**下方地址仅用于说明映射关系。请勿将 Renode 示例或自动化测试夹具烧入实板。**

## 准备开发密钥

可在独立的 Python 环境中安装 [MCUboot 官方 imgtool](https://docs.mcuboot.com/imgtool.html)。以下 macOS 和 Linux 命令会生成一次性开发密钥，保存在工程目录之外。后续构建沿用同一份密钥。生产环境请单独配置发布密钥并让 Bootloader 信任对应公钥。

```sh
dev=$(mktemp -d)
python3 -m venv "$dev/tools"
"$dev/tools/bin/python" -m pip install imgtool==2.5.0
export FLY_MCUBOOT_IMGTOOL="$dev/tools/bin/imgtool"
export FLY_MCUBOOT_SIGNING_KEY="$dev/dev.pem"
"$FLY_MCUBOOT_IMGTOOL" keygen -t ecdsa-p256 -k "$FLY_MCUBOOT_SIGNING_KEY"
"$FLY_MCUBOOT_IMGTOOL" getpub -e pem -k "$FLY_MCUBOOT_SIGNING_KEY" -o "$dev/public.pem"
```

要在 Renode 中验证签名和启动日志，请保留当前终端的环境变量，继续阅读 [MCXN947 Core 0 只读启动示例](renode_mcxn947/README.md)。该示例用刚才导出的 `$dev/public.pem` 构建 BOOT，并将 BOOT 和 APP 的符号一起归档。

Windows 使用同名环境变量，将工具路径指向虚拟环境的 `Scripts\imgtool.exe`。若 `imgtool` 已在 PATH 中，可省略 `FLY_MCUBOOT_IMGTOOL`。构建时仅接受绝对路径指向的非加密 ECDSA P-256 PEM 私钥。不要把私钥复制到源代码、构建目录或交付包中。

## 声明签名目标

假定 Bootloader 占用前 64 KiB，主槽从 `0x10000` 开始，槽长 `0x30000`，槽头占用 `0x400`。此时 APP 的 ELF 首个加载地址应为 **`0x10400`**。请按实际板卡和 Bootloader 设置链接脚本。槽容量需要覆盖头、载荷、签名 TLV 和交换状态预留空间。示例使用 imgtool 默认的 128 个扇区上限。

在应用根目录的 `CMakeLists.txt` 中，保留 `fly_add_target_bin(fly_app)`，将原有的默认打包声明替换为以下内容。示例假定已备好与开发公钥匹配的 `boot.bin`。

```cmake
fly_add_mcuboot_image(signed_app TARGET fly_app VERSION 1.2.3+4
    HEADER_SIZE 0x400 SLOT_SIZE 0x30000 ALIGN 8)
fly_add_firmware_image(default IMAGE_NAME "${FLY_FIRMWARE_NAME}" CHIP "${FLY_BOARD_CHIP}"
    FIRMWARE_LIST "BOOT:1.0.0:0x0:0x10000:${CMAKE_CURRENT_SOURCE_DIR}/boot.bin"
    FIRMWARE_TARGETS "APP:0x10000:signed_app")
fly_add_firmware_image(app-release IMAGE_NAME "${FLY_FIRMWARE_NAME}" CHIP "${FLY_BOARD_CHIP}"
    FIRMWARE_TARGETS "APP:0x10000:signed_app")
```

在已启用 J-Link 的工程中执行 `./build.sh make_img --via jlink` 导出双分区包，再执行 `./build.sh make_img app-release --no-export` 生成单分区包。Windows 用 `build.bat`。两个包引用同一个签名目标。输入、版本、布局和公钥未变且本地缓存验签通过时，复用原签名字节。清理构建目录再签名可能改变文件摘要，因此 **OTA 应直接取指定归档中的 `APP.signed.bin`**。

## 复用与排错

- 再次导出时执行 `./build.sh make_img --via jlink --artifact <manifest.json>`。导出端用 imgtool 和归档内的公钥验签，无须私钥。离线包使用者无须安装 imgtool。归档公钥用于一致性检查，设备仍需使用自己信任的公钥。
- 报告版本错误时，请使用 `MAJOR.MINOR.REVISION+BUILD`，四段上限依次为 255、255、65535 和 4294967295。容量不足时请核对两槽布局和状态区。不要删去签名或截断镜像。
- 验签失败时先查明文件或公钥是否被替换。确认构建缓存损坏后，可删除构建目录中对应的 `signed_app.signed.bin` 再打包。已交付的归档请从可信备份恢复。
