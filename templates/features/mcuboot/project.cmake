# Dependencies are fetched only by projects that selected MCUboot.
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
fly_fetch_git_project(mcuboot-mcx-flash
    GIT_REPOSITORY "https://github.com/nxp-mcuxpresso/mcuxsdk-core.git"
    GIT_TAG "2893c6df8c59f5763476300b584907c4d59ff2e2"
    SPARSE_PATHS drivers/flash_k4
    SOURCE_DIR_VAR flash_source)

include("${FLY_TOP_DIR}/package/mcuboot/mcuboot.cmake")
include("${FLY_TOP_DIR}/package/mcuboot/mcxn947/port.cmake")
set(trusted_key "${CMAKE_CURRENT_LIST_DIR}/public.pem")
fly_add_mcxn947_bootloader(fly_boot APP "${FLY_PACK_TARGET}"
    MCUBOOT_DIR "${boot_source}" MBEDTLS_DIR "${mbedtls_source}"
    K4_DIR "${flash_source}/drivers/flash_k4" PUBLIC_KEY "${trusted_key}")
target_sources("${FLY_PACK_TARGET}" PRIVATE "${FLY_WORKSPACE_DIR}/app/biz/update.c")
target_compile_definitions("${FLY_PACK_TARGET}" PRIVATE FLY_APP_STACK_WORDS=2048)
target_link_options("${FLY_PACK_TARGET}" BEFORE PRIVATE
    "-Wl,--defsym=__app_origin__=${FLY_MCUBOOT_APP_ADDRESS}"
    "-Wl,--defsym=__app_size__=${FLY_MCUBOOT_APP_SIZE}"
    "-Wl,--defsym=__app_stack_size__=0x2000")

set(FLY_MCUBOOT_VERSION "1.0.0+0" CACHE STRING "Signed application version")
if(DEFINED ENV{FLY_MCUBOOT_VERSION})
    set(FLY_MCUBOOT_VERSION "$ENV{FLY_MCUBOOT_VERSION}" CACHE STRING "Signed application version" FORCE)
endif()

function(app_configure_firmware)
    fly_add_mcuboot_image(app TARGET "${FLY_PACK_TARGET}" VERSION "${FLY_MCUBOOT_VERSION}"
        HEADER_SIZE "${FLY_MCUBOOT_HEADER_SIZE}" SLOT_SIZE "${FLY_MCUBOOT_SLOT_SIZE}"
        ALIGN "${FLY_MCUBOOT_ALIGN}" TRUSTED_PUBLIC_KEY "${trusted_key}"
        LAYOUT "${FLY_MCUBOOT_LAYOUT}" BOOT_TARGET fly_boot TRAILER_SIZE "${FLY_MCUBOOT_SECTOR_SIZE}")
    set(signed_app "APP:${FLY_MCUBOOT_PRIMARY_ADDRESS}:app")
    fly_add_firmware_image(default IMAGE_NAME "${FLY_FIRMWARE_NAME}" CHIP "${FLY_BOARD_CHIP}"
        FIRMWARE_TARGETS "BOOT:2.5.0:${FLY_MCUBOOT_BOOT_ADDRESS}:${FLY_MCUBOOT_BOOT_SIZE}:fly_boot" "${signed_app}")
    fly_add_firmware_image(app-only IMAGE_NAME "${FLY_FIRMWARE_NAME}" CHIP "${FLY_BOARD_CHIP}"
        FIRMWARE_TARGETS "${signed_app}")
endfunction()
