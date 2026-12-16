include_guard(GLOBAL)

# 在配置裸机 APP 时，为已创建的固件目标 target 添加 SysTick 时基源码。
# 板卡须提供正整数 FLY_BOARD_CLOCK_HZ（Hz），只向该目标传递同名编译定义。
# FreeRTOS 内核占用 SysTick，选择该调度器时拒绝装配第二个时基。
function(fly_add_board_timebase target)
    if(NOT CONFIG_PACKAGE_SCHEDULER_NONE)
        message(FATAL_ERROR "The board SysTick timebase requires the bare-metal scheduler.")
    endif()
    if(NOT FLY_BOARD_CLOCK_HZ MATCHES "^[1-9][0-9]*$")
        message(FATAL_ERROR "The board SysTick timebase requires a positive core clock frequency.")
    endif()

    target_sources(${target} PRIVATE "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/board_time.c")
    target_compile_definitions(${target} PRIVATE FLY_BOARD_CLOCK_HZ=${FLY_BOARD_CLOCK_HZ})
endfunction()
