include_guard(GLOBAL)
include("${CMAKE_CURRENT_LIST_DIR}/timebase.cmake")

# 为已创建的 target 链接 nRF52840，按板卡提供的存储范围生成链接脚本。
function(fly_configure_board target)
    if(NOT TARGET arch-nrf52840)
        message(FATAL_ERROR "The board requires arch-nrf52840. Load its defconfig.")
    endif()

    target_sources(${target} INTERFACE
        "${FLY_BOARD_DIR}/board.c"
        "${FLY_BOARD_DIR}/log.c"
        "${FLY_BOARD_DIR}/reset.c"
    )
    target_include_directories(${target} INTERFACE "${FLY_BOARD_DIR}/include")
    _fly_link_interface(${target} arch-nrf52840)
    set(linker_script "${CMAKE_CURRENT_BINARY_DIR}/${target}.ld")
    configure_file("${FLY_BOARD_DIR}/flash.ld.in" "${linker_script}" @ONLY)
    target_link_options(${target} INTERFACE "-T${linker_script}")
    set_property(TARGET ${target} APPEND PROPERTY INTERFACE_LINK_DEPENDS "${linker_script}")
endfunction()
