target_sources(${FLY_PACK_TARGET} PRIVATE biz/heartbeat.c mid/nanosig_log.c)
target_link_libraries(${FLY_PACK_TARGET} nanosig::modules)
fly_add_board_timebase(${FLY_PACK_TARGET})
