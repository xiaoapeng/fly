/* Renode 接口测试在链接时替换 Flash 操作。 */
#include <nanosig/nanosig_module.h>
#include <flash_map_backend/flash_map_backend.h>
#include <board/boot.h>
#include <board/update.h>

static volatile uint32_t *const results = (void *)TEST_BASE;

int __wrap_flash_area_erase(const struct flash_area *area, uint32_t offset, uint32_t length)
{
    (void)area;
    (void)offset;
    (void)length;
    results[0] = board_update_get_state();
    return 0;
}

int __wrap_flash_area_write(const struct flash_area *area, uint32_t offset, const void *data, uint32_t length)
{
    (void)area;
    (void)offset;
    (void)data;
    (void)length;
    static unsigned calls;
    return ++calls == 2 ? -1 : 0;
}

static int direct_update(void)
{
    uint8_t bytes[32] = {0};
    board_update_info_t info;
    board_update_init();
    if (board_update_begin(2048, bytes) != BOARD_FW_OK) return -1;
    if (board_update_write(0, bytes, sizeof(bytes)) != BOARD_FW_OK) return -1;
    board_update_get_info(&info);
    results[1] = info.received;
    results[2] = info.total;
    if (board_update_write(sizeof(bytes), bytes, sizeof(bytes)) != BOARD_FW_E_FLASH) return -1;
    results[3] = board_update_get_state();
    if (board_update_abort() != BOARD_FW_OK) return -1;
    board_update_get_info(&info);
    results[4] = info.state;
    results[5] = info.received;
    results[6] = info.total;
    board_boot_info_t boot;
    board_boot_get_info(&boot);
    results[7] = boot.major;
    return 0;
}

ns_biz_module_export(direct_update, NULL);
