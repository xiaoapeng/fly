#include <stdbool.h>

#include <nanosig/nanosig_loop.h>
#include <nanosig/nanosig_module.h>
#include <nanosig/nanosig_timer.h>
#include <nanosig/ns_debug.h>

static const ns_time_us_t heartbeat_period_us = 1000000u;
static ns_timer_t heartbeat_timer;
static ns_connection_t heartbeat_connection;
static bool heartbeat_connected;

static void on_heartbeat(void *user_data, const void *payload)
{
    (void)user_data;
    (void)payload;
    ns_sysln("heartbeat");
}

static void heartbeat_require_cleanup(int status)
{
    if (status != NS_OK) {
        ns_errln("heartbeat cleanup failed: %d", status);
        __builtin_trap();
    }
}

static void heartbeat_deinit(void)
{
    heartbeat_require_cleanup(ns_timer_cancel(&heartbeat_timer));
    if (heartbeat_connected) {
        heartbeat_require_cleanup(ns_signal_disconnect(&heartbeat_connection));
        heartbeat_connected = false;
    }
    heartbeat_require_cleanup(ns_timer_deinit(&heartbeat_timer));
}

static int heartbeat_init(void)
{
    ns_loop_t *loop = ns_loop_get_default();
    if (loop == NULL) {
        return NS_E_NO_LOOP;
    }

    int status = ns_timer_init(&heartbeat_timer, heartbeat_period_us, NS_TIMER_ATTR_REPEAT);
    if (status != NS_OK) {
        return status;
    }

    status = ns_signal_connect(&heartbeat_timer.signal, on_heartbeat, loop, NULL, &heartbeat_connection);
    if (status == NS_OK) {
        heartbeat_connected = true;
        status = ns_timer_start(&heartbeat_timer);
        if (status == NS_OK) {
            return NS_OK;
        }
    }

    heartbeat_deinit();
    return status;
}

ns_biz_module_export(heartbeat_init, heartbeat_deinit);
