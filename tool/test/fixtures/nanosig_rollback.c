#include <stddef.h>

#include <nanosig/nanosig_loop.h>
#include <nanosig/nanosig_module.h>

#include "board.h"

static int driver_init(void)
{
    if (ns_loop_get_default() == NULL) {
        board_log("lifecycle: default loop missing during init\n");
        return NS_E_NO_LOOP;
    }
    board_log("lifecycle: driver init\n");
    return NS_OK;
}

static void driver_deinit(void)
{
    if (ns_loop_get_default() == NULL) {
        board_log("lifecycle: default loop missing during deinit\n");
    }
    board_log("lifecycle: driver deinit\n");
}

static int middle_init(void)
{
    board_log("lifecycle: middle init\n");
    return NS_OK;
}

static void middle_deinit(void)
{
    board_log("lifecycle: middle deinit\n");
}

static int rejecting_init(void)
{
    board_log("lifecycle: business init failed\n");
    return NS_E_INVAL;
}

static void rejecting_deinit(void)
{
    board_log("lifecycle: rejected business deinit\n");
}

static int later_init(void)
{
    board_log("lifecycle: later business init\n");
    return NS_OK;
}

ns_driver_module_export(driver_init, driver_deinit);
ns_mid_module_export(middle_init, middle_deinit);
ns_biz_module_level7_export(rejecting_init, rejecting_deinit);
ns_biz_module_level9_export(later_init, NULL);
