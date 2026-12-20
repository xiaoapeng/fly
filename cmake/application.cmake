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

    # APP 目标还编入板卡和组件源码，应用警告仅用于 app/。
    set(app_dir "${FLY_WORKSPACE_DIR}/app")
    get_target_property(app_sources "${FLY_PACK_TARGET}" SOURCES)
    foreach(source IN LISTS app_sources)
        cmake_path(IS_PREFIX app_dir "${source}" NORMALIZE in_app)
        if(in_app AND APP_WARNING_OPTIONS)
            set_property(SOURCE "${source}" APPEND PROPERTY COMPILE_OPTIONS
                ${APP_WARNING_OPTIONS})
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
            if(NOT FLY_APP_VERSION MATCHES "^[0-9]+[.][0-9]+[.][0-9]+$")
                message(FATAL_ERROR "FLY_APP_VERSION must be major.minor.patch.")
            endif()
            fly_add_firmware_image(default
                IMAGE_NAME "${FLY_FIRMWARE_NAME}" CHIP "${FLY_BOARD_CHIP}"
                FIRMWARE_TARGETS
                    "APP:${FLY_APP_VERSION}:${FLY_FLASH_ADDRESS}:${FLY_FLASH_SIZE}:${FLY_PACK_TARGET}"
            )
        endif()
    endif()

    foreach(entry IN LISTS FLY_PACK_TOOLS_CMAKE)
        include("${FLY_WORKSPACE_DIR}/${entry}")
    endforeach()
    _fly_configure_actions("${FLY_PACK_TARGET}")
endfunction()
