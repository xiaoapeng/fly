/**
 * @file board.c
 * @brief GD32F103RC 板级初始化与空闲等待。
 */

#include <board/board.h>

#include "gd32f10x.h"

void board_init(void)
{
    /* 厂商启动代码已在 main 之前调用 SystemInit。 */
    __enable_irq();
}

void board_idle(void)
{
    __WFI();
}
