/**
 * @file log.c
 * @brief 板级字符串日志适配及无后端时的空实现。
 */

#include <board/log.h>
#include <string.h>

/* 装配脚本选中日志后端时，由该后端提供唯一的字节写入实现。 */
#ifndef BOARD_LOG_HAS_SINK
size_t board_log_write(const void *data, size_t size)
{
    (void)data;
    (void)size;
    return 0u;
}
#endif

size_t board_log_write_str(const char *str)
{
    if (str == NULL || *str == '\0') {
        return 0u;
    }
    return board_log_write(str, strlen(str));
}
