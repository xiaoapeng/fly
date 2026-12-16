set(FLY_BOARD_DIR "${CMAKE_CURRENT_LIST_DIR}")
include("${CMAKE_CURRENT_LIST_DIR}/timebase.cmake")
set(FLY_FLASH_ADDRESS "0x08000000")
set(FLY_FLASH_SIZE "0x00010000")

# 为已创建的 target 链接 GD32E23x，按板级 flash.ld 放置固件。
function(fly_configure_board target)
    if(NOT CONFIG_ARCH_GD32E23X)
        message(FATAL_ERROR "This project requires the GD32E23x architecture. Load its defconfig.")
    endif()

    target_sources(${target} PRIVATE
        "${FLY_BOARD_DIR}/board.c"
        "${FLY_BOARD_DIR}/log.c"
        "${FLY_BOARD_DIR}/reset.c"
    )
    target_include_directories(${target} PRIVATE "${FLY_BOARD_DIR}/include")
    target_link_libraries(${target} arch-gd32e23x c m gcc)
    set(linker_script "${FLY_BOARD_DIR}/flash.ld")
    target_link_options(${target} PRIVATE "-T${linker_script}")
    set_property(TARGET ${target} APPEND PROPERTY LINK_DEPENDS "${linker_script}")
endfunction()
