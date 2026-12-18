/**
 * @file main.c
 * @brief 初始化板卡并在空闲时等待中断。
 */

#include <autoconf.h>
#include <board/board.h>
#ifdef CONFIG_BOARD_BOOT
#include <board/boot.h>
#endif
#include <board/log.h>

int main(void)
{
    board_init();
    (void)board_log_write_str("boot ok\n");

#ifdef CONFIG_BOARD_BOOT
    /* 仅在初始化结束后确认。自检尚未就绪时，等下次唤醒后重试。 */
    bool trial = board_boot_get_state() == BOARD_BOOT_TRIAL;
#endif
    for (;;) {
#ifdef CONFIG_BOARD_BOOT
        if (trial) {
            board_fw_result_t result = board_boot_confirm();
            trial = result == BOARD_FW_E_SELF_TEST;
            if (result != BOARD_FW_OK && !trial) {
                (void)board_log_write_str("boot confirmation failed\n");
            }
        }
#endif
        board_idle();
    }
}
