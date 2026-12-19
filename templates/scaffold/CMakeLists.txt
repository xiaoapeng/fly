cmake_minimum_required(VERSION 3.21)

include("${CMAKE_CURRENT_LIST_DIR}/tool/cmake/app-sdk.cmake")

# 工程编译参数（APP、BOOT 和组件共用）
set(PROJECT_FLAGS_DEBUG      "-O0 -g")
set(PROJECT_FLAGS_RELEASE    "-O3 -g -DNDEBUG")
set(PROJECT_FLAGS_MINSIZEREL "-Os -g -DNDEBUG")

# 跨模块优化（LTO）
set(CMAKE_INTERPROCEDURAL_OPTIMIZATION_DEBUG      OFF)
set(CMAKE_INTERPROCEDURAL_OPTIMIZATION_RELEASE    OFF)
set(CMAKE_INTERPROCEDURAL_OPTIMIZATION_MINSIZEREL ON)

# 命令行指定的 LTO 和语言参数优先，未指定时沿用工程默认值。
foreach(config IN ITEMS DEBUG RELEASE MINSIZEREL)
    if(DEFINED CACHE{CMAKE_INTERPROCEDURAL_OPTIMIZATION_${config}})
        unset(CMAKE_INTERPROCEDURAL_OPTIMIZATION_${config})
    endif()
    foreach(lang IN ITEMS C CXX ASM)
        set(flag_key "CMAKE_${lang}_FLAGS_${config}")
        set(${flag_key} "" CACHE STRING "Override ${lang} flags for ${config}")
        if("${${flag_key}}" STREQUAL "")
            set(${flag_key} "${PROJECT_FLAGS_${config}}")
        endif()
    endforeach()
endforeach()

include("${FLY_SDK_DIR}/cmake/fly-configure.cmake")
project("@PROJECT_NAME@" LANGUAGES C CXX ASM)
include("${FLY_SDK_DIR}/cmake/fly-sdk.cmake")

set(FLY_FIRMWARE_NAME "@PROJECT_NAME@")
set(FLY_FIRMWARE_VERSION "0.1.0")

if(NOT FLY_FIRMWARE_NAME MATCHES "^[A-Za-z0-9][A-Za-z0-9_-]*$")
    message(FATAL_ERROR "Use letters, digits, hyphens or underscores for FLY_FIRMWARE_NAME.")
endif()
if(NOT FLY_FIRMWARE_VERSION MATCHES "^[0-9]+[.][0-9]+[.][0-9]+$")
    message(FATAL_ERROR "FLY_FIRMWARE_VERSION must be major.minor.patch.")
endif()

include("${CMAKE_CURRENT_LIST_DIR}/tool/cmake/app-tools.cmake")
execute_process(
    COMMAND "${Python3_EXECUTABLE}" -B "${fly_project_actions}" cmake
        --project "${FLY_WORKSPACE_DIR}" --output "${CMAKE_CURRENT_BINARY_DIR}/fly-packs.cmake"
    COMMAND_ERROR_IS_FATAL ANY
)
include("${CMAKE_CURRENT_BINARY_DIR}/fly-packs.cmake")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${FLY_WORKSPACE_DIR}/fly.project.json")

add_executable("${FLY_PACK_TARGET}")
app_add_sdk_check("${FLY_PACK_TARGET}")
include("${FLY_WORKSPACE_DIR}/${FLY_PACK_BOARD_CMAKE}")
fly_configure_board("${FLY_PACK_TARGET}")
foreach(entry IN LISTS FLY_PACK_SUPPORT_CMAKE)
    include("${FLY_WORKSPACE_DIR}/${entry}")
endforeach()
list(LENGTH FLY_PACK_LOG_SINKS sink_count)
if(sink_count GREATER 1)
    message(FATAL_ERROR "Multiple active firmware log sinks: ${FLY_PACK_LOG_SINKS}")
elseif(sink_count EQUAL 1)
    target_link_libraries("${FLY_PACK_TARGET}" ${FLY_PACK_LOG_SINKS})
    target_compile_definitions("${FLY_PACK_TARGET}" PRIVATE BOARD_LOG_HAS_SINK=1)
endif()
target_include_directories("${FLY_PACK_TARGET}" PRIVATE "${FLY_WORKSPACE_DIR}/app/include")
add_subdirectory(app)
fly_link_package_libraries("${FLY_PACK_TARGET}")

# APP 目标还编入板卡和组件源码，应用警告仅用于 app/ 和宿主入口。
set(app_dir "${FLY_WORKSPACE_DIR}/app")
get_target_property(app_sources "${FLY_PACK_TARGET}" SOURCES)
foreach(source IN LISTS app_sources)
    cmake_path(IS_PREFIX app_dir "${source}" NORMALIZE in_app)
    if(in_app OR source STREQUAL FLY_BOARD_APP_SOURCE)
        set_property(SOURCE "${source}" APPEND PROPERTY COMPILE_OPTIONS
            -Wall -Wextra -Wconversion -Wsign-conversion -Wno-psabi)
    endif()
endforeach()

fly_add_target_map("${FLY_PACK_TARGET}")
if(NOT FLY_BOARD_HOST)
    fly_add_target_bin("${FLY_PACK_TARGET}")
    add_custom_command(TARGET "${FLY_PACK_TARGET}" POST_BUILD
        COMMAND "${Python3_EXECUTABLE}" -B "${fly_project_actions}" symbols
            --project "${FLY_WORKSPACE_DIR}" "--build-type=$<CONFIG>"
            --elf "$<TARGET_FILE:${FLY_PACK_TARGET}>" --debug-file "${CMAKE_CURRENT_BINARY_DIR}/${FLY_PACK_TARGET}.debug"
        VERBATIM
    )
    fly_add_target_memory_report("${FLY_PACK_TARGET}")
    if(COMMAND app_configure_firmware)
        app_configure_firmware()
    else()
        fly_add_firmware_image(default
            IMAGE_NAME "${FLY_FIRMWARE_NAME}" CHIP "${FLY_BOARD_CHIP}"
            FIRMWARE_TARGETS
                "APP:${FLY_FIRMWARE_VERSION}:${FLY_FLASH_ADDRESS}:${FLY_FLASH_SIZE}:${FLY_PACK_TARGET}"
        )
    endif()
endif()

foreach(entry IN LISTS FLY_PACK_TOOLS_CMAKE)
    include("${FLY_WORKSPACE_DIR}/${entry}")
endforeach()
app_configure_actions("${FLY_PACK_TARGET}")
