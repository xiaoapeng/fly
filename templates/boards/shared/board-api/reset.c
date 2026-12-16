/**
 * @file reset.c
 * @brief 通过 Cortex-M 系统控制块请求系统复位。
 */

#include <board/board.h>
#include <stdint.h>

#define SCB_AIRCR          (*(volatile uint32_t *)UINT32_C(0xe000ed0c))
#define AIRCR_VECTKEY      (UINT32_C(0x05fa) << 16)
#define AIRCR_PRIGROUP     (UINT32_C(7) << 8)
#define AIRCR_SYSRESETREQ  (UINT32_C(1) << 2)

_Noreturn void board_reset(void)
{
    /* 并非所有板卡都引入 CMSIS。复位前完成挂起的写入，保留当前中断优先级分组。 */
    __asm__ volatile ("dsb" ::: "memory");
    SCB_AIRCR = AIRCR_VECTKEY | (SCB_AIRCR & AIRCR_PRIGROUP) | AIRCR_SYSRESETREQ;
    __asm__ volatile ("dsb" ::: "memory");
    for (;;) {
        __asm__ volatile ("nop");
    }
}
