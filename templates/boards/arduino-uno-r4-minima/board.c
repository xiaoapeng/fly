/**
 * @file board.c
 * @brief Arduino UNO R4 Minima 板级初始化与空闲等待。
 */

#include <board/board.h>

void board_init(void)
{
    /* 沿用 Arduino 引导程序设置的时钟。 */
}

void board_idle(void)
{
    __asm__ volatile ("wfi");
}
