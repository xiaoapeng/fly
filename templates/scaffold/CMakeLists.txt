cmake_minimum_required(VERSION 3.21)

# 根据 fly.lock 定位并校验 SDK。
include("${CMAKE_CURRENT_LIST_DIR}/tools/cmake/app-sdk.cmake")

# 工程编译参数（APP、BOOT 和组件共用）
set(PROJECT_FLAGS_DEBUG      "-O0 -g")
set(PROJECT_FLAGS_RELEASE    "-O3 -g -DNDEBUG")
set(PROJECT_FLAGS_MINSIZEREL "-Os -g -DNDEBUG")

# 跨模块优化（LTO）
set(CMAKE_INTERPROCEDURAL_OPTIMIZATION_DEBUG      OFF)
set(CMAKE_INTERPROCEDURAL_OPTIMIZATION_RELEASE    OFF)
set(CMAKE_INTERPROCEDURAL_OPTIMIZATION_MINSIZEREL ON)

# 工程编译警告（APP、BOOT 和板卡自研源码）
set(PROJECT_WARNING_OPTIONS -Wall -Wextra -Wconversion -Wsign-conversion -Wno-psabi)

# 在 project() 启用编译器前，加载工程配置和工具链。
include("${FLY_SDK_DIR}/cmake/fly-configure.cmake")
project("@PROJECT_NAME@" LANGUAGES C CXX ASM)

@FIRMWARE_SETTINGS@
# SDK 注册板卡和组件，各子目录定义自己的构建目标。
include("${FLY_SDK_DIR}/cmake/fly-sdk.cmake")

add_subdirectory(app .app)
@BOOT_DIRECTORY@
@FIRMWARE_RELEASE@
