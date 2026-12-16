/**
 * @file board.c
 * @brief Zolertia Firefly 板级初始化与空闲等待。
 */

#include <board/board.h>

void board_init(void)
{
    /* 启动示例沿用复位时的 16 MHz 振荡器。 */
}

void board_idle(void)
{
    __asm__ volatile ("wfi");
}
