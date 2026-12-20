# 在 Renode 上观察 MCUboot 冷启动

适用范围是 FLY 的 FRDM-MCXN947 Core 0 模型。BOOT 每次从地址 0 启动，使用构建时提供的信任公钥验证主槽 APP。成功后设置 VTOR 和 MSP，跳到 APP 的复位向量。失败时保留 RTT 日志并停在 BOOT。没有读者时也能启动。

## 准备工程和公钥

在 macOS 或 Linux 上准备 Git、Python 3.8+、含 Newlib 的 Arm GNU Toolchain、CMake、Ninja 或 Make，以及 Renode。确保 PATH 中可用 `arm-none-eabi-gcc` 和 `arm-none-eabi-objcopy`。先按[准备开发密钥](../../../../../packages/mcuboot/README.md#准备开发密钥)生成或复用开发密钥对，并设置签名密钥路径。保留同一终端，以下命令从 FLY 仓库根目录执行。

```sh
export TRUSTED_PUBLIC_KEY="$HOME/fly-dev-keys/public.pem"
./fly.sh new mcx-signed --board frdm-mcxn947-core0 --template baremetal-nanosig --pack tool/renode
(cd ../fly-project/mcx-signed && ./build.sh build Release)
```

**已有工程注意**　生成器会把 Renode 工具包复制到工程内。仅切换 `FLY_ROOT` 不会更新这些文件，可能只显示 BOOT 或 APP 一路日志。请用新版 SDK 新建工程，或在保留本地修改的前提下，同步新工程的 `tools/packs/tool/renode/` 到原工程。

首次编译用于取得 SDK 打过补丁的 SEGGER RTT 7.88m 源码。若使用已有签名 APP，请从可信渠道独立确认 ECDSA P-256 公钥（PEM，首行为 `-----BEGIN PUBLIC KEY-----`），并将路径赋给 `TRUSTED_PUBLIC_KEY`。直接采用待验证归档内的公钥无法建立信任。

## 构建 BOOT

若存在多个 RTT 缓存目录，请从工程 `build/cmake/compile_commands.json` 找到 `SEGGER_RTT.c` 所在目录，用它替换下面的通配路径。

```sh
git clone --depth 1 --branch v2.5.0 https://github.com/mcu-tools/mcuboot.git ../mcuboot-2.5.0
git -C ../mcuboot-2.5.0 submodule update --init --depth 1 -- ext/mbedtls-3.6.0
python3 templates/boards/frdm-mcxn947-core0/mcuboot/renode/build.py \
    --mcuboot ../mcuboot-2.5.0 \
    --rtt dl/segger-rtt-*/package/segger-rtt \
    --public-key "$TRUSTED_PUBLIC_KEY" \
    --output ../fly-project/boot
```

`--mcuboot` 也可指向已有的干净检出。脚本检查提交 `725d63c9d5bc1bb572d802e7a768daf504186daf`，编译官方 single_loader、bootutil、TinyCrypt 和 Mbed TLS ASN.1 模块。构建 BOOT 无需 APP 或私钥。结果为 `boot.bin`、`boot.elf` 和 `boot.debug`，配套 ELF 保留 RTT 符号和 GNU debuglink。

## 关联 APP 和 BOOT

在 `../fly-project/mcx-signed/board/MCXN947_cm33_core0_flash.ld` 中，将 `TEXT_START` 和 `TEXT_SIZE` 的非 QSPI 分支分别改为 `0x00010400` 和 `0x0002FC00`。签名头占 0x400 字节，槽内还要为签名记录和交换状态留出空间，最终容量由 imgtool 检查。

在该应用的根 `CMakeLists.txt` 中保留 `fly_add_target_bin(fly_app)`，将原有的 `fly_add_firmware_image(default ...)` 替换为以下两条声明。

```cmake
fly_add_mcuboot_image(signed_app TARGET fly_app VERSION 1.2.3+4
    HEADER_SIZE 0x400 SLOT_SIZE 0x30000 ALIGN 8)
fly_add_firmware_image(default IMAGE_NAME "${FLY_FIRMWARE_NAME}" CHIP "${FLY_BOARD_CHIP}"
    FIRMWARE_LIST "BOOT:2.5.0:0x0:0x10000:${CMAKE_SOURCE_DIR}/../boot/boot.bin"
    EXTERNAL_SYMBOLS BOOT "${CMAKE_SOURCE_DIR}/../boot/boot.elf" "${CMAKE_SOURCE_DIR}/../boot/boot.debug"
    FIRMWARE_TARGETS "APP:0x10000:signed_app")
```

回到 FLY 仓库根目录执行以下命令，归档两个分区的 BIN、ELF 和调试符号，并运行 6 秒虚拟时间。

```sh
cd ../fly-project/mcx-signed
./build.sh make-img --no-export
./build.sh flash-run --via renode --duration-ms 6000
```

## 观察启动与拒绝

在 Renode 的 `templates/tools/renode/models/frdm-mcxn947-core0.repl` 模型中，将 `boot.bin` 加载到 0，签名 APP 加载到 0x10000，设置初始 `cpu VectorTableOffset 0`。APP 槽长 0x30000，头长 0x400，载荷向量表位于 0x10400。请勿用 ELF 覆盖已加载的签名字节。APP 必须保留模型 SRAM 顶部 64 KiB（0x20050000 到 0x20060000，右端不含），初始栈顶须 8 字节对齐并且不高于 0x20050000。

BOOT 的标准 SEGGER RTT 控制块固定在 0x20050000，读取上行通道 0。缓冲区为 1024 字节，满时跳过写入。APP 另有独立的控制块，可从 APP ELF 的 `_SEGGER_RTT` 符号取得。启动时可以实时读取，交接或拒绝后也可以读未消费的启动记录。已读记录和复位前的记录不会自动回放。

```text
[BOOT] MCUboot 2.5.0 starting
[BOOT] Checking primary slot 0x00010000
[BOOT] SHA-256 and ECDSA-P256 verified
[BOOT] APP version 1.2.3+4
[BOOT] Jumping to APP at 0x00010400
```

失败时出现 `[BOOT] Rejected:` 和原因，随后是 `[BOOT] Halted`。镜像头错误、读失败、摘要不符、未受信任的签名密钥、签名错误和无效向量分别报告。只有 MCUboot 完整遍历全部 TLV 后仍未找到 ECDSA 签名记录，才显示 `missing ECDSA-P256 signature`。已有签名但校验未通过时显示 `ECDSA-P256 signature verification failed`。MCUboot 遍历 TLV 时返回错误会显示 `image TLV scan failed`，可先检查签名记录的长度和边界。若底层明确报告主槽读取失败，则保留 `primary slot read failed`。无法确认失败阶段时显示 `image validation failed`。只有验签成功才显示版本，向量检查失败时仍会拒绝交接。

可从 SDK 根目录运行 `python3 tools/tests/check_mcuboot_rtt.py --mcuboot ../mcuboot-2.5.0` 做独立回归。它还需要 Renode、imgtool 2.5.0 和 FLY 工程构建环境。测试使用临时开发密钥和独立应用，读取两个控制块验证交接或拒绝。

## 模型边界

- 使用固定版本的单主槽 EC256 配置。MCUboot 的错误钩子提供头部错误信息。因上游没有逐项报告比较结果，本例用 GNU ld 的 `--wrap` 观察 TLV 遍历、摘要比较、公钥查找和验签的真实返回值，并原样返回。最终判定仍由 `boot_go` 完成。更换配置、版本或启用 LTO 需重新验证观察点。
- 从 0x2005FFF0 起的四个 32 位字分别记录阶段、成功读取次数、写尝试和擦除尝试。1 为启动，2 为验证中，3 为准备交接，0xE1 为头部预检失败，0xE2 为上游校验失败，0xE3 为向量无效，0xEE 和 0xEF 为断言与异常。
- 仅支持模型冷启动。BOOT 不启用定时器或中断，后端拒绝写擦。未覆盖实板、升级、回滚、掉电恢复或硬件信任根。Renode 1.17.0 在 APP 启动后可能报告 NonsecureAccessControl 权限警告，本例未验证 TrustZone。
