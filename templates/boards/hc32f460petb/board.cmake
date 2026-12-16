set(FLY_BOARD_DIR "${CMAKE_CURRENT_LIST_DIR}")
include("${CMAKE_CURRENT_LIST_DIR}/timebase.cmake")
set(FLY_FLASH_ADDRESS "0x00000000")
set(FLY_FLASH_SIZE "0x0007FFE0")

# 为已创建的 target 链接 HC32F460，使用带 ICG 配置区的板级布局。
function(fly_configure_board target)
    if(NOT TARGET arch-hc32f460)
        message(FATAL_ERROR "This board requires the HC32F460 architecture target.")
    endif()

    target_sources(${target} PRIVATE
        "${FLY_BOARD_DIR}/board.c"
        "${FLY_BOARD_DIR}/log.c"
        "${FLY_BOARD_DIR}/reset.c"
    )
    target_include_directories(${target} PRIVATE "${FLY_BOARD_DIR}/include")
    target_link_libraries(${target} arch-hc32f460 c m gcc)
    set(linker_script "${FLY_BOARD_DIR}/flash.ld")
    target_link_options(${target} PRIVATE "-T${linker_script}")
    set_property(TARGET ${target} APPEND PROPERTY LINK_DEPENDS "${linker_script}")
endfunction()
