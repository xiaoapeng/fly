set(FLY_BOARD_DIR "${CMAKE_CURRENT_LIST_DIR}")
include("${CMAKE_CURRENT_LIST_DIR}/timebase.cmake")

set(FLY_FLASH_ADDRESS "0x10090000")
set(FLY_FLASH_SIZE "0x00030000")

# 为已创建的 target 链接 NPCX9M6F，让 ROM 加载的应用在代码 SRAM 中执行。
function(fly_configure_board target)
    if(NOT TARGET arch-npcx9m6f)
        message(FATAL_ERROR "The board requires arch-npcx9m6f. Load its defconfig.")
    endif()

    target_sources(${target} INTERFACE
        "${FLY_BOARD_DIR}/board.c"
        "${FLY_BOARD_DIR}/log.c"
        "${FLY_BOARD_DIR}/reset.c"
    )
    target_include_directories(${target} INTERFACE "${FLY_BOARD_DIR}/include")
    _fly_link_interface(${target} arch-npcx9m6f)
    set(linker_script "${FLY_BOARD_DIR}/sram.ld")
    target_link_options(${target} INTERFACE "-T${linker_script}")
    set_property(TARGET ${target} APPEND PROPERTY INTERFACE_LINK_DEPENDS "${linker_script}")
endfunction()
