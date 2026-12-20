set(FLY_BOARD_DIR "${CMAKE_CURRENT_LIST_DIR}")
include("${CMAKE_CURRENT_LIST_DIR}/timebase.cmake")

set(FLY_FLASH_ADDRESS "0x00000000")
set(FLY_FLASH_SIZE "0x00027000")

# 为已创建的 target 链接 EOS S3，使加载器能从 SRAM 零地址移交控制权。
function(fly_configure_board target)
    if(NOT TARGET arch-quicklogic-eos-s3)
        message(FATAL_ERROR "The board requires arch-quicklogic-eos-s3. Load its defconfig.")
    endif()

    target_sources(${target} INTERFACE
        "${FLY_BOARD_DIR}/board.c"
        "${FLY_BOARD_DIR}/log.c"
        "${FLY_BOARD_DIR}/reset.c"
    )
    target_include_directories(${target} INTERFACE "${FLY_BOARD_DIR}/include")
    _fly_link_interface(${target} arch-quicklogic-eos-s3)
    set(linker_script "${FLY_BOARD_DIR}/sram.ld")
    target_link_options(${target} INTERFACE "-T${linker_script}")
    set_property(TARGET ${target} APPEND PROPERTY INTERFACE_LINK_DEPENDS "${linker_script}")
endfunction()
