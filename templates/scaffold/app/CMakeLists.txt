target_sources("${FLY_PACK_TARGET}" PRIVATE
    "main.c"@APP_SOURCES@
)
target_include_directories("${FLY_PACK_TARGET}" PRIVATE "include")
