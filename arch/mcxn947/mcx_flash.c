/**
 * @file mcx_flash.c
 * @brief 存储分区和 MCUboot 共用的 MCXN947 K4 擦写实现。
 */
#include <string.h>
#include "mcx_flash.h"

_Static_assert(FSL_FEATURE_FLASH_PFLASH_PHRASE_SIZE == 16, "K4 phrase size");

uint32_t mcx_flash_error;

/* Flash 忙时由 .ramfunc 中的 K4 函数执行命令，完成后恢复缓存和中断状态。 */
static int command(uint32_t address, uint32_t *phrase)
{
    uint32_t primask = __get_PRIMASK();
    __disable_irq();
    /* 即使 CPU 在 PLL 上运行，FMU 也需要 12 MHz FRO。 */
    SYSCON->CLOCK_CTRL |= SYSCON_CLOCK_CTRL_FRO12MHZ_ENA_MASK;
    __DSB();
    uint32_t nvm = SYSCON->NVM_CTRL;
    SYSCON->NVM_CTRL = nvm | SYSCON_NVM_CTRL_DIS_FLASH_CACHE_MASK;
    __DSB();
    __ISB();
    status_t rc = phrase ? FLASH_CMD_ProgramPhrase(FMU0, address, phrase)
                         : FLASH_CMD_EraseSector(FMU0, address);
    SYSCON->NVM_CTRL |= SYSCON_NVM_CTRL_CLR_FLASH_CACHE_MASK;
    __DSB();
    SYSCON->NVM_CTRL = nvm;
    /* 擦写前读过的行仍可能留在 LPCAC，回读校验前也要清除这一级缓存。 */
    uint32_t lpcac = SYSCON->LPCAC_CTRL;
    SYSCON->LPCAC_CTRL = lpcac | SYSCON_LPCAC_CTRL_CLR_LPCAC_MASK;
    __DSB();
    SYSCON->LPCAC_CTRL = lpcac;
    __DSB();
    __ISB();
    __set_PRIMASK(primask);
    if (rc != kStatus_FLASH_Success) {
        mcx_flash_error = rc;
        return -1;
    }
    return 0;
}

void mcx_flash_read(uint32_t base, void *dest, uint32_t size)
{
    memcpy(dest, (const void *)base, size);
}

uint32_t mcx_flash_write(uint32_t base, const void *src, uint32_t n)
{
    /* ECC 不允许重复编程同一单元，即使只将 1 改为 0。 */
    const uint32_t erased[4] = {UINT32_MAX, UINT32_MAX, UINT32_MAX, UINT32_MAX};
    for (uint32_t i = 0; i < n; i += FSL_FEATURE_FLASH_PFLASH_PHRASE_SIZE) {
        uint32_t address = base + i;
        const void *current = (const void *)address;
        uint32_t phrase[4];
        memcpy(phrase, (const uint8_t *)src + i, sizeof(phrase));
        if (memcmp(current, phrase, sizeof(phrase)) == 0) continue;
        if (memcmp(current, erased, sizeof(erased)) != 0 || command(address, phrase) ||
            memcmp(current, phrase, sizeof(phrase)) != 0) return i;
    }
    return n;
}

int mcx_flash_erase(uint32_t base, uint32_t n)
{
    for (uint32_t i = 0; i < n; i += FSL_FEATURE_FLASH_PFLASH_SECTOR_SIZE) {
        if (command(base + i, NULL)) return -1;
    }
    return 0;
}
