add_subdirectory(boot)

# 签名一次，两个发布包共用同一份 APP。
fly_add_mcuboot_image(app_signed
    TARGET fly_app
    BOOT_TARGET fly_boot
)

# default 用于整机烧录，app-only 用于已有匹配 BOOT 的设备。
fly_add_firmware_image(default TARGETS fly_boot app_signed)
fly_add_firmware_image(app-only TARGETS app_signed)
