/**
 * @file board.c
 * @brief EFR32MG26 板级初始化与空闲等待。
 */

#include <board/board.h>
#include "em_device.h"

void board_init(void)
{
    SystemCoreClockUpdate();
}

void board_idle(void)
{
    __WFI();
}
