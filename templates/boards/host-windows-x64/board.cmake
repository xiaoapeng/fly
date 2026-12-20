set(FLY_BOARD_HOST TRUE)

function(fly_configure_board target)
    if(NOT CONFIG_ARCH_X64_WINDOWS OR NOT CMAKE_HOST_SYSTEM_NAME STREQUAL "Windows")
        message(FATAL_ERROR "This application requires a Windows x86-64 host and its original defconfig.")
    endif()

    target_sources(${target} INTERFACE "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/target.c")
endfunction()
