# 在应用根目录作用域装配，保留板卡、支持包和用户子目录共享的目标与配置。
set(fly_project_actions "${FLY_TOP_DIR}/tools/python/project_actions.py")
execute_process(
    COMMAND "${Python3_EXECUTABLE}" -B "${fly_project_actions}" cmake
        --project "${FLY_WORKSPACE_DIR}" --output "${CMAKE_CURRENT_BINARY_DIR}/fly-packs.cmake"
    COMMAND_ERROR_IS_FATAL ANY
)
include("${CMAKE_CURRENT_BINARY_DIR}/fly-packs.cmake")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${FLY_WORKSPACE_DIR}/fly.project.json")

# 各分区可独立构建，共用同一个 SDK 校验目标。
app_add_sdk_check()
add_library(fly_board INTERFACE)
_fly_add_component_alias(board fly_board)
include("${FLY_WORKSPACE_DIR}/${FLY_PACK_BOARD_CMAKE}")
fly_configure_board(fly_board)
if(NOT FLY_BOARD_HOST AND NOT DEFINED FLY_PARTITION_APP_ADDRESS)
    set(FLY_PARTITION_APP_ADDRESS "${FLY_FLASH_ADDRESS}")
    set(FLY_PARTITION_APP_SIZE "${FLY_FLASH_SIZE}")
endif()

# 绑定板卡已解析的分区。链接偏移和签名留白仍由对应的板级端口处理。
function(fly_target_partition target partition)
    cmake_parse_arguments(PARSE_ARGV 2 args "" "VERSION" "")
    if(NOT TARGET "${target}" OR NOT partition MATCHES "^[A-Za-z][A-Za-z0-9_]*$"
       OR NOT DEFINED FLY_PARTITION_${partition}_ADDRESS OR NOT DEFINED FLY_PARTITION_${partition}_SIZE)
        message(FATAL_ERROR "${target}: unknown firmware target or partition ${partition}")
    endif()
    if(args_UNPARSED_ARGUMENTS OR NOT DEFINED args_VERSION)
        message(FATAL_ERROR "Expected fly_target_partition(target partition VERSION version)")
    endif()
    if(NOT (partition STREQUAL "APP" AND CONFIG_BOARD_BOOT) AND
       NOT args_VERSION MATCHES "^[0-9]+[.][0-9]+[.][0-9]+$")
        message(FATAL_ERROR "${target}: VERSION must be major.minor.patch.")
    endif()
    add_dependencies("${target}" fly_check_sdk)
    if(partition STREQUAL "APP" AND CONFIG_BOARD_BOOT)
        set_property(TARGET "${target}" PROPERTY FLY_FIRMWARE_REQUIRES_TRANSFORM TRUE)
    endif()
    set_target_properties("${target}" PROPERTIES
        FLY_FIRMWARE_PARTITION "${partition}" FLY_FIRMWARE_VERSION "${args_VERSION}"
        FLY_FIRMWARE_ADDRESS "${FLY_PARTITION_${partition}_ADDRESS}"
        FLY_FIRMWARE_CAPACITY "${FLY_PARTITION_${partition}_SIZE}")
endfunction()

if(NOT FLY_BOARD_HOST AND NOT FLY_FIRMWARE_NAME MATCHES "^[A-Za-z0-9][A-Za-z0-9_-]*$")
    message(FATAL_ERROR "Use letters, digits, hyphens or underscores for FLY_FIRMWARE_NAME.")
endif()

# 同一目标可能混编上游源码，仅给工程与 SDK 自有目录中的 C/C++ 源码追加警告。
function(_fly_apply_project_warnings target)
    set_property(DIRECTORY "${CMAKE_SOURCE_DIR}" APPEND PROPERTY FLY_WARNING_TARGETS "${target}")
endfunction()

function(_fly_finalize_warnings)
    get_property(targets DIRECTORY PROPERTY FLY_WARNING_TARGETS)
    foreach(target IN LISTS targets)
        _fly_set_source_warnings("${target}")
    endforeach()
endfunction()
cmake_language(DEFER CALL _fly_finalize_warnings)

function(_fly_set_source_warnings target)
    if(NOT PROJECT_WARNING_OPTIONS)
        return()
    endif()
    get_target_property(sources "${target}" SOURCES)
    get_property(links TARGET "${target}" PROPERTY LINK_LIBRARIES)
    foreach(link IN LISTS links)
        if(TARGET "${link}")
            get_property(interface_sources TARGET "${link}" PROPERTY INTERFACE_SOURCES)
            list(APPEND sources ${interface_sources})
        endif()
    endforeach()
    get_target_property(base "${target}" SOURCE_DIR)
    foreach(source IN LISTS sources)
        cmake_path(ABSOLUTE_PATH source BASE_DIRECTORY "${base}" NORMALIZE)
        foreach(dir IN ITEMS "${FLY_WORKSPACE_DIR}/app" "${FLY_WORKSPACE_DIR}/boot" "${FLY_WORKSPACE_DIR}/board"
                             "${FLY_TOP_DIR}/arch" "${FLY_TOP_DIR}/templates" "${FLY_TOP_DIR}/packages")
            cmake_path(IS_PREFIX dir "${source}" owned)
            if(owned)
                set_property(SOURCE "${source}" TARGET_DIRECTORY "${target}" APPEND PROPERTY
                    COMPILE_OPTIONS "$<$<COMPILE_LANGUAGE:C,CXX>:${PROJECT_WARNING_OPTIONS}>")
                break()
            endif()
        endforeach()
    endforeach()
