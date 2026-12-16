/**
 * @file board.c
 * @brief MAX32652 EV Kit 板级初始化与空闲等待。
 */

#include <board/board.h>

void board_init(void)
{
    /* 启动示例保持复位时的 50 MHz 时钟。 */
}

void board_idle(void)
{
    __asm__ volatile ("wfi");
}
