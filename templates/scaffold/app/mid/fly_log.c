/**
 * @file fly_log.c
 * @brief 未启用日志后端时丢弃输出，向调用方返回 0。
 */

#include "mid/fly_log.h"

size_t fly_log_write(const void *data, size_t size)
{
    (void)data;
    (void)size;
    return 0;
}
