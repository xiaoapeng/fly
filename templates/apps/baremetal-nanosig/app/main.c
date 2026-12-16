/**
 * @file main.c
 * @brief 启动裸机时基，在主循环中轮询 nanosig 事件。
 */

#include <board/board.h>
#include <board/log.h>
#include <board/time.h>
#include <nanosig/nanosig.h>
#include <nanosig/nanosig_module.h>
#include <nanosig_baremetal_api.h>

static _Noreturn void stop(const char *message)
{
    (void)board_log_write_str(message);
    for (;;) {
        board_idle();
    }
}

int main(void)
{
    ns_loop_t *loop = NULL;
    ns_loop_config_t config = NS_LOOP_CONFIG_DEFAULT();
    const char *error;

    board_init();
    if (!board_time_init()) {
        stop("board timebase failed\n");
    }
    ns_baremetal_set_now_us(board_time_now_us);

    if (ns_init() != NS_OK) {
        stop("nanosig init failed\n");
    }
    if (ns_loop_create(&loop, &config) != NS_OK) {
        error = "loop create failed\n";
        goto shutdown;
    }

    ns_loop_set_default(loop);
    if (ns_module_init() != NS_OK) {
        /* 框架已逆序回滚成功启动的模块。 */
        error = "nanosig application failed\n";
        goto destroy_loop;
    }

    while (ns_loop_poll(loop, 0u) == NS_OK) {
        board_idle();
    }
    error = "nanosig loop failed\n";
    ns_module_deinit();

destroy_loop:
    ns_loop_set_default(NULL);
    if (ns_loop_destroy(loop) != NS_OK) {
        /* 仍有存活的 loop 时不能关闭 nanosig。 */
        stop("loop destroy failed\n");
    }

shutdown:
    if (ns_shutdown() != NS_OK) {
        stop("nanosig shutdown failed\n");
    }
    stop(error);
}
