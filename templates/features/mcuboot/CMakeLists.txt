add_executable(fly_boot main.c)
fly_target_partition(fly_boot BOOT VERSION "1.0.0")

fly_configure_mcuboot(fly_boot
    APP_TARGET fly_app
    PUBLIC_KEY "${CMAKE_CURRENT_SOURCE_DIR}/public.pem"
)
