/**
 * @file nanosig_rollback.c
 * @brief 注入业务模块初始化失败，记录已初始化模块的逆序回滚。
 */

#include <stddef.h>

#include <nanosig/nanosig_loop.h>
#include <nanosig/nanosig_module.h>

#include <board/log.h>

static int driver_init(void)
{
    if (ns_loop_get_default() == NULL) {
        (void)board_log_write_str("lifecycle: default loop missing during init\n");
        return NS_E_NO_LOOP;
    }
    (void)board_log_write_str("lifecycle: driver init\n");
    return NS_OK;
}

static void driver_deinit(void)
{
    if (ns_loop_get_default() == NULL) {
        (void)board_log_write_str("lifecycle: default loop missing during deinit\n");
    }
    (void)board_log_write_str("lifecycle: driver deinit\n");
}

static int middle_init(void)
{
    (void)board_log_write_str("lifecycle: middle init\n");
    return NS_OK;
}

static void middle_deinit(void)
{
    (void)board_log_write_str("lifecycle: middle deinit\n");
}

static int rejecting_init(void)
{
    (void)board_log_write_str("lifecycle: business init failed\n");
    return NS_E_INVAL;
}

static void rejecting_deinit(void)
{
    (void)board_log_write_str("lifecycle: rejected business deinit\n");
}

static int later_init(void)
{
    (void)board_log_write_str("lifecycle: later business init\n");
    return NS_OK;
}

ns_driver_module_export(driver_init, driver_deinit);
ns_mid_module_export(middle_init, middle_deinit);
ns_biz_module_level7_export(rejecting_init, rejecting_deinit);
ns_biz_module_level9_export(later_init, NULL);
