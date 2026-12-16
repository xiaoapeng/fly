set(FLY_BOARD_DIR "${CMAKE_CURRENT_LIST_DIR}")
include("${CMAKE_CURRENT_LIST_DIR}/timebase.cmake")
set(FLY_FLASH_ADDRESS "0x08000000")
set(FLY_FLASH_SIZE "0x00080000")

# 为已创建的 target 指定 GD32E535 器件宏、芯片目标和 Flash 布局。
function(fly_configure_board target)
    if(NOT CONFIG_ARCH_GD32E53X)
        message(FATAL_ERROR "This project requires the GD32E53x architecture. Load its defconfig.")
    endif()

    target_sources(${target} PRIVATE
        "${FLY_BOARD_DIR}/board.c"
        "${FLY_BOARD_DIR}/log.c"
        "${FLY_BOARD_DIR}/reset.c"
    )
    target_include_directories(${target} PRIVATE "${FLY_BOARD_DIR}/include")
    target_compile_definitions(${target} PRIVATE GD32E535)
    target_link_libraries(${target} arch-gd32e53x c m gcc)
    set(linker_script "${FLY_BOARD_DIR}/flash.ld")
    target_link_options(${target} PRIVATE "-T${linker_script}")
    set_property(TARGET ${target} APPEND PROPERTY LINK_DEPENDS "${linker_script}")
endfunction()
