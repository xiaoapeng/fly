/**
 * @file board.c
 * @brief FRDM-MCXN947 Core 0 板级初始化与空闲等待。
 */

#include <board/board.h>

#include "autoconf.h"
#include "clock_config.h"

#if defined(CONFIG_PACKAGE_SCHEDULER_FREERTOS)
_Static_assert(CONFIG_PACKAGE_FREERTOS_SYSTICK_CLOCK_HZ == BOARD_BOOTCLOCKPLL150M_CORE_CLOCK,
               "FreeRTOS SysTick clock must match the board core clock");
#endif

void board_init(void)
{
    BOARD_InitBootClocks();
}

void board_idle(void)
{
    __WFI();
}
