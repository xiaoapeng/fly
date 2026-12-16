/* Only the Renode test model maps this control page and candidate image. */
#include <nanosig/nanosig_module.h>
#include "fly_update.h"

enum { UPLOAD = 1, FINISH, REQUEST, CONFIRM, RESET, ABORT };
static volatile uint32_t *const control = (void *)TEST_BASE;

static void report(int result)
{
    struct fly_update_info info;
    fly_update_get_info(&info);
    control[2] = info.major;
    control[3] = info.state;
    control[4] = result;
    control[5] = fly_update_boot_status();
    control[0] = 0;
}

static int upload(uint32_t size)
{
    const uint8_t *data = (void *)(TEST_BASE + 0x1000);
    int result = fly_update_begin(size, (void *)(TEST_BASE + 0x100));
    for (uint32_t offset = 0; result == FLY_OK && offset < size; offset += 1024) {
        uint32_t length = size - offset;
        result = fly_update_write(offset, data + offset, length > 1024 ? 1024 : length);
    }
    return result;
}

static int exercise_update(void)
{
    fly_update_init();
    report(FLY_OK);
    for (;;) {
        switch (control[0]) {
        case UPLOAD: report(upload(control[1])); break;
        case FINISH: report(fly_update_finish()); break;
        case REQUEST: report(fly_update_request_test()); break;
        case CONFIRM: report(fly_update_confirm()); break;
        case RESET: fly_update_reset(); break;
        case ABORT: report(fly_update_abort()); break;
        default: __asm volatile("wfi"); break;
        }
    }
}

ns_biz_module_export(exercise_update, NULL);
