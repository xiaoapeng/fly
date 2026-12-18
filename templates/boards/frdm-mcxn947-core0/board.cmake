set(FLY_BOARD_DIR "${CMAKE_CURRENT_LIST_DIR}")
include("${CMAKE_CURRENT_LIST_DIR}/timebase.cmake")
set(FLY_FLASH_ADDRESS "0x00000000")
set(_partitions "${FLY_TOP_DIR}/tool/python/partitions.py")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
    "${FLY_WORKSPACE_DIR}/partitions.json" "${_partitions}"
    "${FLY_TOP_DIR}/arch/mcxn947/flash.json")
execute_process(COMMAND "${Python3_EXECUTABLE}" -B "${_partitions}"
    --project "${FLY_WORKSPACE_DIR}" --output "${CMAKE_CURRENT_BINARY_DIR}"
    COMMAND_ERROR_IS_FATAL ANY)
include("${CMAKE_CURRENT_BINARY_DIR}/partitions.cmake")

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
    if(FLY_STORAGE_COUNT)
        fly_link_mcxn947_flash(${target})
        target_sources(${target} PRIVATE "${FLY_BOARD_DIR}/flash.c")
        target_include_directories(${target} PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
        target_compile_definitions(${target} PRIVATE CONFIG_BOARD_FLASH=1)
        target_link_options(${target} BEFORE PRIVATE "-Wl,--defsym=__flash_capacity__=${FLY_FLASH_SIZE}")
    endif()
    set(linker_script "${FLY_BOARD_DIR}/MCXN947_cm33_core0_flash.ld")
    target_link_options(${target} PRIVATE
        "-T${linker_script}"
        "-Wl,--defsym=__stack_size__=0x1000"
    )
    set_property(TARGET ${target} APPEND PROPERTY LINK_DEPENDS "${linker_script}")
endfunction()
