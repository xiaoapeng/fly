/**
 * @file board.c
 * @brief EOS S3 板级初始化与空闲等待。
 */

#include <board/board.h>

void board_init(void)
{
    /* QORC 引导程序已将 C10 内核时钟设为 48 MHz。 */
    __asm__ volatile ("cpsie i" ::: "memory");
}

void board_idle(void)
{
    __asm__ volatile ("wfi");
}
