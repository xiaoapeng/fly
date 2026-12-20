/**
 * @file main.c
 * @brief 初始化板卡并在空闲时等待中断。
 */

#include <board/board.h>
#include <board/log.h>

int main(void)
{
    board_init();
    (void)board_log_write_str("boot ok\n");

    for (;;) {
        board_idle();
    }
}
