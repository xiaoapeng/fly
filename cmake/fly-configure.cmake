# Prepare the selected SDK and toolchain before the application's project().
get_filename_component(FLY_TOP_DIR "${CMAKE_CURRENT_LIST_DIR}/.." REALPATH)
set(FLY_RESOLVED_SDK_DIR "${FLY_TOP_DIR}" CACHE INTERNAL "Resolved FLY SDK checkout")
set(FLY_WORKSPACE_DIR "${CMAKE_CURRENT_SOURCE_DIR}")
set(FLY_OUTPUT_DIR "${FLY_WORKSPACE_DIR}/build")
set(FLY_CONFIG_DIR "${FLY_OUTPUT_DIR}/config")
set(FLY_IMAGE_DIR "${FLY_WORKSPACE_DIR}/image")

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

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS ON)

if(EXISTS "${FLY_TOP_DIR}/.PATH.env.json")
    file(READ "${FLY_TOP_DIR}/.PATH.env.json" fly_tool_paths_json)
    string(JSON fly_tool_paths_length LENGTH "${fly_tool_paths_json}")
    if(fly_tool_paths_length GREATER 0)
        math(EXPR fly_tool_paths_last "${fly_tool_paths_length} - 1")
        set(fly_tool_paths "")
        foreach(index RANGE ${fly_tool_paths_last})
            string(JSON path GET "${fly_tool_paths_json}" ${index})
            list(APPEND fly_tool_paths "${path}")
        endforeach()
        if(CMAKE_HOST_WIN32)
            set(fly_path_separator ";")
        else()
            set(fly_path_separator ":")
        endif()
        list(JOIN fly_tool_paths "${fly_path_separator}" fly_tool_path)
        set(ENV{PATH} "${fly_tool_path}${fly_path_separator}$ENV{PATH}")
    endif()
endif()

include("${FLY_TOP_DIR}/cmake/python3.cmake")
execute_process(
    COMMAND "${Python3_EXECUTABLE}" -B "${FLY_TOP_DIR}/tools/python/build.py"
        --project-dir "${FLY_WORKSPACE_DIR}" prepare
    OUTPUT_VARIABLE fly_python
    OUTPUT_STRIP_TRAILING_WHITESPACE
    COMMAND_ERROR_IS_FATAL ANY
)
if(NOT IS_ABSOLUTE "${fly_python}" OR NOT EXISTS "${fly_python}")
    message(FATAL_ERROR "FLY did not return a usable Python interpreter.")
endif()
set(Python3_EXECUTABLE "${fly_python}" CACHE FILEPATH "Python interpreter for FLY" FORCE)
set(Python3_EXECUTABLE "${fly_python}")

include("${FLY_CONFIG_DIR}/.config.cmake")
set(FLY_SELECTED_ARCH_DIR "${FLY_TOP_DIR}/arch/${FLY_ARCH_RELATIVE_DIR}")
file(GLOB_RECURSE fly_project_pack_manifests LIST_DIRECTORIES false
    "${FLY_WORKSPACE_DIR}/tools/packs/pack.json")
# Watch the SDK's package glob and optional architecture input for new matches.
file(GLOB fly_sdk_kconfig_matches CONFIGURE_DEPENDS LIST_DIRECTORIES false
    "${FLY_TOP_DIR}/packages/*/Kconfig"
    "${FLY_SELECTED_ARCH_DIR}/Kconfig")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
    ${FLY_KCONFIG_INPUTS} "${FLY_WORKSPACE_DIR}/defconfig"
    "${FLY_CONFIG_DIR}/.config" ${fly_project_pack_manifests}
    "${FLY_SELECTED_ARCH_DIR}/arch.json")
include("${FLY_SELECTED_ARCH_DIR}/gcc-config.cmake")
include("${FLY_TOP_DIR}/cmake/tool-chain-general.cmake")
include("${FLY_TOP_DIR}/cmake/arch-config.cmake")
set(FLY_TOOLCHAIN_SYSTEM_NAME "${CMAKE_SYSTEM_NAME}")
