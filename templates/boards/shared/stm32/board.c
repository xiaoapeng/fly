/**
 * @file board.c
 * @brief STM32 板级初始化与空闲等待。
 */

#include <board/board.h>

#include FLY_STM32_DEVICE_HEADER

void board_init(void)
{
    SystemCoreClockUpdate();
}

void board_idle(void)
{
    __WFI();
}