endfunction()

foreach(entry IN LISTS FLY_PACK_SUPPORT_CMAKE)
    include("${FLY_WORKSPACE_DIR}/${entry}")
endforeach()
list(LENGTH FLY_PACK_LOG_SINKS sink_count)
if(sink_count GREATER 1)
    message(FATAL_ERROR "Multiple active firmware log sinks: ${FLY_PACK_LOG_SINKS}")
elseif(sink_count EQUAL 1)
    _fly_link_interface(fly_board ${FLY_PACK_LOG_SINKS})
    target_compile_definitions(fly_board INTERFACE BOARD_LOG_HAS_SINK=1)
endif()

function(_fly_configure_actions firmware_target)
    foreach(entry IN LISTS FLY_PACK_ACTION_TARGETS)
        string(REPLACE ":" ";" fields "${entry}")
        list(GET fields 0 action)
        list(GET fields 1 provider)
        add_custom_target("fly_${action}_${provider}"
            COMMAND "${Python3_EXECUTABLE}" -B "${FLY_SDK_DIR}/tools/python/build.py"
                --project-dir "${FLY_WORKSPACE_DIR}" "${action}"
                --via "${provider}" "--build-type=$<CONFIG>"
            DEPENDS fly_check_sdk
            WORKING_DIRECTORY "${FLY_WORKSPACE_DIR}"
            USES_TERMINAL
            VERBATIM
        )
    endforeach()
    # OUTPUT_NAME、后缀和按配置选择的文件名由 CMake 在生成阶段统一求值。
    set(index "${CMAKE_BINARY_DIR}/actions.json")
    execute_process(
        COMMAND "${Python3_EXECUTABLE}" -B "${fly_project_actions}" index
            --project "${FLY_WORKSPACE_DIR}" --build-dir "${CMAKE_BINARY_DIR}"
            "--build-type=${CMAKE_BUILD_TYPE}" --target "${firmware_target}"
        COMMAND_ERROR_IS_FATAL ANY
    )
    file(GENERATE OUTPUT "${index}" INPUT "${index}.in")

    # 生成阶段后才能读取索引。显式 vscode 命令仍在 cmake -S 返回后立即刷新。
    set(ide_stamp "${CMAKE_CURRENT_BINARY_DIR}/CMakeFiles/fly-ide.stamp")
    add_custom_command(OUTPUT "${ide_stamp}"
        COMMAND "${Python3_EXECUTABLE}" -B "${FLY_SDK_DIR}/tools/python/project_ide.py"
            --project "${FLY_WORKSPACE_DIR}" --build-dir "${CMAKE_BINARY_DIR}"
            "--gdb=${CMAKE_GDB}" --automatic
        COMMAND "${CMAKE_COMMAND}" -E touch "${ide_stamp}"
        DEPENDS "${index}" "${FLY_SDK_DIR}/tools/python/project_ide.py"
        VERBATIM
    )
    add_custom_target(fly_update_ide DEPENDS "${ide_stamp}")
    add_dependencies("${firmware_target}" fly_update_ide)
endfunction()

# 由应用明确选择构建、调试和运行命令的主目标。
function(fly_configure_application target)
    if(FLY_BOARD_HOST)
        add_dependencies("${target}" fly_check_sdk)
    endif()
    set_target_properties("${target}" PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}")
    _fly_apply_project_warnings("${target}")
    fly_add_target_map("${target}")
    if(NOT FLY_BOARD_HOST)
        fly_add_target_bin("${target}" APPLICATION)
        add_custom_command(TARGET "${target}" POST_BUILD
            COMMAND "${Python3_EXECUTABLE}" -B "${fly_project_actions}" symbols
                --project "${FLY_WORKSPACE_DIR}" "--build-type=$<CONFIG>"
                --elf "$<TARGET_FILE:${target}>" --debug-file "${CMAKE_BINARY_DIR}/${target}.debug"
            VERBATIM)
        fly_add_target_memory_report("${target}")
    endif()
    foreach(entry IN LISTS FLY_PACK_TOOLS_CMAKE)
        include("${FLY_WORKSPACE_DIR}/${entry}")
    endforeach()
    _fly_configure_actions("${target}")
endfunction()
