/**
 * @file board_flash_test.c
 * @brief 用内存模拟芯片层，在第二个写入单元注入失败。
 */
#include <assert.h>
#include <string.h>
#include <board/flash.h>
#include "mcx_flash.h"

static uint8_t memory[24576];
static unsigned calls;

void mcx_flash_read(uint32_t base, void *dest, uint32_t size)
{
    calls++;
    memcpy(dest, memory + base, size);
}

uint32_t mcx_flash_write(uint32_t base, const void *src, uint32_t size)
{
    calls++;
    if (base == 16400) return 0;
    if (size > 16) size = 16;
    memcpy(memory + base, src, size);
    return size;
}

int mcx_flash_erase(uint32_t base, uint32_t size)
{
    calls++;
    memset(memory + base, 0xff, size);
    return 0;
}

int main(void)
{
    const board_flash_id_t params = BOARD_FLASH_PARAMS;
    board_flash_info_t info;
    board_flash_sector_t sector;
    uint8_t data[32] = {1, 2, 3};
    uint8_t readback[16];

    assert(board_flash_get_info(params, &info) == BOARD_FLASH_OK);
    assert(info.size == 8192 && info.write_size == 16 && info.erased_value == 0xff);
    assert(board_flash_get_info(params, NULL) == BOARD_FLASH_E_INVALID);
    assert(board_flash_get_sector(BOARD_FLASH_LOGS, 16383, &sector) == BOARD_FLASH_OK);
    assert(sector.offset == 8192 && sector.size == 8192);
    assert(board_flash_get_sector(params, 8192, &sector) == BOARD_FLASH_E_RANGE);
    assert(board_flash_read(BOARD_FLASH_COUNT, 0, data, 1) == BOARD_FLASH_E_INVALID);
    assert(board_flash_read(params, 0, NULL, 1) == BOARD_FLASH_E_INVALID);
    assert(board_flash_read(params, 1, data, UINT32_MAX) == BOARD_FLASH_E_RANGE);
    assert(board_flash_write(params, UINT32_MAX, data, 16) == BOARD_FLASH_E_RANGE);
    assert(board_flash_write(params, 1, data, 16) == BOARD_FLASH_E_ALIGN);
    assert(board_flash_write(params, 0, data, 15) == BOARD_FLASH_E_ALIGN);
    assert(board_flash_erase(BOARD_FLASH_LOGS, 0, 8193) == BOARD_FLASH_E_ALIGN);
    assert(board_flash_erase(BOARD_FLASH_LOGS, 1, 8192) == BOARD_FLASH_E_ALIGN);
    assert(board_flash_erase(BOARD_FLASH_LOGS, 8192, 16384) == BOARD_FLASH_E_RANGE);
    assert(board_flash_read(params, 8192, NULL, 0) == BOARD_FLASH_OK);
    assert(board_flash_write(params, 8192, NULL, 0) == 0);
    assert(board_flash_erase(params, 8192, 0) == BOARD_FLASH_OK);
    assert(calls == 0);

    assert(board_flash_erase(params, 0, info.size) == BOARD_FLASH_OK);
    assert(memory[16383] == 0 && memory[16384] == 0xff && memory[24575] == 0xff);
    assert(board_flash_write(params, 0, data, 32) == 16);
    assert(board_flash_write(params, 16, data, 16) == BOARD_FLASH_E_IO);
    assert(board_flash_read(params, 0, readback, 16) == BOARD_FLASH_OK);
    assert(memcmp(data, readback, 16) == 0);
    assert(board_flash_write(params, 8192 - 16, data, 16) == 16);
    assert(memory[24576 - 16] == 1);
    return 0;
}
