include_guard(GLOBAL)

# FreeRTOS 独占 SysTick。裸机只在引用时间接口时链接时基及其中断处理函数。
if(NOT CONFIG_PACKAGE_SCHEDULER_NONE)
    return()
endif()
if(NOT FLY_BOARD_CLOCK_HZ MATCHES "^[1-9][0-9]*$")
    message(FATAL_ERROR "The board SysTick timebase requires a positive core clock frequency.")
endif()

add_library(board-timebase STATIC "${CMAKE_CURRENT_LIST_DIR}/time.c")
fly_apply_project_warnings(board-timebase)
target_include_directories(board-timebase PRIVATE "${CMAKE_CURRENT_LIST_DIR}/include")
target_compile_definitions(board-timebase PRIVATE FLY_BOARD_CLOCK_HZ=${FLY_BOARD_CLOCK_HZ})
target_link_libraries(fly_board INTERFACE board-timebase)
