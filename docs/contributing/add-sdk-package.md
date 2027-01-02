# 新增 SDK 组件

可在 SDK 的 `packages/` 下添加由 Kconfig 开关控制的组件。下面以一个求和函数为例，在生成的 FRDM-MCXN947 裸机应用中验证组件的编译和链接。模板包的清单、源文件和能力声明见[新增板卡或模板](../../templates/README.md#新增板卡或模板)。

## 定义组件

在 SDK 中创建以下文件。

```text
packages/test-add/
├── Kconfig
├── CMakeLists.txt
├── add.c
└── inc/
    └── add.h
```

SDK 会加载一级组件目录下的 Kconfig 和 CMake 定义。在 `packages/test-add/Kconfig` 声明开关。

```kconfig
config PACKAGE_TEST_ADD
    bool "Test add"
```

在 `packages/test-add/CMakeLists.txt` 根据开关编译、注册对象库，并把公开头文件目录提供给调用者。

```cmake
if(CONFIG_PACKAGE_TEST_ADD)
    add_library(test-add OBJECT add.c)
    target_include_directories(test-add PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}/inc")
    fly_register_package_library(test-add)
endif()
```

[组件辅助函数](../../cmake/package.cmake)提供单个组件目标 `fly::test-add`，并将它加入 `fly::packages`。组件由多个库组成时，写成 `fly_register_package_library(name lib1 lib2)`，供应用链接 `fly::name`。注册函数会转发 OBJECT 库的对象文件和公开编译要求。需要向调用者传递编译定义或头文件目录时，在组件自己的目标上使用 `target_compile_definitions(... PUBLIC ...)` 或 `target_include_directories(... PUBLIC ...)`。工程通过 `PROJECT_WARNING_OPTIONS` 统一设置自研源码的警告，第三方源码独立管理。组件额外需要的警告用 `target_compile_options(<目标> PRIVATE ...)` 声明。优化等级遵循用户选定的构建配置。

新建自研库时使用[工程警告接口](../reference/template-api.md#cmake-扩展点)，例如 `fly_apply_project_warnings(test-add)`。

在 `inc/add.h` 声明接口。

```c
/**
 * @file add.h
 * @brief 提供整数求和接口。
 */

#ifndef TEST_ADD_H
#define TEST_ADD_H

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief 计算两个整数之和。
 * @pre 两数之和在 int 的表示范围内。
 * @param a 第一个加数。
 * @param b 第二个加数。
 * @return 两个加数之和。
 */
int add_int(int a, int b);

#ifdef __cplusplus
}
#endif

#endif
```

在 `add.c` 实现该接口。

```c
/**
 * @file add.c
 * @brief 实现整数求和。
 */

#include "add.h"

int add_int(int a, int b)
{
    return a + b;
}
```

## 在应用中启用并验证

从 SDK 根目录生成应用。示例选用 Renode 工具包，以便通过 RTT 查看结果。

```sh
./fly.sh new test-add-demo --board frdm-mcxn947-core0 --template baremetal --pack tool/renode
cd ../fly-project/test-add-demo
```

在应用目录运行 `./build.sh components`（Windows 用 `build.bat components`），检查列表中是否出现 `fly::test-add`。列表展示可链接的目标，应用实际链接哪些组件由 `app/CMakeLists.txt` 决定。

默认模板通过 `fly::packages` 链接已启用组件。本例保留此行，以便在同一目录切换配置。

若要逐项选择，在 `app/CMakeLists.txt` 中将原来的链接语句改为如下形式，保留板卡目标。用条件判断保护可选组件，避免关闭后引用不存在的目标。

```cmake
target_link_libraries(fly_app PRIVATE fly::board)
if(CONFIG_PACKAGE_TEST_ADD)
    target_link_libraries(fly_app PRIVATE fly::test-add)
endif()
```

组件须先在 Kconfig 中启用。FreeRTOS + NanoSig 应用可以逐项链接 `fly::freertos`、`fly::nanosig`、`fly::rtt` 和 `fly::nsshell`。CMake 会传递所需依赖，如启用 FreeRTOS 后，`fly::nanosig` 会带入 `fly::freertos`。同一工程的各个固件目标共享 Kconfig 配置，单独链接不能关闭已编译进业务源码的功能。

在 `app/main.c` 中保留 `#include <board/log.h>`，引入应用配置头和组件头。用同一个开关控制头文件引用和调用。

```c
#include "autoconf.h"

#ifdef CONFIG_PACKAGE_TEST_ADD
#include "add.h"
#endif
```

在 `board_init()` 后添加以下代码。

```c
#ifdef CONFIG_PACKAGE_TEST_ADD
    (void)board_log_write_str(add_int(3, 4) == 7 ? "add ok\n" : "add failed\n");
#endif
```

在应用的 `defconfig` 加上 `CONFIG_PACKAGE_TEST_ADD=y`，再从应用根目录加载配置并构建。Windows 使用 `fly.bat` 和 `build.bat`，子命令相同。

```sh
./build.sh loadconfig defconfig
./build.sh build Debug
```

检查 `build/config/autoconf.h` 已定义 `CONFIG_PACKAGE_TEST_ADD`。装有 Renode 时，在应用目录运行以下命令，确认 RTT 同时输出 `add ok` 和 `boot ok`。

```sh
./build.sh make-img && ./build.sh flash-run --via renode --duration-ms 2000
```

从 `defconfig` 移除 `CONFIG_PACKAGE_TEST_ADD=y`，保留同一个 `build/`，重新执行 `./build.sh loadconfig defconfig` 和 `./build.sh build Debug`。确认配置头中该宏已取消定义，编译和链接仍通过。再次打包并仿真时，应只看到原有的 `boot ok`。

完成后按[分享应用](../guides/sdk-setup-upgrade.md#分享应用)验证其他人能取得含此组件的 SDK 提交。

修改注册或链接逻辑后，可从 SDK 根目录执行 `python3 tools/tests/check_component_links.py`。需要 ARM 工具链和 [MCUboot 签名依赖](../../tools/tests/README.md)。脚本以同一份 FreeRTOS + NanoSig 工程验证聚合、逐项和传递链接，三种方式均应生成签名 APP，且逐项排除 MCUboot Shell 后不再包含其命令响应。
