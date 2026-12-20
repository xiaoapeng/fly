target_sources("${FLY_PACK_TARGET}" PRIVATE main.c)
if(FLY_PACK_APP_CMAKE)
    include("${FLY_WORKSPACE_DIR}/${FLY_PACK_APP_CMAKE}")
endif()
