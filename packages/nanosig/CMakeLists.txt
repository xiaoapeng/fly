cmake_minimum_required(VERSION 3.10)

if(CONFIG_PACKAGE_NANOSIG)

include("${FLY_TOP_DIR}/cmake/fetch_git_project.cmake")

if(NOT CONFIG_PACKAGE_NANOSIG_GIT_COMMIT)
    message(FATAL_ERROR "PACKAGE_NANOSIG_GIT_COMMIT unresolved — add a default to packages/nanosig/Kconfig")
endif()

message("Fetching nanosig @ ${CONFIG_PACKAGE_NANOSIG_GIT_COMMIT}...")

fly_fetch_git_project(
    nanosig
    DEEP_CLONE     ON
    AUTO_UPDATE    OFF
    GIT_REPOSITORY https://github.com/xiaoapeng/nanosig.git
    GIT_TAG        "${CONFIG_PACKAGE_NANOSIG_GIT_COMMIT}"
    SOURCE_DIR_VAR NANOSIG_SRC_DIR
)

# FLY compiles the upstream core directly instead of adding upstream's CMake
# target, so Kconfig selects the backend through its platform include path.
if(CONFIG_PACKAGE_SCHEDULER_NONE)
    set(_nanosig_backend baremetal)
elseif(CONFIG_PACKAGE_SCHEDULER_FREERTOS)
    set(_nanosig_backend freertos)
else()
    message(FATAL_ERROR "nanosig requires the bare-metal or FreeRTOS scheduler model")
endif()

# Upstream generates include/nanosig/nanosig_version.h from a template via
# its own CMakeLists (which we deliberately do not add). Reproduce it here:
# the header must live under a nanosig/ subdir (upstream includes it as
# <nanosig/nanosig_version.h>), and the template's @PROJECT_VERSION*@ tokens
# are mirrored from upstream's `project(nanosig VERSION 0.1.0)`.
set(NANOSIG_VERSION_DIR "${CMAKE_CURRENT_BINARY_DIR}/nanosig-version/include")
set(PROJECT_VERSION_MAJOR 0)
set(PROJECT_VERSION_MINOR 1)
set(PROJECT_VERSION_PATCH 0)
set(PROJECT_VERSION 0.1.0)
file(MAKE_DIRECTORY "${NANOSIG_VERSION_DIR}/nanosig")
configure_file(
    "${NANOSIG_SRC_DIR}/include/nanosig/nanosig_version.h.in"
    "${NANOSIG_VERSION_DIR}/nanosig/nanosig_version.h"
    @ONLY
)

add_library(nanosig
    "${NANOSIG_SRC_DIR}/src/nanosig.c"
    "${NANOSIG_SRC_DIR}/src/ns_default_loop.c"
    "${NANOSIG_SRC_DIR}/src/ns_timer.c"
    "${NANOSIG_SRC_DIR}/src/ns_debug.c"
    "${NANOSIG_SRC_DIR}/src/ns_formatio.c"
    "${NANOSIG_SRC_DIR}/src/ds/ns_mpsc_record_ring.c"
    "${NANOSIG_SRC_DIR}/src/ds/ns_ringbuf.c"
    "${NANOSIG_SRC_DIR}/src/ds/ns_rbtree.c"
    "${NANOSIG_SRC_DIR}/platform/${_nanosig_backend}/port.c"
)

if(CONFIG_ARCH_CORE STREQUAL "cortex-m0")
    target_sources(nanosig PRIVATE atomic-cas-armv6m.c)
    fly_apply_project_warnings(nanosig atomic-cas-armv6m.c)
    # GCC 在 LTO 生成机器码时才引入 CAS 调用，保留独立的运行库实现供链接器解析。
    set_property(SOURCE atomic-cas-armv6m.c APPEND PROPERTY COMPILE_OPTIONS -fno-lto)
endif()

if(CONFIG_PACKAGE_SCHEDULER_FREERTOS)
    target_sources(nanosig PRIVATE
        "${NANOSIG_SRC_DIR}/src/ns_broker.c"
        "${NANOSIG_SRC_DIR}/src/ds/ns_hashtbl.c")
    target_compile_definitions(nanosig PRIVATE
        NANOSIG_BROKER_STACK_SIZE=${CONFIG_PACKAGE_NANOSIG_FREERTOS_BROKER_STACK_BYTES})
    target_link_libraries(nanosig PUBLIC fly::freertos)
endif()

# Upstream keeps %e float formatting bit-identical across compilers/archs by
# disabling FP contraction for this file; FLY compiles the sources itself, so
# replicate it (otherwise the low-order digits differ from upstream's tests).
set_source_files_properties("${NANOSIG_SRC_DIR}/src/ns_formatio.c" PROPERTIES
    COMPILE_OPTIONS "-ffp-contract=off"
)

target_include_directories(nanosig PUBLIC
    "${NANOSIG_SRC_DIR}/include"
    "${NANOSIG_VERSION_DIR}"
    "${NANOSIG_SRC_DIR}/platform/${_nanosig_backend}"
)

# Global debug level from Kconfig (CONFIG_PACKAGE_NANOSIG_LOG_LEVEL maps to
# NS_DBG_* numeric values). This seeds ns_debug.c's `dbg_level` default; the
# value can still be overridden at runtime via ns_dbg_set_level(). Per-module
# compile-time levels (NS_DBG_MODULE_LEVEL_<MOD>) are orthogonal and can be
# supplied from the consuming project's CMakeLists via
# target_compile_definitions(nanosig PRIVATE NS_DBG_MODULE_LEVEL_<MOD>=...).
target_compile_definitions(nanosig PRIVATE
    NS_CONFIG_DEFAULT_DEBUG_LEVEL=${CONFIG_PACKAGE_NANOSIG_LOG_LEVEL}
)

# Board linker scripts place the registry in the loaded code region.
include("${NANOSIG_SRC_DIR}/cmake/ModuleRegistry.cmake")
nanosig_add_modules(nanosig_modules nanosig PROVIDED_LINKER_SECTION)
add_library(nanosig::modules ALIAS nanosig_modules)
# 模块库通过 PUBLIC 依赖传递核心库及头文件，应用无需重复链接。
fly_register_package_library(nanosig nanosig::modules)

endif()
