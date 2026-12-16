/**
 * @file board.c
 * @brief NPCX9M6FB EVB 板级初始化与空闲等待。
 */

#include <board/board.h>

#include <stdint.h>

static void configure_core_clock(void)
{
    enum {
        HFCG_CONTROL = 0,
        HFCG_M_LOW = 2,
        HFCG_M_HIGH = 4,
        HFCG_N = 6,
        HFCG_PRESCALER = 8,
        HFCG_LOAD = 1u << 0,
        HFCG_CHANGING = 1u << 7,
        HFCG_CORE_DIVIDE_BY_SIX = 5u << 4,
    };
    volatile uint8_t *const hfcg = (volatile uint8_t *)UINT32_C(0x400B5000);

    /* 将 90 MHz 的 OFMCLK 六分频，得到板级时基所需的 15 MHz 内核时钟。 */
    hfcg[HFCG_PRESCALER] = (hfcg[HFCG_PRESCALER] & 0x0Fu) | HFCG_CORE_DIVIDE_BY_SIX;
    if (hfcg[HFCG_M_LOW] != 0xBAu || hfcg[HFCG_M_HIGH] != 0x0Au || hfcg[HFCG_N] != 0x82u) {
        hfcg[HFCG_M_LOW] = 0xBAu;
        hfcg[HFCG_M_HIGH] = 0x0Au;
        hfcg[HFCG_N] = 0x82u;
        hfcg[HFCG_CONTROL] |= HFCG_LOAD;
        while ((hfcg[HFCG_CONTROL] & HFCG_CHANGING) != 0u) {
        }
    }
}

void board_init(void)
{
    configure_core_clock();
    __asm__ volatile ("cpsie i" ::: "memory");
}

void board_idle(void)
{
    __asm__ volatile ("wfi");
}
