add_executable(fly_app)
@APP_PARTITION@
# 在这里增删参与编译的应用源码。
target_sources(fly_app PRIVATE
    "main.c"@APP_SOURCES@
)
target_include_directories(fly_app PRIVATE "include")

# 保留 fly::board。需要按需链接时，将组件集合替换为选定的组件目标。
target_link_libraries(fly_app PRIVATE fly::board fly::packages@APP_BOOT_LINK@)

fly_configure_application(fly_app)
