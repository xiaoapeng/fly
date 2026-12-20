/* Renode 接口测试在链接时替换 Flash 操作。 */
#include <nanosig/nanosig_module.h>
#include <flash_map_backend/flash_map_backend.h>
#include <string.h>
#include <board/flash.h>
#include "bootutil_priv.h"
#include "fsl_k4_controller.h"
#include "layout.h"
#include <board/boot.h>
#include <board/update.h>

static volatile uint32_t *const results = (void *)TEST_BASE;

static bool fail_confirm;

status_t __wrap_FLASH_CMD_EraseSector(FMU_Type *base, uint32_t start)
{
    (void)base;
    if (start >= SECONDARY_BASE + SECONDARY_SIZE) return 42;
    results[0] = board_update_get_state();
    memset((void *)start, 0xff, SECTOR_SIZE);
    return kStatus_FLASH_Success;
}

status_t __wrap_FLASH_CMD_ProgramPhrase(FMU_Type *base, uint32_t start, uint32_t *src)
{
    (void)base;
    if (start == SECONDARY_BASE + SECTOR_SIZE + 32) return 23;
    if (fail_confirm) return 31;
    memcpy((void *)start, src, WRITE_SIZE);
    return kStatus_FLASH_Success;
}

static int check_errors(unsigned index)
{
    board_boot_info_t boot;
    board_update_info_t info;
    if (board_flash_erase(BOARD_FLASH_PARAMS, 0, SECTOR_SIZE) != BOARD_FLASH_E_IO) return -1;
    board_update_get_info(&info);
    board_boot_get_info(&boot);
    results[index] = info.flash_error;
    results[index + 1] = boot.flash_error;
    return 0;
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
    if (check_errors(8)) return -1;
    if (board_update_abort() != BOARD_FW_OK) return -1;
    board_update_get_info(&info);
    results[4] = info.state;
    results[5] = info.received;
    results[6] = info.total;
    board_boot_info_t boot;
    board_boot_get_info(&boot);
    /* 构造真实的试运行记录，确认写入失败后插入存储错误，再重试确认。 */
    const struct flash_area *primary;
    if (flash_area_open(FLASH_AREA_IMAGE_PRIMARY(0), &primary) ||
        boot_write_magic(primary) || boot_write_copy_done(primary)) return -1;
    fail_confirm = true;
    if (board_boot_confirm() != BOARD_FW_E_FLASH || check_errors(10)) return -1;
    fail_confirm = false;
    if (board_boot_confirm() != BOARD_FW_OK || check_errors(12)) return -1;
    results[14] = board_boot_get_state();
    results[7] = boot.major;
    return 0;
}

ns_biz_module_export(direct_update, NULL);
