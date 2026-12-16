set(FLY_BOARD_DIR "${CMAKE_CURRENT_LIST_DIR}")
include("${CMAKE_CURRENT_LIST_DIR}/timebase.cmake")
set(FLY_FLASH_ADDRESS "0x00000000")
# APP 分区止于 Core 1 镜像的起始地址。
set(FLY_FLASH_SIZE "0x000C0000")

# 为已创建的 target 配置 MCXN947 Core 0 时钟、链接布局和 MCUboot 适配入口。
function(fly_configure_board target)
    if(NOT CONFIG_ARCH_MCXN947)
        message(FATAL_ERROR "This project requires the MCXN947 architecture. Load its defconfig.")
    endif()

    target_sources(${target} PRIVATE
        "${FLY_BOARD_DIR}/board.c"
        "${FLY_BOARD_DIR}/log.c"
        "${FLY_BOARD_DIR}/reset.c"
        "${FLY_BOARD_DIR}/clock_config.c"
    )
    target_include_directories(${target} PRIVATE "${FLY_BOARD_DIR}/include")
    target_link_libraries(${target} arch-mcxn947-core0 c rdimon m gcc)
    set_property(TARGET ${target} PROPERTY FLY_BOARD_MCUBOOT_PORT
        "${FLY_TOP_DIR}/templates/boards/frdm-mcxn947-core0/mcuboot/port.cmake")
    set(linker_script "${FLY_BOARD_DIR}/MCXN947_cm33_core0_flash.ld")
    target_link_options(${target} PRIVATE
        "-T${linker_script}"
        "-Wl,--defsym=__stack_size__=0x1000"
    )
    set_property(TARGET ${target} APPEND PROPERTY LINK_DEPENDS "${linker_script}")
endfunction()
