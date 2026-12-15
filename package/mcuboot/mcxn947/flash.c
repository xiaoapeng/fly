/* MCUboot Flash map for Core 0. No mapping for BOOT, Core 1 or user data. */
#include <string.h>
#include <flash_map_backend/flash_map_backend.h>
#include <sysflash/sysflash.h>
#include "fsl_k4_controller.h"
#include "layout.h"
#include "boot_log.h"

_Static_assert(WRITE_SIZE == FSL_FEATURE_FLASH_PFLASH_PHRASE_SIZE, "Flash program geometry");
_Static_assert(SECTOR_SIZE == FSL_FEATURE_FLASH_PFLASH_SECTOR_SIZE, "Flash erase geometry");
_Static_assert(PRIMARY_BASE >= 0x10000 && PRIMARY_BASE + SLOT_SIZE <= 0xc0000, "Core 0 layout");
_Static_assert(SECONDARY_BASE == 0x100000 && SECONDARY_SIZE == SLOT_SIZE + SECTOR_SIZE &&
               SECONDARY_BASE + SECONDARY_SIZE <= 0x132000, "Bank 1 layout");

static const struct flash_area slots[] = {
    {.fa_id = FLASH_AREA_IMAGE_PRIMARY(0), .fa_off = PRIMARY_BASE, .fa_size = SLOT_SIZE},
    {.fa_id = FLASH_AREA_IMAGE_SECONDARY(0), .fa_off = SECONDARY_BASE, .fa_size = SECONDARY_SIZE},
};
uint32_t mcx_flash_error;

int flash_area_open(uint8_t id, const struct flash_area **out)
{
    for (int i = 0; i < 2; i++) {
        if (slots[i].fa_id == id) {
            *out = &slots[i];
            return 0;
        }
    }
    return -1;
}
void flash_area_close(const struct flash_area *area) {}
uint32_t flash_area_align(const struct flash_area *area) { return WRITE_SIZE; }
uint8_t flash_area_erased_val(const struct flash_area *area) { return 0xff; }

int flash_area_id_from_multi_image_slot(int index, int slot)
{
    return index == 0 && slot >= 0 && slot < 2 ? slots[slot].fa_id : -1;
}
int flash_area_id_from_image_slot(int slot) { return flash_area_id_from_multi_image_slot(0, slot); }
int flash_area_id_to_multi_image_slot(int index, int id)
{
    if (index != 0) return -1;
    return id == slots[0].fa_id ? 0 : id == slots[1].fa_id ? 1 : -1;
}

static bool within(const struct flash_area *area, uint32_t off, uint32_t n)
{
    return (area == &slots[0] || area == &slots[1]) && off <= area->fa_size && n <= area->fa_size - off;
}

int flash_area_get_sector(const struct flash_area *area, uint32_t off, struct flash_sector *sector)
{
    if (!within(area, off, 1)) return -1;
    sector->fs_off = off - off % SECTOR_SIZE;
    sector->fs_size = SECTOR_SIZE;
    return 0;
}

int flash_area_get_sectors(int id, uint32_t *count, struct flash_sector *out)
{
    const struct flash_area *area;
    if (flash_area_open(id, &area) || *count < area->fa_size / SECTOR_SIZE) return -1;
    *count = area->fa_size / SECTOR_SIZE;
    for (uint32_t i = 0; i < *count; i++)
        flash_area_get_sector(area, i * SECTOR_SIZE, &out[i]);
    return 0;
}

int flash_area_read(const struct flash_area *area, uint32_t off, void *dest, uint32_t n)
{
    if (!within(area, off, n)) {
        boot_log_read_error();
        return -1;
    }
    memcpy(dest, (const void *)(area->fa_off + off), n);
    return 0;
}

/* NXP's K4 command sequences run from .ramfunc while the bank is busy.
 * Never reuse a phrase for a second write, even for 1->0 changes (ECC). */
static int command(uint32_t address, uint32_t *phrase)
{
    uint32_t primask = __get_PRIMASK();
    __disable_irq();
    /* The FMU command engine needs FRO_12MHz even with the CPU on the PLL.
     * Same operation as CLOCK_SetupClockCtrl(), also available before APP init. */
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
    __DSB();
    __ISB();
    __set_PRIMASK(primask);
    if (rc != kStatus_FLASH_Success) {
        mcx_flash_error = rc;
        return -1;
    }
    return 0;
}

int flash_area_write(const struct flash_area *area, uint32_t off, const void *src, uint32_t n)
{
    if (!within(area, off, n) || off % WRITE_SIZE || n % WRITE_SIZE) return -1;
    const uint32_t erased[4] = {UINT32_MAX, UINT32_MAX, UINT32_MAX, UINT32_MAX};
    for (uint32_t i = 0; i < n; i += WRITE_SIZE) {
        uint32_t address = area->fa_off + off + i;
        const void *current = (const void *)address;
        uint32_t phrase[4];
        memcpy(phrase, (const uint8_t *)src + i, sizeof(phrase));
        if (memcmp(current, phrase, sizeof(phrase)) == 0) continue;
        if (memcmp(current, erased, sizeof(erased)) != 0 || command(address, phrase) ||
            memcmp(current, phrase, sizeof(phrase)) != 0) return -1;
    }
    return 0;
}

int flash_area_erase(const struct flash_area *area, uint32_t off, uint32_t n)
{
    if (!within(area, off, n) || off % SECTOR_SIZE || n % SECTOR_SIZE) return -1;
    for (uint32_t i = 0; i < n; i += SECTOR_SIZE) {
        if (command(area->fa_off + off + i, NULL)) return -1;
    }
    return 0;
}
