# 板卡只为现有目标补齐硬件源码、配置头文件和链接布局。
function(fly_configure_mcuboot name)
    cmake_parse_arguments(PARSE_ARGV 1 args "" "PUBLIC_KEY" "")
    if(args_UNPARSED_ARGUMENTS OR args_KEYWORDS_MISSING_VALUES OR NOT TARGET "${name}" OR NOT args_PUBLIC_KEY)
        message(FATAL_ERROR "Expected an existing BOOT target and PUBLIC_KEY")
    endif()
    get_property(boot_partition TARGET "${name}" PROPERTY FLY_FIRMWARE_PARTITION)
    if(NOT boot_partition STREQUAL "BOOT")
        message(FATAL_ERROR "MCUboot requires a target bound to the BOOT partition")
    endif()
    get_target_property(board_port fly_board FLY_BOARD_MCUBOOT_PORT)
    if(NOT board_port)
        message(FATAL_ERROR "The selected board does not provide FLY_BOARD_MCUBOOT_PORT")
    endif()
    include("${board_port}")
    include("${FLY_TOP_DIR}/cmake/fetch_git_project.cmake")
    fly_fetch_git_project(mcuboot
        GIT_REPOSITORY "https://github.com/mcu-tools/mcuboot.git"
        GIT_TAG "725d63c9d5bc1bb572d802e7a768daf504186daf"
        SPARSE_PATHS boot/bootutil ext/tinycrypt sim/mcuboot-sys/csupport
        SOURCE_DIR_VAR boot_source)
    fly_fetch_git_project(mcuboot-mbedtls
        GIT_REPOSITORY "https://github.com/Mbed-TLS/mbedtls.git"
        GIT_TAG "2ca6c285a0dd3f33982dd57299012dacab1ff206"
        SPARSE_PATHS include library
        SOURCE_DIR_VAR mbedtls_source)
    set(mcuboot_package "${CMAKE_CURRENT_FUNCTION_LIST_DIR}")
    set(dir "${mcuboot_package}/src")
    set(upstream "${boot_source}/boot/bootutil")
    set(tiny "${boot_source}/ext/tinycrypt/lib")
    set(output "${CMAKE_CURRENT_BINARY_DIR}/mcuboot")
    add_custom_command(OUTPUT "${output}/trusted_key.inc"
        COMMAND "${Python3_EXECUTABLE}" -B "${mcuboot_package}/public_key.py" "${args_PUBLIC_KEY}" "${output}/trusted_key.inc"
        DEPENDS "${args_PUBLIC_KEY}" "${mcuboot_package}/public_key.py" "${mcuboot_package}/mcuboot_image.py" VERBATIM)

    set(engine "${name}_engine")
    add_library(${engine} OBJECT
        "${dir}/trusted_key.c" "${output}/trusted_key.inc"
        "${mbedtls_source}/library/asn1parse.c" "${mbedtls_source}/library/platform_util.c")
    foreach(source IN ITEMS loader swap_offset swap_misc bootutil_public bootutil_misc bootutil_area
            bootutil_loader bootutil_find_key bootutil_img_hash bootutil_img_security_cnt
            image_validate image_ecdsa tlv fault_injection_hardening)
        target_sources(${engine} PRIVATE "${upstream}/src/${source}.c")
    endforeach()
    foreach(source IN ITEMS utils sha256 ecc ecc_dsa ecc_platform_specific)
        target_sources(${engine} PRIVATE "${tiny}/source/${source}.c")
    endforeach()
    # 板卡通过 ld --wrap 接入镜像校验。保留该翻译单元的外部调用边界，避免 LTO 绕过包装函数。
    set_property(SOURCE "${upstream}/src/image_validate.c" APPEND PROPERTY COMPILE_OPTIONS -fno-lto)
    target_compile_options(${engine} PRIVATE -UNDEBUG)
    target_include_directories(${engine} PUBLIC "${output}"
        "${upstream}/include" "${boot_source}/sim/mcuboot-sys/csupport"
        "${tiny}/include" "${mbedtls_source}/include")
    target_include_directories(${engine} SYSTEM PUBLIC "${upstream}/src")
    target_compile_definitions(${engine} PUBLIC MBEDTLS_CONFIG_FILE="config-asn1.h")

    target_link_libraries(${name} PRIVATE ${engine} c gcc)
    # APP 只通过显式链接取得运行支持，不能随 fly::packages 隐式引入。
    add_library(fly_mcuboot_app INTERFACE)
    _fly_add_component_alias(mcuboot-app fly_mcuboot_app)
    _fly_link_interface(fly_mcuboot_app ${engine})
    target_sources(fly_mcuboot_app INTERFACE "${dir}/boot_control.c")
    if(CONFIG_BOARD_UPDATE)
        target_sources(fly_mcuboot_app INTERFACE "${dir}/update.c")
    endif()
    fly_configure_mcuboot_port(${name} ${engine} fly_mcuboot_app)
    set_target_properties(${name} PROPERTIES
        FLY_MCUBOOT_TRUSTED_PUBLIC_KEY "${args_PUBLIC_KEY}")
    foreach(field IN ITEMS HEADER_SIZE SLOT_SIZE ALIGN TRAILER_SIZE)
        set_property(TARGET ${name} PROPERTY FLY_MCUBOOT_${field} "${FLY_MCUBOOT_${field}}")
    endforeach()
    fly_add_target_bin(${name})
    fly_add_target_map(${name})

    _fly_apply_project_warnings(${name})
    _fly_apply_project_warnings(${engine})
endfunction()
