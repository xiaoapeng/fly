#include <nanosig/nanosig_loop.h>
#include <nanosig/nanosig_module.h>
#include <nanosig/nanosig_timer.h>

#include "fly_update.h"

/* Run the example transport in application context, never in the timer ISR. */
static ns_timer_t update_timer;
static ns_connection_t update_connection;

static void update_tick(void *context, const void *payload)
{
    (void)context;
    (void)payload;
    fly_update_poll();
}

static void update_deinit(void)
{
    (void)ns_timer_cancel(&update_timer);
    (void)ns_signal_disconnect(&update_connection);
    (void)ns_timer_deinit(&update_timer);
}

static int update_init(void)
{
    ns_loop_t *loop = ns_loop_get_default();
    if (loop == NULL) {
        return NS_E_NO_LOOP;
    }
    int status = ns_timer_init(&update_timer, 5000u, NS_TIMER_ATTR_REPEAT);
    if (status != NS_OK) {
        return status;
    }
    status = ns_signal_connect(&update_timer.signal, update_tick, loop, NULL, &update_connection);
    if (status != NS_OK) {
        (void)ns_timer_deinit(&update_timer);
        return status;
    }
    status = ns_timer_start(&update_timer);
    if (status != NS_OK) {
        update_deinit();
        return status;
    }
    fly_update_init();
    return NS_OK;
}

ns_biz_module_export(update_init, update_deinit);
