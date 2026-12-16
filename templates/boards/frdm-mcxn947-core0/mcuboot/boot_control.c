/**
 * @file boot_control.c
 * @brief 从 MCUboot 启动记录读取状态，确认通过应用自检的试运行镜像。
 */

#include <board/boot.h>
#include "layout.h"
#include "bootutil/bootutil_public.h"
#include "fsl_device_registers.h"

static const struct image_header *const current = (const void *)PRIMARY_BASE;
extern uint32_t mcx_flash_error;

void mcx_boot_fault(void)
{
    for (;;) __WFI();
}

board_boot_state_t board_boot_get_state(void)
{
    switch (boot_swap_type()) {
    case BOOT_SWAP_TYPE_NONE: return BOARD_BOOT_NORMAL;
    case BOOT_SWAP_TYPE_TEST:
    case BOOT_SWAP_TYPE_PERM: return BOARD_BOOT_PENDING;
    case BOOT_SWAP_TYPE_REVERT: return BOARD_BOOT_TRIAL;
    default: return BOARD_BOOT_ERROR;
    }
}

void board_boot_get_info(board_boot_info_t *info)
{
    const struct image_version *v = &current->ih_ver;
    *info = (board_boot_info_t) {
        .state = board_boot_get_state(),
        .flash_error = mcx_flash_error,
        .major = v->iv_major,
        .minor = v->iv_minor,
        .revision = v->iv_revision,
        .build = v->iv_build_num,
    };
}

__attribute__((weak)) bool board_boot_self_test(void)
{
    return SCB->VTOR == APP_BASE && current->ih_magic == IMAGE_MAGIC && current->ih_hdr_size == HEADER_SIZE;
}

board_fw_result_t board_boot_confirm(void)
{
    if (board_boot_get_state() != BOARD_BOOT_TRIAL) return BOARD_FW_E_STATE;
    if (!board_boot_self_test()) return BOARD_FW_E_SELF_TEST;
    if (boot_set_confirmed() || board_boot_get_state() != BOARD_BOOT_NORMAL) return BOARD_FW_E_FLASH;
    return BOARD_FW_OK;
}
