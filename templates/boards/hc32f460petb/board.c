/**
 * @file board.c
 * @brief HC32F460PETB 板级初始化与空闲等待。
 */

#include <board/board.h>

#include "hc32f4xx.h"

void board_init(void)
{
    /* 沿用 Flash 配置选定的 16 MHz HRC 时钟。 */
}

void board_idle(void)
{
    __WFI();
}
