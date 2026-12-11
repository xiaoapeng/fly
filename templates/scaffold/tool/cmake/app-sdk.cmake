set(app_sdk_setup "${CMAKE_CURRENT_LIST_DIR}/../python/setup_fly.py")
set(app_sdk_input "${FLY_SDK_DIR}")
function(app_resolve_sdk)
    # Recover when CMake's cached SDK interpreter has been removed.
    if(FLY_RESOLVED_SDK_DIR AND Python3_EXECUTABLE AND NOT EXISTS "${Python3_EXECUTABLE}")
        file(TO_CMAKE_PATH "${Python3_EXECUTABLE}" app_cached_python)
        if(app_cached_python MATCHES "^(.+)/\\.venv/(bin/python|Scripts/python\\.exe)$")
            # Resolve the checkout instead of following the venv's Python symlink.
            file(REAL_PATH "${CMAKE_MATCH_1}" app_cached_python_sdk)
            if(app_cached_python_sdk STREQUAL FLY_RESOLVED_SDK_DIR)
                unset(Python3_EXECUTABLE CACHE)
                unset(Python3_EXECUTABLE)
            endif()
        endif()
    endif()
    find_package(Python3 3.8 COMPONENTS Interpreter REQUIRED)
    execute_process(
        COMMAND "${Python3_EXECUTABLE}" -B "${app_sdk_setup}" --resolve "--sdk-dir=${app_sdk_input}"
        OUTPUT_VARIABLE resolved_sdk
        OUTPUT_STRIP_TRAILING_WHITESPACE
        COMMAND_ERROR_IS_FATAL ANY
    )
    set(Python3_EXECUTABLE "${Python3_EXECUTABLE}" PARENT_SCOPE)
    set(FLY_SDK_DIR "${resolved_sdk}" PARENT_SCOPE)
endfunction()
app_resolve_sdk()

if(EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/fly.lock")
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/fly.lock")
endif()

function(app_add_sdk_check firmware_target)
    # Trigger SDK resolution again if the configured interpreter is removed.
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${Python3_EXECUTABLE}")
    add_custom_target(fly_check_sdk
        COMMAND "${Python3_EXECUTABLE}" -B "${app_sdk_setup}" --resolve
            "--sdk-dir=${app_sdk_input}" "--configured-sdk-dir=${FLY_SDK_DIR}"
        VERBATIM
    )
    add_dependencies("${firmware_target}" fly_check_sdk)
endfunction()
