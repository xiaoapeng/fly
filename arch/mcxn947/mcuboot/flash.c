/**
 * @file flash.c
 * @brief MCUboot 仅能通过此映射访问主槽和次槽，不提供 BOOT 和用户存储分区。
 */
#include <flash_map_backend/flash_map_backend.h>
#include <sysflash/sysflash.h>
#include "mcx_flash.h"
#include "layout.h"
#include "boot_log.h"

_Static_assert(WRITE_SIZE == FSL_FEATURE_FLASH_PFLASH_PHRASE_SIZE, "Flash program geometry");
_Static_assert(SECTOR_SIZE == FSL_FEATURE_FLASH_PFLASH_SECTOR_SIZE, "Flash erase geometry");

static const struct flash_area slots[] = {
    {.fa_id = FLASH_AREA_IMAGE_PRIMARY(0), .fa_off = PRIMARY_BASE, .fa_size = SLOT_SIZE},
    {.fa_id = FLASH_AREA_IMAGE_SECONDARY(0), .fa_off = SECONDARY_BASE, .fa_size = SECONDARY_SIZE},
};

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
void flash_area_close(const struct flash_area *area) { (void)area; }
uint32_t flash_area_align(const struct flash_area *area) { (void)area; return WRITE_SIZE; }
uint8_t flash_area_erased_val(const struct flash_area *area) { (void)area; return 0xff; }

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
    if (flash_area_open((uint8_t)id, &area) || *count < area->fa_size / SECTOR_SIZE) return -1;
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
    mcx_flash_read(area->fa_off + off, dest, n);
    return 0;
}

int flash_area_write(const struct flash_area *area, uint32_t off, const void *src, uint32_t n)
{
    if (!within(area, off, n) || off % WRITE_SIZE || n % WRITE_SIZE) return -1;
    return mcx_flash_write(area->fa_off + off, src, n) == n ? 0 : -1;
}

int flash_area_erase(const struct flash_area *area, uint32_t off, uint32_t n)
{
    if (!within(area, off, n) || off % SECTOR_SIZE || n % SECTOR_SIZE) return -1;
    return mcx_flash_erase(area->fa_off + off, n);
}
