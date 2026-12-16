/**
 * @file board.c
 * @brief Renesas EK-RA2E1 板级初始化与空闲等待。
 */

#include <board/board.h>

void board_init(void)
{
    /* 沿用复位时钟，由 8 MHz MOCO 经 16 分频得到。 */
}

void board_idle(void)
{
    __asm__ volatile ("wfi");
}
