#include <nanosig/nanosig.h>
#include <nanosig/nanosig_module.h>
#include <nanosig_baremetal_api.h>

#include "board.h"
#include "board_time.h"
#include "mid/firmware_info.h"

static _Noreturn void stop(const char *message)
{
    board_log(message);
    for (;;) {
        board_idle();
    }
}

int main(void)
{
    board_init();
    fly_log_firmware_info();
    if (!board_time_start()) {
        stop("board timebase failed\n");
    }
    ns_baremetal_set_now_us(board_time_us);

    ns_loop_t *loop = NULL;
    int status = ns_init();
    if (status != NS_OK) {
        stop("nanosig init failed\n");
    }

    ns_loop_config_t config = NS_LOOP_CONFIG_DEFAULT();
    status = ns_loop_create(&loop, &config);
    if (status != NS_OK) {
        (void)ns_shutdown();
        stop("loop create failed\n");
    }

    ns_loop_set_default(loop);
    status = ns_module_init();
    if (status == NS_OK) {
        do {
            status = ns_loop_poll(loop, 0u);
            if (status == NS_OK) {
                board_idle();
            }
        } while (status == NS_OK);
        ns_module_deinit();
    }

    ns_loop_set_default(NULL);
    if (ns_loop_destroy(loop) != NS_OK || ns_shutdown() != NS_OK) {
        stop("nanosig cleanup failed\n");
    }
    if (status != NS_OK) {
        stop("nanosig application failed\n");
    }

    stop("nanosig stopped\n");
}
