add_executable(fly_app)
@APP_PARTITION@
target_sources(fly_app PRIVATE
    "main.c"@APP_SOURCES@
)
target_include_directories(fly_app PRIVATE "include")
target_link_libraries(fly_app PRIVATE fly::board fly::packages)

fly_configure_application(fly_app)
