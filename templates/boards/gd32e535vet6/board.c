/**
 * @file board.c
 * @brief GD32E535VET6 板级初始化与空闲等待。
 */

#include <board/board.h>

#include "gd32e53x_device.h"

void board_init(void)
{
    /* 板级时基依赖复位时的 8 MHz IRC8M 时钟。 */
    __enable_irq();
}

void board_idle(void)
{
    __WFI();
}
