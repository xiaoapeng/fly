/**
 * @file log.c
 * @brief 将板级字符串消息转交给工程选定的字节日志后端。
 */

#include <string.h>

#include "board.h"
#include "mid/fly_log.h"

void board_log(const char *message)
{
    (void)fly_log_write(message, strlen(message));
}
