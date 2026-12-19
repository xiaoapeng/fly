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
    if (board_boot_get_state() == BOARD_BOOT_TRIAL) {
        board_fw_result_t result;
        while ((result = board_boot_confirm()) == BOARD_FW_E_SELF_TEST) {
            board_boot_wait_retry();
        }
        if (result != BOARD_FW_OK) {
            (void)board_log_write_str("boot confirmation failed\n");
        }
    }
#endif
    for (;;) {
        board_idle();
    }
}
