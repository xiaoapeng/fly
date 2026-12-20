/* Renode maps Flash as RAM. Substitute only the two K4 commands in the test
 * executables. The real port still bounds, aligns and checks every write. */
#include <string.h>
#include "fsl_k4_controller.h"
#include "layout.h"

static status_t completed(uint32_t address)
{
    /* Test-only countdown and last interrupted address, in the Renode test page. */
    volatile uint32_t *control = (void *)(TEST_BASE + 0x20);
    if (control[0] && --control[0] == 0) {
        control[1] = address;
        NVIC_SystemReset();
    }
    return kStatus_FLASH_Success;
}

status_t __wrap_FLASH_CMD_EraseSector(FMU_Type *base, uint32_t start)
{
    (void)base;
    if (!(SYSCON->CLOCK_CTRL & SYSCON_CLOCK_CTRL_FRO12MHZ_ENA_MASK)) return kStatus_Timeout;
    memset((void *)start, 0xff, SECTOR_SIZE);
    return completed(start);
}

status_t __wrap_FLASH_CMD_ProgramPhrase(FMU_Type *base, uint32_t start, uint32_t *src)
{
    (void)base;
    if (!(SYSCON->CLOCK_CTRL & SYSCON_CLOCK_CTRL_FRO12MHZ_ENA_MASK)) return kStatus_Timeout;
    memcpy((void *)start, src, WRITE_SIZE);
    return completed(start);
}
