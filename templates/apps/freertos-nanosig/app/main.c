#include <FreeRTOS.h>
#include <task.h>

#include <nanosig/nanosig.h>
#include <nanosig/nanosig_module.h>

#include "board.h"

#ifndef FLY_APP_STACK_WORDS
#define FLY_APP_STACK_WORDS 256u
#endif

static _Noreturn void stop(const char *message)
{
    board_log(message);
    taskDISABLE_INTERRUPTS();
    for (;;) {
        board_idle();
    }
}

static void run_app(void *argument)
{
    (void)argument;
    ns_loop_t *loop = NULL;
    int status = ns_init();
    if (status != NS_OK) {
        stop("nanosig init failed\n");
    }

    ns_loop_config_t config = NS_LOOP_CONFIG_DEFAULT();
    config.queue_byte_capacity = NS_CAPACITY_256;
    status = ns_loop_create(&loop, &config);
    if (status != NS_OK) {
        (void)ns_shutdown();
        stop("loop create failed\n");
    }

    ns_loop_set_default(loop);
    status = ns_module_init();
    if (status == NS_OK) {
        status = ns_loop_run(loop);
        ns_module_deinit();
    }

    ns_loop_set_default(NULL);
    if (ns_loop_destroy(loop) != NS_OK || ns_shutdown() != NS_OK) {
        stop("nanosig cleanup failed\n");
    }
    if (status != NS_OK) {
        stop("nanosig application failed\n");
    }

    board_log("nanosig stopped\n");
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

void vApplicationStackOverflowHook(TaskHandle_t task, char *name)
{
    (void)task;
    (void)name;
    stop("FreeRTOS task stack overflow\n");
}
