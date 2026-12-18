include("${CMAKE_CURRENT_LIST_DIR}/layout.cmake")

function(fly_configure_mcuboot_port name engine app)
    fly_fetch_git_project(mcuboot-mcx-flash
        GIT_REPOSITORY "https://github.com/nxp-mcuxpresso/mcuxsdk-core.git"
        GIT_TAG "2893c6df8c59f5763476300b584907c4d59ff2e2"
        SPARSE_PATHS drivers/flash_k4
        SOURCE_DIR_VAR flash_source)
    set(k4_dir "${flash_source}/drivers/flash_k4")
    set(dir "${CMAKE_CURRENT_FUNCTION_LIST_DIR}")
    set(output "${CMAKE_CURRENT_BINARY_DIR}/mcuboot")
    configure_file("${dir}/layout.h.in" "${output}/layout.h" @ONLY)
    configure_file("${dir}/boot.ld.in" "${output}/boot.ld" @ONLY)

    target_sources(${engine} PRIVATE
        "${FLY_TOP_DIR}/arch/mcxn947/mcuboot/flash.c" "${k4_dir}/fsl_k4_controller.c")
    # 上游 csupport 也提供 mcuboot_config，同名头文件必须优先使用板卡配置。
    target_include_directories(${engine} BEFORE PUBLIC "${dir}" "${k4_dir}"
        "$<TARGET_PROPERTY:arch-mcxn947-core0,INTERFACE_INCLUDE_DIRECTORIES>")
    target_compile_definitions(${engine} PUBLIC FLASH_DRIVER_IS_FLASH_RESIDENT=1
        "$<TARGET_PROPERTY:arch-mcxn947-core0,INTERFACE_COMPILE_DEFINITIONS>")

    target_sources(${name} PRIVATE "${dir}/boot.c")
    # 布局和向量校验始终生效，只有记录拒绝原因的包装函数依赖 RTT。
    target_link_options(${name} PRIVATE -nostartfiles "-T${output}/boot.ld" "-Wl,--wrap=bootutil_img_validate")
    if(CONFIG_PACKAGE_SEGGER_RTT)
        target_sources(${engine} PRIVATE "${dir}/boot_log.c")
        target_include_directories(${engine} PRIVATE "$<TARGET_PROPERTY:segger-rtt,INTERFACE_INCLUDE_DIRECTORIES>")
        target_compile_definitions(${engine} PRIVATE "$<TARGET_PROPERTY:segger-rtt,INTERFACE_COMPILE_DEFINITIONS>")
        target_link_libraries(${name} PRIVATE segger-rtt)
        target_link_options(${name} PRIVATE
            "-Wl,--wrap=bootutil_tlv_iter_next,--wrap=boot_fih_memequal,--wrap=bootutil_find_key,--wrap=bootutil_verify_sig")
    else()
        target_compile_definitions(${engine} PUBLIC FLY_BOOT_SILENT=1)
    endif()
    set_property(TARGET ${name} APPEND PROPERTY LINK_DEPENDS "${output}/boot.ld")
    set_property(TARGET ${name} PROPERTY FLY_MCUBOOT_LAYOUT "${FLY_MCUBOOT_LAYOUT}")
    set_property(TARGET ${name} PROPERTY FLY_MCUBOOT_LAYOUT_PROFILE "${output}/layout.json")

    target_sources(${app} PRIVATE "${dir}/app_port.c")
    target_link_options(${app} BEFORE PRIVATE
        "-Wl,--defsym=__app_origin__=${FLY_MCUBOOT_APP_ADDRESS}"
        "-Wl,--defsym=__app_size__=${FLY_MCUBOOT_APP_SIZE}"
        "-Wl,--defsym=__app_stack_size__=0x2000")
endfunction()
