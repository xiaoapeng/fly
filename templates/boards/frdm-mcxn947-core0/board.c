/**
 * @file board.c
 * @brief FRDM-MCXN947 Core 0 板级初始化与空闲等待。
 */

#include <board/board.h>

#include "autoconf.h"
#include "clock_config.h"

#ifdef CONFIG_BOARD_BOOT
#include <board/boot.h>
#endif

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

#ifdef CONFIG_BOARD_BOOT
void board_boot_wait_retry(void)
{
    /* Armv8-M 异常返回会置位事件寄存器。只执行一次 WFE，保留自检后已完成的中断。 */
    __WFE();
}
#endif
