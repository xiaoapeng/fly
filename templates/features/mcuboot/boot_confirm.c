#include <inttypes.h>
#include <stdio.h>

#include <nanosig/nanosig_loop.h>
#include <nanosig/nanosig_module.h>
#include <nanosig/nanosig_timer.h>

#include "board.h"
#include "fly_update.h"

static ns_timer_t confirm_timer;
static ns_connection_t confirm_connection;
static bool waiting_for_self_test;

static void report_boot(const struct fly_update_info *info)
{
    static const char *const names[] = {"confirmed", "downloading", "ready", "pending", "trial", "error"};
    char message[96];
    (void)snprintf(message, sizeof(message), "[APP] MCUboot version %" PRIu32 ".%" PRIu32 ".%" PRIu32
                   "+%" PRIu32 " state=%s\n", info->major, info->minor, info->revision, info->build,
                   names[info->state]);
    board_log(message);
}

static void confirm_tick(void *context, const void *payload)
{
    (void)context;
    (void)payload;
    int result = fly_update_confirm();
    if (result == FLY_SELF_TEST) return;

    (void)ns_timer_cancel(&confirm_timer);
    if (result == FLY_OK) {
        struct fly_update_info info;
        fly_update_get_boot_info(&info);
        report_boot(&info);
    } else {
        board_log("[APP] MCUboot confirmation failed\n");
    }
}

static void confirm_deinit(void)
{
    if (!waiting_for_self_test) return;
    (void)ns_timer_cancel(&confirm_timer);
    (void)ns_signal_disconnect(&confirm_connection);
    (void)ns_timer_deinit(&confirm_timer);
    waiting_for_self_test = false;
}

static int confirm_init(void)
{
    struct fly_update_info info;
    fly_update_get_boot_info(&info);
    report_boot(&info);
    if (info.state != FLY_TRIAL) return NS_OK;

    ns_loop_t *loop = ns_loop_get_default();
    if (loop == NULL) return NS_E_NO_LOOP;

    /* The event loop starts after all module initializers have succeeded. */
    int status = ns_timer_init(&confirm_timer, 100000u, NS_TIMER_ATTR_REPEAT);
    if (status != NS_OK) return status;
    status = ns_signal_connect(&confirm_timer.signal, confirm_tick, loop, NULL, &confirm_connection);
    if (status != NS_OK) {
        (void)ns_timer_deinit(&confirm_timer);
        return status;
    }

    waiting_for_self_test = true;
    status = ns_timer_start(&confirm_timer);
    if (status != NS_OK) confirm_deinit();
    return status;
}

ns_biz_module_export(confirm_init, confirm_deinit);
