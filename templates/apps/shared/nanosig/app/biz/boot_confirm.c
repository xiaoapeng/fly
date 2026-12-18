/**
 * @file boot_confirm.c
 * @brief 应用事件循环启动后，在试运行期间定期检查是否可以确认镜像。
 */

#include <inttypes.h>
#include <stdio.h>

#include <nanosig/nanosig_loop.h>
#include <nanosig/nanosig_module.h>
#include <nanosig/nanosig_timer.h>

#include <board/boot.h>
#include <board/log.h>

static ns_timer_t confirm_timer;
static ns_connection_t confirm_connection;
static bool waiting_for_self_test;

static void report_boot(const board_boot_info_t *info)
{
    static const char *const names[] = {
        [BOARD_BOOT_NORMAL] = "confirmed",
        [BOARD_BOOT_PENDING] = "pending",
        [BOARD_BOOT_TRIAL] = "trial",
        [BOARD_BOOT_ERROR] = "error"
    };
    char message[96];
    (void)snprintf(message, sizeof(message), "[APP] MCUboot version %" PRIu32 ".%" PRIu32 ".%" PRIu32
                   "+%" PRIu32 " state=%s\n", info->major, info->minor, info->revision, info->build,
                   names[info->state]);
    (void)board_log_write_str(message);
}

static void confirm_tick(void *context, const void *payload)
{
    (void)context;
    (void)payload;
    board_fw_result_t result = board_boot_confirm();
    if (result == BOARD_FW_E_SELF_TEST) return;

    (void)ns_timer_cancel(&confirm_timer);
    if (result == BOARD_FW_OK) {
        board_boot_info_t info;
        board_boot_get_info(&info);
        report_boot(&info);
    } else {
        (void)board_log_write_str("[APP] MCUboot confirmation failed\n");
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
    board_boot_info_t info;
    board_boot_get_info(&info);
    report_boot(&info);
    if (info.state != BOARD_BOOT_TRIAL) return NS_OK;

    ns_loop_t *loop = ns_loop_get_default();
    if (loop == NULL) return NS_E_NO_LOOP;

    /* 所有模块初始化成功后才启动事件循环，避免过早确认试运行镜像。 */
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
