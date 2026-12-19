# FRDM-MCXN947 实板验收

使用一块允许重写 Flash 的 FRDM-MCXN947 测试板，通过 J-Link 连接 Core 0。准备 ARM GNU 工具链、J-Link Commander、J-Link GDB Server、交叉 GDB 和 `rtt-shell`。VS Code 用例还需要 Cortex-Debug。每次运行记录 SDK 提交、宿主平台、工具版本和测试板编号。同一个探针上的烧录、RTT 和调试按顺序执行。 [环境准备](../../docs/guides/application-workflow.md#准备环境)

## 1. 生成工程并发布 Debug 固件

在 SDK 根目录执行第一条命令，再进入生成工程。使用模板自带的 `defconfig`。

```sh
./fly.sh new board-smoke --board frdm-mcxn947-core0 --template baremetal --pack tool/jlink
cd ../fly-project/board-smoke
./build.sh loadconfig defconfig
./build.sh build Debug -j 2
./build.sh make-img --build-type Debug
./build.sh capabilities --build-type Debug
```

**通过条件**　构建生成 `build/cmake/fly_app` 和 `build/cmake/fly_app.bin`。`image/default/Debug/CURRENT.json` 指向的工件目录含 `manifest.json`、最终 `APP.bin` 和配对的符号文件，同级有 ZIP。清单中 `APP` 的起始地址为 `0x0`，容量为 2097152 字节，固件版本为 `v0.1.0`。保存清单及工具状态输出。 [打包说明](../../docs/guides/application-workflow.md#打包固件)

## 2. 烧录、复位并读取 RTT

```sh
manifest='/实际工件目录/manifest.json'
./build.sh flash-run --via jlink --artifact "$manifest"
./build.sh log --via jlink --build-type Debug
```

烧录成功后再开启 RTT。若未抓到启动输出，保持日志读取并按测试板的目标复位键。**通过条件**　烧录退出码为 `0`，输出的工件 ID、`APP` 地址及 SHA-256 与清单一致。归档中的 APP.bin 与构建生成的 fly_app.bin 逐字节一致，RTT 通道 0 输出 `boot ok`。保存烧录输出和 RTT 启动截图，然后结束日志读取。 [启动信号](../../docs/guides/application-workflow.md#检查启动日志)

## 3. 损坏的固件在烧录前被拒绝

断开探针，把用例 1 的工件目录复制到临时目录。只修改副本 `APP.bin` 的一个字节，保留文件长度和副本 `manifest.json`。用副本清单执行 `./build.sh flash-run --via jlink --artifact <副本清单路径>`。

**通过条件**　命令以非零退出并报告 `ARTIFACT_INVALID` 和最终 BIN 哈希或大小校验错误。输出中没有 J-Link Commander 的启动或烧录记录。保存终端输出，核对原归档 `APP.bin` 的 SHA-256 与原清单，然后重新连接探针。 [归档参数](../../docs/reference/cli.md#固件动作参数)

## 4. 附加当前固件并结束会话

完成用例 2、关闭 RTT，保留同一次 Debug 构建的符号。在应用目录运行 `./build.sh vscode Debug`，在 VS Code 选择 **FLY: jlink attach**。也可以运行 `./build.sh debug --via jlink --profile attach --build-type Debug` 并用 GDB 的 `bt` 查看调用栈。

**通过条件**　能够暂停 Core 0，调用栈可以解析到该工程的 `board_idle` 或 `main` 源码。停止调试后再次用同一配置附加成功。保存第一次源码与调用栈截图，以及第二次进入调试的记录。 [VS Code 调试](../../docs/guides/vscode-debugging.md#调试)

## 5. 探针断开后可以重新附加

退出所有 RTT 和 GDB 会话。断开探针的 USB，运行 `./build.sh debug --via jlink --profile attach --build-type Debug`。等待错误返回，重新连接探针。用同一命令再次运行，检查调用栈并退出 GDB。

**通过条件**　第一次以非零退出且没有进入 GDB 提示符，记录服务端错误或就绪超时。重连后可附加并正常退出。保留两次输出，用于区分连接失败和会话清理问题。

在 Windows 上使用 `fly.bat` 和 `build.bat`。`$manifest` 是 POSIX Shell 变量写法，其他终端中可直接使用带引号的清单绝对路径。

## 6. 擦除后立即回读和 OTA 数据保留

只在已备份且允许擦写的测试板上操作。在带 MCUboot Shell 的工程中设置 `"storage": [{"name":"params","size":"8K"},{"name":"logs","size":"8K"}]`，执行 `./build.sh partitions` 核对地址。使用[应用存储接口](../../docs/reference/template-api.md#应用存储接口)执行以下检查。

1. 向空白日志区最后 16 字节和参数区最前 16 字节写入不同标记。先读参数标记，再擦除参数区整扇区，立即从 CPU 回读同一地址。16 字节应全为 `FF`，重新写入应返回 16，日志标记应保持原值。连续重复两次。仅用探针查看 Flash 会漏掉 CPU 缓存中的旧值。
2. 保持布局不变，按[试启动确认和回退](../../docs/guides/mcuboot-workflow.md#试启动确认和回退)升级到可确认版本，再下发自检失败的版本。确认复位后回退，读回两个标记并与升级前比较。
3. 测试裸机确认时，让首次自检在返回 `false` 前触发一次中断，由处理函数设置就绪标志。关闭周期唤醒源，确认无需第二次中断即可完成确认，复位后仍运行该版本。
