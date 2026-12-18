/**
 * @file main.c
 * @brief 启动 FreeRTOS，在应用任务中运行 nanosig 事件循环。
 */

#include <autoconf.h>
#include <FreeRTOS.h>
#include <task.h>

#include <board/board.h>
#include <board/log.h>
#include <nanosig/nanosig.h>
#include <nanosig/nanosig_module.h>

/** 应用任务栈大小，按 StackType_t 元素计数。 */
#ifndef FLY_APP_STACK_WORDS
#ifdef CONFIG_PACKAGE_MCUBOOT_APP
/* 校验候选镜像会在当前任务栈执行签名验证。 */
#define FLY_APP_STACK_WORDS 2048u
#else
#define FLY_APP_STACK_WORDS 256u
#endif
#endif

static _Noreturn void stop(const char *message)
{
    (void)board_log_write_str(message);
    taskDISABLE_INTERRUPTS();
    for (;;) {
        board_idle();
    }
}

static void run_app(void *argument)
{
    (void)argument;
    ns_loop_t *loop = NULL;
    ns_loop_config_t config = NS_LOOP_CONFIG_DEFAULT();
    const char *error = NULL;

    config.queue_byte_capacity = NS_CAPACITY_256;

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

    if (ns_loop_run(loop) != NS_OK) {
        error = "nanosig loop failed\n";
    }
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
    if (error != NULL) {
        stop(error);
    }

    (void)board_log_write_str("nanosig stopped\n");
    vTaskDelete(NULL);
}

int main(void)
{
    board_init();

    const configSTACK_DEPTH_TYPE app_stack_words = FLY_APP_STACK_WORDS;
    if (xTaskCreate(run_app, "app", app_stack_words, NULL, tskIDLE_PRIORITY + 1u, NULL) != pdPASS) {
        stop("FreeRTOS task creation failed\n");
    }

    vTaskStartScheduler();
    stop("FreeRTOS scheduler failed to start\n");
}

/** @brief 栈溢出后停止调度，避免继续执行受损任务。 */
void vApplicationStackOverflowHook(TaskHandle_t task, char *name)
{
    (void)task;
    (void)name;
    stop("FreeRTOS task stack overflow\n");
}
