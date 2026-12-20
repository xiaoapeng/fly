# APP 签名
fly_add_mcuboot_image(app_signed
    TARGET "${FLY_PACK_TARGET}"
    BOOT_TARGET fly_boot
    VERSION "${FLY_APP_VERSION}"
)

# 工厂包和 OTA 升级包
fly_add_firmware_image(default TARGETS fly_boot app_signed)
fly_add_firmware_image(app-only TARGETS app_signed)
