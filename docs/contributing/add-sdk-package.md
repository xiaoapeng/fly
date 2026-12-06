# 新增 SDK 组件

可在 SDK 的 `package/` 下添加由 Kconfig 开关控制的组件。下面以一个求和函数为例，在生成的 FRDM-MCXN947 裸机应用中验证组件的编译和链接。模板包的清单、源文件和能力声明见[新增板卡或模板](../../templates/README.md#新增板卡或模板)。

## 定义组件

在 SDK 中创建以下文件。

```text
package/test-add/
├── Kconfig
├── CMakeLists.txt
├── add.c
└── inc/
    └── add.h
```

SDK 会加载一级组件目录下的 Kconfig 和 CMake 定义。在 `package/test-add/Kconfig` 声明开关。

```kconfig
config PACKAGE_TEST_ADD
    bool "Test add"
```

在 `package/test-add/CMakeLists.txt` 根据开关编译、注册对象库，并把公开头文件目录提供给调用者。

```cmake
if(CONFIG_PACKAGE_TEST_ADD)
    add_library(test-add OBJECT add.c)
    target_include_directories(test-add PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}/inc")
    fly_register_package_library(test-add)
endif()
```

在 `inc/add.h` 声明接口。

```c
#ifndef TEST_ADD_H
#define TEST_ADD_H

int add_int(int a, int b);

#endif
```

在 `add.c` 实现该接口。

```c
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

生成的根 CMake 已调用 `fly_link_package_libraries()`，将已启用的组件链接到固件目标 `fly_app`。在 `app/main.c` 中引入应用配置头和组件头。用同一个开关控制头文件引用和调用。

```c
#include "autoconf.h"

#ifdef CONFIG_PACKAGE_TEST_ADD
#include "add.h"
#endif
```

在 `board_init()` 后添加以下代码。

```c
#ifdef CONFIG_PACKAGE_TEST_ADD
    board_log(add_int(3, 4) == 7 ? "add ok\n" : "add failed\n");
#endif
```

在应用的 `defconfig` 加上 `CONFIG_PACKAGE_TEST_ADD=y`，再从应用根目录加载配置并构建。Windows 使用 `fly.bat` 和 `build.bat`，子命令相同。

```sh
./build.sh loadconfig defconfig
./build.sh build Debug
```

装有 Renode 时，运行 `./build.sh make_img` 和 `./build.sh flash-run --via renode`，在启动日志中查看 `add ok`。从 `defconfig` 移除 `CONFIG_PACKAGE_TEST_ADD=y` 后，在同一应用目录重新加载并构建一次，确认关闭组件后仍能编译和链接。

分享应用时，把 `fly.lock` 指向远端可以取得、且包含该组件的 SDK 提交，再从干净克隆验证安装和构建。 [SDK 安装和升级](../guides/sdk-setup-upgrade.md) · [Kconfig 规则](../reference/kconfig-rules.md)
