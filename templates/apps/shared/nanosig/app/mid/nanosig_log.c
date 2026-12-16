/**
 * @file nanosig_log.c
 * @brief 将调度器对应的 nanosig 标准输出转交板级日志后端。
 */

#include <stddef.h>
#include <stdint.h>

#include "autoconf.h"
#include <board/log.h>

#if defined(CONFIG_PACKAGE_SCHEDULER_NONE)
void stdout_write(void *stream, const uint8_t *data, size_t size)
#else
void platform_stdout_write(void *stream, const uint8_t *data, size_t size)
#endif
{
    (void)stream;
    (void)board_log_write(data, size);
}
