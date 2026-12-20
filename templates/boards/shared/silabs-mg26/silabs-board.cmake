set(FLY_BOARD_DIR "${CMAKE_CURRENT_LIST_DIR}")
include("${CMAKE_CURRENT_LIST_DIR}/timebase.cmake")
set(FLY_FLASH_ADDRESS 0x08000000)
# 仿真模型将前 399 页映射为应用镜像区。
set(FLY_FLASH_SIZE 0x0031E000)

# 为已创建的 target 链接 FLY_SILABS_ARCH_TARGET 并按模型布局生成链接脚本。
function(fly_configure_board target)
    if(NOT TARGET "${FLY_SILABS_ARCH_TARGET}")
        message(FATAL_ERROR "The board requires ${FLY_SILABS_ARCH_TARGET}. Load its defconfig.")
    endif()

    target_sources("${target}" INTERFACE
        "${FLY_BOARD_DIR}/board.c"
        "${FLY_BOARD_DIR}/log.c"
        "${FLY_BOARD_DIR}/reset.c"
    )
    target_include_directories("${target}" INTERFACE "${FLY_BOARD_DIR}/include")
    _fly_link_interface("${target}" "${FLY_SILABS_ARCH_TARGET}" c m gcc)

    set(linker_script "${CMAKE_CURRENT_BINARY_DIR}/${target}.ld")
    configure_file("${FLY_BOARD_DIR}/flash.ld.in" "${linker_script}" @ONLY)
    target_link_options("${target}" INTERFACE "-T${linker_script}")
    set_property(TARGET "${target}" APPEND PROPERTY INTERFACE_LINK_DEPENDS "${linker_script}")
endfunction()
