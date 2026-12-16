include("${CMAKE_CURRENT_LIST_DIR}/layout.cmake")

function(fly_add_board_mcuboot name)
    cmake_parse_arguments(PARSE_ARGV 1 port "" "APP;MCUBOOT_DIR;MBEDTLS_DIR;PUBLIC_KEY" "")
    if(port_UNPARSED_ARGUMENTS OR NOT TARGET "${port_APP}" OR NOT port_PUBLIC_KEY
       OR NOT port_MCUBOOT_DIR OR NOT port_MBEDTLS_DIR)
        message(FATAL_ERROR "Expected APP, MCUBOOT_DIR, MBEDTLS_DIR and PUBLIC_KEY")
    endif()
    fly_fetch_git_project(mcuboot-mcx-flash
        GIT_REPOSITORY "https://github.com/nxp-mcuxpresso/mcuxsdk-core.git"
        GIT_TAG "2893c6df8c59f5763476300b584907c4d59ff2e2"
        SPARSE_PATHS drivers/flash_k4
        SOURCE_DIR_VAR flash_source)
    set(k4_dir "${flash_source}/drivers/flash_k4")
    set(mcuboot_package "${FLY_TOP_DIR}/package/mcuboot")
    set(dir "${CMAKE_CURRENT_FUNCTION_LIST_DIR}")
    set(upstream "${port_MCUBOOT_DIR}/boot/bootutil")
    set(tiny "${port_MCUBOOT_DIR}/ext/tinycrypt/lib")
    set(output "${CMAKE_CURRENT_BINARY_DIR}/mcuboot")
    configure_file("${dir}/layout.h.in" "${output}/layout.h" @ONLY)
    configure_file("${dir}/boot.ld.in" "${output}/boot.ld" @ONLY)
    add_custom_command(OUTPUT "${output}/trusted_key.inc"
        COMMAND "${Python3_EXECUTABLE}" -B "${mcuboot_package}/public_key.py" "${port_PUBLIC_KEY}" "${output}/trusted_key.inc"
        DEPENDS "${port_PUBLIC_KEY}" "${mcuboot_package}/public_key.py" "${mcuboot_package}/mcuboot_image.py" VERBATIM)

    set(engine "${name}_engine")
    add_library(${engine} OBJECT
        "${FLY_TOP_DIR}/arch/mcxn947/mcuboot/flash.c" "${dir}/trusted_key.c" "${output}/trusted_key.inc"
        "${dir}/boot_log.c"
        "${k4_dir}/fsl_k4_controller.c"
        "${port_MBEDTLS_DIR}/library/asn1parse.c" "${port_MBEDTLS_DIR}/library/platform_util.c")
    foreach(source IN ITEMS loader swap_offset swap_misc bootutil_public bootutil_misc bootutil_area
            bootutil_loader bootutil_find_key bootutil_img_hash bootutil_img_security_cnt
            image_validate image_ecdsa tlv fault_injection_hardening)
        target_sources(${engine} PRIVATE "${upstream}/src/${source}.c")
    endforeach()
    foreach(source IN ITEMS utils sha256 ecc ecc_dsa ecc_platform_specific)
        target_sources(${engine} PRIVATE "${tiny}/source/${source}.c")
    endforeach()
    target_compile_options(${engine} PRIVATE -Os -g -UNDEBUG)
    target_include_directories(${engine} PUBLIC "${dir}" "${output}"
        "${upstream}/include" "${port_MCUBOOT_DIR}/sim/mcuboot-sys/csupport"
        "${tiny}/include" "${port_MBEDTLS_DIR}/include" "${k4_dir}"
        "$<TARGET_PROPERTY:arch-mcxn947-core0,INTERFACE_INCLUDE_DIRECTORIES>"
        "$<TARGET_PROPERTY:segger-rtt,INTERFACE_INCLUDE_DIRECTORIES>")
    target_include_directories(${engine} SYSTEM PUBLIC "${upstream}/src")
    target_compile_definitions(${engine} PUBLIC MBEDTLS_CONFIG_FILE="config-asn1.h"
        FLASH_DRIVER_IS_FLASH_RESIDENT=1
        "$<TARGET_PROPERTY:arch-mcxn947-core0,INTERFACE_COMPILE_DEFINITIONS>"
        PRIVATE "$<TARGET_PROPERTY:segger-rtt,INTERFACE_COMPILE_DEFINITIONS>")
    add_executable(${name} "${dir}/boot.c")
    target_link_libraries(${name} PRIVATE ${engine} segger-rtt c gcc)
    target_compile_options(${name} PRIVATE -Os -g)
    target_link_options(${name} PRIVATE -nostartfiles "-T${output}/boot.ld"
        "-Wl,--wrap=bootutil_img_validate,--wrap=bootutil_tlv_iter_next,--wrap=boot_fih_memequal,--wrap=bootutil_find_key,--wrap=bootutil_verify_sig")
    set_property(TARGET ${name} APPEND PROPERTY LINK_DEPENDS "${output}/boot.ld")
    set_property(TARGET ${name} PROPERTY FLY_MCUBOOT_LAYOUT "${FLY_MCUBOOT_LAYOUT}")
    set_property(TARGET ${name} PROPERTY FLY_MCUBOOT_LAYOUT_PROFILE "${dir}/legacy-layout.json")
    fly_add_target_bin(${name})
    fly_add_target_map(${name})

    target_sources(${port_APP} PRIVATE "${dir}/boot_control.c")
    if(CONFIG_PACKAGE_MCUBOOT_UPDATE)
        target_sources(${port_APP} PRIVATE "${dir}/update.c")
    endif()
    target_compile_definitions(${port_APP} PRIVATE FLY_APP_STACK_WORDS=2048)
    target_link_options(${port_APP} BEFORE PRIVATE
        "-Wl,--defsym=__app_origin__=${FLY_MCUBOOT_APP_ADDRESS}"
        "-Wl,--defsym=__app_size__=${FLY_MCUBOOT_APP_SIZE}"
        "-Wl,--defsym=__app_stack_size__=0x2000")
    target_link_libraries(${port_APP} ${engine})
endfunction()
