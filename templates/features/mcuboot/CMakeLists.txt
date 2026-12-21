# 在 main.c 中定制启动流程，在此设置 BOOT 的分区和版本。
add_executable(fly_boot main.c)
fly_target_partition(fly_boot BOOT VERSION "1.0.0")

# 将验证 APP 签名的公钥编入 BOOT。
fly_configure_mcuboot(fly_boot
    APP_TARGET fly_app
    PUBLIC_KEY "${CMAKE_CURRENT_SOURCE_DIR}/public.pem"
)
