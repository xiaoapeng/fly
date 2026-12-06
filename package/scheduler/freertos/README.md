# package/scheduler/freertos — FreeRTOS-Kernel v1 integration

When the scheduler choice selects FreeRTOS, this package fetches FreeRTOS-Kernel into the SDK's `dl/` cache and builds `V11.1.0` by default. Applications link the registered libraries through `fly_link_package_libraries()`. [FreeRTOS-Kernel](https://github.com/FreeRTOS/FreeRTOS-Kernel) · [RTOS selection](../../../docs/reference/rtos-choice.md)

## Package boundary

The package deliberately contains **no** knowledge of:

- concrete architecture names (`ARCH_MCXN947`, `ARCH_STM32F4XX`, ...)
- the eventhub-os scheduler or its `PACKAGE_SCHEDULER_EVENTHUB_OS` choice member
- FreeRTOS-specific architecture capability symbols

The package uses generic Cortex-M architecture settings such as `ARCH_CORE`, `ARCH_TRUSTZONE_MODE`, `ARCH_HAS_HARD_FPU`, `ARCH_FLOAT_ABI` and `ARCH_NVIC_PRIO_BITS`. FLY exports these settings to C and CMake through `build/config/autoconf.h` and `build/config/.config.cmake`. The `PACKAGE_SCHEDULER` choice controls mutual exclusion with eventhub-os.

<a name="4-target-split"></a>

## Build targets

| target | type | role |
|---|---|---|
| `freertos-config` | INTERFACE | include directories and global defines (`_ARMV8M_LM_PRESENT`, `_ARMV8M_MAINLINE_PRESENT`) exposed through the public link chain |
| `freertos-heap` | OBJECT | `portable/MemMang/<heap>.c` (heap_4 default) |
| `freertos-kernel` | OBJECT | `tasks.c` `queue.c` `list.c` `event_groups.c` `stream_buffer.c` (+ `timers.c` if `PACKAGE_FREERTOS_USE_TIMERS=y`) |
| `freertos-port` | OBJECT | GCC portable sources selected for the Cortex-M profile |
| `freertos-assert` | OBJECT | Weak default implementation of `vAssertCalled()` |

The four object libraries are registered with FLY. Each links to `freertos-config` with `PUBLIC` visibility so the application inherits the include directories and definitions. [Build definitions](CMakeLists.txt)

## Why `freertos-config` is not registered

`fly_add_package_compile_options()` applies `target_compile_options(<lib> PRIVATE ...)` to every library registered with `fly_register_package_library()`. CMake treats `PRIVATE` options on an INTERFACE target as a configuration error. `freertos-config` carries its include directories and definitions through the PUBLIC link chain. [Package helpers](../../../cmake/package.cmake)

## Configuration bridge

The SDK's Python build entry point writes `build/config/autoconf.h` when generating Kconfig output. Direct CMake configuration calls the same entry point through `cmake/fly-configure.cmake`. [Build script](../../../tool/python/build.py) · [CMake configuration](../../../cmake/fly-configure.cmake)

`inc/FreeRTOSConfig.h` is the **single authoritative template**:

```c
#include <autoconf.h>

#ifndef configTICK_RATE_HZ
#  ifdef CONFIG_PACKAGE_FREERTOS_TICK_RATE_HZ
#    define configTICK_RATE_HZ  CONFIG_PACKAGE_FREERTOS_TICK_RATE_HZ
#  else
#    define configTICK_RATE_HZ  1000
#  endif
#endif
```

Three-layer fallback per tunable:

1. caller already defined → keep caller's value
2. Kconfig exposed the key → use it
3. otherwise → curated default keeps the build green

The configuration gets FPU availability and NVIC priority width from `CONFIG_ARCH_*`. The ARMv8-M NTZ ports operate in one security state with `configENABLE_TRUSTZONE` disabled.

The template lives only in `package/scheduler/freertos/inc/`. Projects must not provide their own `FreeRTOSConfig.h`; the packaged template is made available through the `freertos-config` INTERFACE target's include directories.

## Assertion policy

`configASSERT` in the packaged `FreeRTOSConfig.h` calls `vAssertCalled()`. The weak default implementation masks interrupts and loops indefinitely. Applications can define a strong `vAssertCalled(const char *pcFile, unsigned long ulLine)` to report the assertion through their existing log output. [Default handler](freertos_assert.c)

## Generic-fact → port mapping

The package owns the mapping table:

| Architecture profile | Port under `portable/GCC/` |
|---|---|
| Cortex-M0 | `ARM_CM0` |
| Cortex-M3 | `ARM_CM3` |
| Cortex-M4 with hardware FPU and hard-float ABI | `ARM_CM4F` |
| Cortex-M7 with hardware FPU and hard-float ABI | `ARM_CM7/r0p1` |
| Cortex-M23 | `ARM_CM23_NTZ/non_secure` |
| Cortex-M33 with `non-secure` or `unified` board mode | `ARM_CM33_NTZ/non_secure` |

The M7 port includes the r0p1 exception return workaround and supports later core revisions. [Upstream M7 port guidance](https://github.com/FreeRTOS/FreeRTOS-Kernel/blob/V11.1.0/portable/GCC/ARM_CM7/ReadMe.txt)

Users do **not** select a port. Architecture Kconfig only declares generic hardware/startup facts; this package maps them to the portable path.

## Mutex with other OS packages

`package/scheduler/Kconfig` is the **only** scheduler mutual-exclusion authority. This package performs no cross-OS validation; if a hand-edited `.config` accidentally pins both scheduler legs to `y`, kconfiglib normalizes the choice to the leg declared later in `scheduler/Kconfig` (FreeRTOS) and the eventhub-os sub-config stays hidden.

## Version selection

The `PACKAGE_FREERTOS_VERSION` choice supplies `PACKAGE_FREERTOS_GIT_TAG` to `fly_fetch_git_project()`. The available choice is `V11.1.0`. Use `./build.sh package_update freertos-kernel` from the application directory to refresh the configured Git reference. [Version choices](Kconfig)
