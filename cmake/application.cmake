# 在应用根目录作用域装配，保留板卡、支持包和用户子目录共享的目标与配置。
set(fly_project_actions "${FLY_TOP_DIR}/tool/python/project_actions.py")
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
if(NOT FLY_BOARD_HOST AND NOT FLY_FIRMWARE_NAME MATCHES "^[A-Za-z0-9][A-Za-z0-9_-]*$")
    message(FATAL_ERROR "Use letters, digits, hyphens or underscores for FLY_FIRMWARE_NAME.")
endif()

# 同一目标可能混编上游源码，仅给工程与 SDK 自有目录中的 C/C++ 源码追加警告。
function(_fly_apply_project_warnings target)
    if(NOT PROJECT_WARNING_OPTIONS)
        return()
    endif()
    get_target_property(sources "${target}" SOURCES)
    get_target_property(base "${target}" SOURCE_DIR)
    foreach(source IN LISTS sources)
        cmake_path(ABSOLUTE_PATH source BASE_DIRECTORY "${base}" NORMALIZE)
        foreach(dir IN ITEMS "${FLY_WORKSPACE_DIR}/app" "${FLY_WORKSPACE_DIR}/boot" "${FLY_WORKSPACE_DIR}/board"
                             "${FLY_TOP_DIR}/arch" "${FLY_TOP_DIR}/templates" "${FLY_TOP_DIR}/package")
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
    target_link_libraries("${FLY_PACK_TARGET}" ${FLY_PACK_LOG_SINKS})
    target_compile_definitions("${FLY_PACK_TARGET}" PRIVATE BOARD_LOG_HAS_SINK=1)
endif()

function(_fly_configure_actions firmware_target)
    set(firmware_elf "${CMAKE_CURRENT_BINARY_DIR}/${firmware_target}${CMAKE_EXECUTABLE_SUFFIX}")
    foreach(entry IN LISTS FLY_PACK_ACTION_TARGETS)
        string(REPLACE ":" ";" fields "${entry}")
        list(GET fields 0 action)
        list(GET fields 1 provider)
        add_custom_target("fly_${action}_${provider}"
            COMMAND "${Python3_EXECUTABLE}" -B "${FLY_SDK_DIR}/tool/python/build.py"
                --project-dir "${FLY_WORKSPACE_DIR}" "${action}"
                --via "${provider}" "--build-type=$<CONFIG>"
            DEPENDS fly_check_sdk
            WORKING_DIRECTORY "${FLY_WORKSPACE_DIR}"
            USES_TERMINAL
            VERBATIM
        )
    endforeach()
    execute_process(
        COMMAND "${Python3_EXECUTABLE}" -B "${fly_project_actions}" index
            --project "${FLY_WORKSPACE_DIR}" --build-dir "${CMAKE_CURRENT_BINARY_DIR}"
            "--build-type=${CMAKE_BUILD_TYPE}" --elf "${firmware_elf}"
        COMMAND_ERROR_IS_FATAL ANY
    )
    # 显式 vscode 命令在配置完成后生成 IDE 文件，直接报告失败。
    if(NOT "$ENV{_FLY_DEFER_VSCODE}" STREQUAL "1")
        execute_process(
            COMMAND "${Python3_EXECUTABLE}" -B "${FLY_SDK_DIR}/tool/python/project_ide.py"
                --project "${FLY_WORKSPACE_DIR}" --build-dir "${CMAKE_CURRENT_BINARY_DIR}"
                "--build-type=${CMAKE_BUILD_TYPE}" --elf "${firmware_elf}" "--gdb=${CMAKE_GDB}"
            RESULT_VARIABLE ide_status
        )
        if(NOT ide_status EQUAL 0)
            message(WARNING "FLY could not generate debug configurations. See the diagnostic above.")
        endif()
    endif()
endfunction()

function(fly_finalize_application)
    fly_link_package_libraries("${FLY_PACK_TARGET}")

    # 子目录登记完自定义源码后再应用警告，避免遗漏用户追加的源文件。
    get_property(targets TARGET "${FLY_PACK_TARGET}" PROPERTY FLY_PROJECT_WARNING_TARGETS)
    foreach(target IN ITEMS "${FLY_PACK_TARGET}" ${targets})
        _fly_apply_project_warnings("${target}")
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
        # 需转换后发布的固件由转换目标提供最终分区和版本。
        get_property(transformed TARGET "${FLY_PACK_TARGET}" PROPERTY FLY_FIRMWARE_REQUIRES_TRANSFORM)
        if(NOT transformed)
            if(NOT FLY_APP_VERSION MATCHES "^[0-9]+[.][0-9]+[.][0-9]+$")
                message(FATAL_ERROR "FLY_APP_VERSION must be major.minor.patch.")
            endif()
            set_target_properties("${FLY_PACK_TARGET}" PROPERTIES
                FLY_FIRMWARE_PARTITION APP FLY_FIRMWARE_VERSION "${FLY_APP_VERSION}"
                FLY_FIRMWARE_ADDRESS "${FLY_FLASH_ADDRESS}" FLY_FIRMWARE_CAPACITY "${FLY_FLASH_SIZE}")
        endif()
    endif()

    foreach(entry IN LISTS FLY_PACK_TOOLS_CMAKE)
        include("${FLY_WORKSPACE_DIR}/${entry}")
    endforeach()
    _fly_configure_actions("${FLY_PACK_TARGET}")
endfunction()
