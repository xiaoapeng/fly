/* Renode-only transport test. No fly_update_poll(), no real Flash operations. */
#include <nanosig/nanosig_module.h>
#include <flash_map_backend/flash_map_backend.h>
#include "fly_update.h"
#include "layout.h"

static volatile const uint32_t *const mailbox = (void *)MAILBOX_ADDR;
static volatile uint32_t *const results = (void *)(MAILBOX_ADDR + 0x1000);

int __wrap_flash_area_erase(const struct flash_area *area, uint32_t offset, uint32_t length)
{
    (void)area;
    (void)offset;
    (void)length;
    results[0] = mailbox[8];
    return 0;
}

int __wrap_flash_area_write(const struct flash_area *area, uint32_t offset, const void *data, uint32_t length)
{
    (void)area;
    (void)offset;
    (void)data;
    (void)length;
    /* Fail the second block to check that direct errors also reach the monitor. */
    static unsigned calls;
    return ++calls == 2 ? -1 : 0;
}

static int direct_update(void)
{
    uint8_t bytes[32] = {0};
    fly_update_init();
    results[3] = mailbox[0];
    if (fly_update_begin(2048, bytes) != FLY_OK) return -1;
    if (fly_update_write(0, bytes, sizeof(bytes)) != FLY_OK) return -1;
    results[1] = mailbox[9];
    if (fly_update_write(sizeof(bytes), bytes, sizeof(bytes)) != FLY_FLASH) return -1;
    results[2] = mailbox[8];
    return 0;
}

ns_biz_module_export(direct_update, NULL);
