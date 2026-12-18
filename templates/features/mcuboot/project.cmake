# 可选分区容量（KiB），未设置时采用板卡默认值。主槽与次槽使用相同的镜像容量。
# set(APP_MCUBOOT_BOOT_KIB 80)
# set(APP_MCUBOOT_SLOT_KIB 512)
include("${FLY_TOP_DIR}/package/mcuboot/mcuboot.cmake")
get_property(board_port TARGET "${FLY_PACK_TARGET}" PROPERTY FLY_BOARD_MCUBOOT_PORT)
if(NOT board_port)
    message(FATAL_ERROR "The selected board does not provide FLY_BOARD_MCUBOOT_PORT")
endif()
include("${board_port}")
set(trusted_key "${CMAKE_CURRENT_LIST_DIR}/public.pem")
include("${FLY_TOP_DIR}/package/mcuboot/engine.cmake")
fly_add_mcuboot_engine(fly_boot APP "${FLY_PACK_TARGET}" PUBLIC_KEY "${trusted_key}")

set(FLY_RELEASE_VERSION_ENV FLY_MCUBOOT_VERSION CACHE INTERNAL "Release version override")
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
