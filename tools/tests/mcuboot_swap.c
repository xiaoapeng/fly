/* 控制页和候选镜像只在 Renode 测试模型中映射。 */
#include <autoconf.h>
#ifdef CONFIG_PACKAGE_SCHEDULER_FREERTOS
#include <FreeRTOS.h>
#include <task.h>
#endif
#include <nanosig/nanosig_module.h>
#include <board/board.h>
#include <board/boot.h>
#include <board/update.h>

enum { UPLOAD = 1, FINISH, REQUEST, CONFIRM, RESET, ABORT };
static volatile uint32_t *const control = (void *)TEST_BASE;

/* 模拟业务首次自检尚未就绪，重试才允许确认。V4 使用模板默认的弱实现。 */
bool board_boot_self_test(void)
{
    static unsigned attempts;
    return ++attempts > 1u;
}

static void report(board_fw_result_t result)
{
    board_boot_info_t boot;
    board_update_info_t info;
    board_boot_get_info(&boot);
    board_update_get_info(&info);
    control[2] = boot.major;
    control[3] = info.state;
    control[4] = result;
    control[5] = boot.state;
#ifdef CONFIG_PACKAGE_SCHEDULER_FREERTOS
    /* 只记录当前启动以来的低水位。复位后任务和堆都重新创建。 */
    control[6] = uxTaskGetStackHighWaterMark(NULL);
    control[7] = xPortGetMinimumEverFreeHeapSize();
#endif
    control[0] = 0;
}

static board_fw_result_t upload(uint32_t size)
{
    const uint8_t *data = (void *)(TEST_BASE + 0x1000);
    board_fw_result_t result = board_update_begin(size, (void *)(TEST_BASE + 0x100));
    for (uint32_t offset = 0; result == BOARD_FW_OK && offset < size; offset += 1024) {
        uint32_t length = size - offset;
        result = board_update_write(offset, data + offset, length > 1024 ? 1024 : length);
    }
    return result;
}

static int exercise_update(void)
{
    board_update_init();
    report(BOARD_FW_OK);
    for (;;) {
        switch (control[0]) {
        case UPLOAD: report(upload(control[1])); break;
        case FINISH: report(board_update_finish()); break;
        case REQUEST: report(board_update_request_trial()); break;
        case CONFIRM: report(board_boot_confirm()); break;
        case RESET: board_reset(); break;
        case ABORT: report(board_update_abort()); break;
        default: __asm volatile("wfi"); break;
        }
    }
}

ns_biz_module_export(exercise_update, NULL);
