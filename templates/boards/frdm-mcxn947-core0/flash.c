/**
 * @file flash.c
 * @brief MCXN947 应用存储分区访问，表中只包含 storage 项。
 */
#include <board/flash.h>
#include "mcx_flash.h"

static const struct {
    uint32_t address;
    uint32_t size;
} partitions[] = BOARD_FLASH_PARTITIONS;

_Static_assert(sizeof(partitions) / sizeof(partitions[0]) == BOARD_FLASH_COUNT, "storage partition count");

static board_flash_result_t check_range(board_flash_id_t id, uint32_t offset, uint32_t size)
{
    if ((unsigned)id >= BOARD_FLASH_COUNT) return BOARD_FLASH_E_INVALID;
    uint32_t capacity = partitions[id].size;
    /* 先检查起点再相减，避免 offset + size 溢出绕过边界检查。 */
    if (offset > capacity || size > capacity - offset) return BOARD_FLASH_E_RANGE;
    return BOARD_FLASH_OK;
}

board_flash_result_t board_flash_get_info(board_flash_id_t id, board_flash_info_t *info)
{
    if ((unsigned)id >= BOARD_FLASH_COUNT || !info) return BOARD_FLASH_E_INVALID;
    info->size = partitions[id].size;
    info->write_size = FSL_FEATURE_FLASH_PFLASH_PHRASE_SIZE;
    info->erased_value = 0xff;
    return BOARD_FLASH_OK;
}

board_flash_result_t board_flash_get_sector(board_flash_id_t id, uint32_t offset, board_flash_sector_t *sector)
{
    if (!sector) return BOARD_FLASH_E_INVALID;
    board_flash_result_t result = check_range(id, offset, 1);
    if (result != BOARD_FLASH_OK) return result;
    /* MCXN947 两个 Bank 的擦除粒度相同，分区起点已对齐。 */
    sector->size = FSL_FEATURE_FLASH_PFLASH_SECTOR_SIZE;
    sector->offset = offset - offset % sector->size;
    return BOARD_FLASH_OK;
}

board_flash_result_t board_flash_read(board_flash_id_t id, uint32_t offset, void *data, uint32_t size)
{
    board_flash_result_t result = check_range(id, offset, size);
    if (result != BOARD_FLASH_OK || !size) return result;
    if (!data) return BOARD_FLASH_E_INVALID;
    mcx_flash_read(partitions[id].address + offset, data, size);
    return BOARD_FLASH_OK;
}

int32_t board_flash_write(board_flash_id_t id, uint32_t offset, const void *data, uint32_t size)
{
    board_flash_result_t result = check_range(id, offset, size);
    if (result != BOARD_FLASH_OK || !size) return result;
    if (!data) return BOARD_FLASH_E_INVALID;
    if (offset % FSL_FEATURE_FLASH_PFLASH_PHRASE_SIZE || size % FSL_FEATURE_FLASH_PFLASH_PHRASE_SIZE)
        return BOARD_FLASH_E_ALIGN;
    uint32_t written = mcx_flash_write(partitions[id].address + offset, data, size);
    return written ? (int32_t)written : BOARD_FLASH_E_IO;
}

board_flash_result_t board_flash_erase(board_flash_id_t id, uint32_t offset, uint32_t size)
{
    board_flash_result_t result = check_range(id, offset, size);
    if (result != BOARD_FLASH_OK || !size) return result;
    if (offset % FSL_FEATURE_FLASH_PFLASH_SECTOR_SIZE || size % FSL_FEATURE_FLASH_PFLASH_SECTOR_SIZE)
        return BOARD_FLASH_E_ALIGN;
    return mcx_flash_erase(partitions[id].address + offset, size) ? BOARD_FLASH_E_IO : BOARD_FLASH_OK;
}
