/**
 * @file board.c
 * @brief nRF52840 板级初始化与空闲等待。
 */

#include <board/board.h>

#include "nrf.h"

void board_init(void)
{
    /* Nordic 复位处理程序已在 main 之前调用 SystemInit。 */
    __enable_irq();
}

void board_idle(void)
{
    __WFI();
}
