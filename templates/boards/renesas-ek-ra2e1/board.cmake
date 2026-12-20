set(FLY_BOARD_DIR "${CMAKE_CURRENT_LIST_DIR}")
include("${CMAKE_CURRENT_LIST_DIR}/timebase.cmake")
set(FLY_FLASH_ADDRESS "0x00000000")
set(FLY_FLASH_SIZE "0x00020000")

# 为已创建的 target 链接 RA2E1，按板级 flash.ld 放置固件。
function(fly_configure_board target)
    if(NOT TARGET arch-ra2e1a9)
        message(FATAL_ERROR "This board requires the RA2E1A9 target.")
    endif()

    target_sources(${target} INTERFACE
        "${FLY_BOARD_DIR}/board.c"
        "${FLY_BOARD_DIR}/log.c"
        "${FLY_BOARD_DIR}/reset.c"
    )
    target_include_directories(${target} INTERFACE "${FLY_BOARD_DIR}/include")
    _fly_link_interface(${target} arch-ra2e1a9 c m gcc)
    set(linker_script "${FLY_BOARD_DIR}/flash.ld")
    target_link_options(${target} INTERFACE "-T${linker_script}")
    set_property(TARGET ${target} APPEND PROPERTY INTERFACE_LINK_DEPENDS "${linker_script}")
endfunction()
