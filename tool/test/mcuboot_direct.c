/* Renode-only update API test. Flash operations are replaced at link time. */
#include <nanosig/nanosig_module.h>
#include <flash_map_backend/flash_map_backend.h>
#include "fly_update.h"

static volatile uint32_t *const results = (void *)TEST_BASE;

int __wrap_flash_area_erase(const struct flash_area *area, uint32_t offset, uint32_t length)
{
    (void)area;
    (void)offset;
    (void)length;
    results[0] = fly_update_status();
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
    struct fly_update_info info;
    fly_update_init();
    if (fly_update_begin(2048, bytes) != FLY_OK) return -1;
    if (fly_update_write(0, bytes, sizeof(bytes)) != FLY_OK) return -1;
    fly_update_get_info(&info);
    results[1] = info.received;
    results[2] = info.total;
    if (fly_update_write(sizeof(bytes), bytes, sizeof(bytes)) != FLY_FLASH) return -1;
    results[3] = fly_update_status();
    if (fly_update_abort() != FLY_OK) return -1;
    fly_update_get_info(&info);
    results[4] = info.state;
    results[5] = info.received;
    results[6] = info.total;
    results[7] = info.major;
    return 0;
}

ns_biz_module_export(direct_update, NULL);
