# nsshell 命令行

`nsshell` 是独立的嵌入式 C 命令行库。FLY 默认通过 HTTPS 从公开仓库下载锁定的 Git 提交，在 SDK 的 `dl/` 复用源码。开发时可在应用的 Kconfig 配置中用 `PACKAGE_NSSHELL_GIT_REPOSITORY` 指向本地 Git 仓库，并用 `PACKAGE_NSSHELL_GIT_COMMIT` 指定提交。 [nsshell 仓库](https://github.com/xiaoapeng/nsshell)

1. 生成裸机 + nanosig 或 FreeRTOS + nanosig 项目，选择 `tool/jlink`。在 `menuconfig` 的 `Target Packages` 打开 `nsshell command interpreter` 和 `SEGGER RTT transport for nsshell`。后者在启用 SEGGER RTT 时默认打开。
2. 将示例的 `console.c` 放到 `app/mid/`，将 `echo.c` 和 `version.c` 放到 `app/biz/`，在 `app/CMakeLists.txt` 把三份源码加入固件目标。终端模块用 `ns_loop_get_default()` 获取 loop 并启动 RTT 输入轮询。两个命令模块分别在 `init` 中登记自己的命令表，在 `deinit` 中注销。`echo` 用 `<nsshell/nanosig.h>` 中的 `nsshell_printf()` 将格式化结果发回当前终端。 [锁定版本的应用示例](https://github.com/xiaoapeng/nsshell/tree/b65311f30c53ee07dd76099d994885ddcac67fd8/examples/fly)
3. 运行 `./build.sh make_img`，用 `./build.sh flash-run --via jlink` 烧录，再运行 `./build.sh log --via jlink` 打开双向 RTT 终端。输入 `help`、`version` 或 `echo "hello world"`。示例在 RTT 通道 0 收发，日志也使用该通道。

命令处理函数与心跳共享应用事件循环，应尽快返回。应用同时启用日志和命令行时，日志可以出现在命令行输出之间。

示例的 `app/CMakeLists.txt` 源码登记如下。

```cmake
target_sources(${FLY_PACK_TARGET} PRIVATE mid/console.c biz/echo.c biz/version.c)
```

FreeRTOS 需要为 shell 的定时器预留堆空间。FRDM-MCXN947 的 FreeRTOS + nanosig 示例在默认 4352 字节堆上只剩 80 字节，启动 shell 时会报告内存不足。已验证的示例配置使用 `CONFIG_PACKAGE_FREERTOS_TOTAL_HEAP_SIZE=6144`。
