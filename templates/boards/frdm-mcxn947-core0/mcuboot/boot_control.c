#include "fly_update.h"
#include "layout.h"
#include "bootutil/bootutil_public.h"
#include "fsl_device_registers.h"

static const struct image_header *const current = (const void *)PRIMARY_BASE;
extern uint32_t mcx_flash_error;

void mcx_boot_fault(void)
{
    for (;;) __WFI();
}

enum fly_update_state fly_update_boot_status(void)
{
    switch (boot_swap_type()) {
    case BOOT_SWAP_TYPE_NONE: return FLY_IDLE;
    case BOOT_SWAP_TYPE_TEST:
    case BOOT_SWAP_TYPE_PERM: return FLY_PENDING;
    case BOOT_SWAP_TYPE_REVERT: return FLY_TRIAL;
    default: return FLY_ERROR;
    }
}

void fly_update_get_boot_info(struct fly_update_info *info)
{
    const struct image_version *v = &current->ih_ver;
    *info = (struct fly_update_info) {
        .state = fly_update_boot_status(),
        .flash_error = mcx_flash_error,
        .major = v->iv_major,
        .minor = v->iv_minor,
        .revision = v->iv_revision,
        .build = v->iv_build_num,
    };
}

__attribute__((weak)) bool fly_update_self_test(void)
{
    return SCB->VTOR == APP_BASE && current->ih_magic == IMAGE_MAGIC && current->ih_hdr_size == HEADER_SIZE;
}

int fly_update_confirm(void)
{
    if (fly_update_boot_status() != FLY_TRIAL) return FLY_STATE;
    if (!fly_update_self_test()) return FLY_SELF_TEST;
    if (boot_set_confirmed() || fly_update_boot_status() != FLY_IDLE) return FLY_FLASH;
    return FLY_OK;
}

void fly_update_reset(void)
{
    NVIC_SystemReset();
}
