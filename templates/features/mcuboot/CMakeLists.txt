fly_add_mcuboot_engine(fly_boot
    APP "${FLY_PACK_TARGET}"
    VERSION "${FLY_BOOT_VERSION}"
    PUBLIC_KEY "${CMAKE_CURRENT_SOURCE_DIR}/public.pem"
)
