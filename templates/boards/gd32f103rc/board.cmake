set(FLY_BOARD_DIR "${CMAKE_CURRENT_LIST_DIR}")
include("${CMAKE_CURRENT_LIST_DIR}/timebase.cmake")
set(FLY_FLASH_ADDRESS "0x08000000")
set(FLY_FLASH_SIZE "0x00040000")

# 为已创建的 target 选择 GD32F10x 高密度芯片目标及其启动文件。
function(fly_configure_board target)
    if(NOT CONFIG_ARCH_GD32F10X)
        message(FATAL_ERROR "This project requires the GD32F10x architecture. Load its defconfig.")
    endif()

    target_sources(${target} INTERFACE
        "${FLY_BOARD_DIR}/board.c"
        "${FLY_BOARD_DIR}/log.c"
        "${FLY_BOARD_DIR}/reset.c"
    )
    target_include_directories(${target} INTERFACE "${FLY_BOARD_DIR}/include")
    _fly_link_interface(${target} arch-gd32f10x-hd c m gcc)
    set(linker_script "${FLY_BOARD_DIR}/flash.ld")
    target_link_options(${target} INTERFACE "-T${linker_script}")
    set_property(TARGET ${target} APPEND PROPERTY INTERFACE_LINK_DEPENDS "${linker_script}")
endfunction()
