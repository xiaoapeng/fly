/**
 * @file sink.c
 * @brief 通过 SEGGER RTT 上行通道 0 输出固件日志。
 */

#include <board/log.h>

#include "SEGGER_RTT.h"

#include <limits.h>
#include <stdint.h>

size_t board_log_write(const void *data, size_t size)
{
    if (data == NULL || size == 0u) {
        return 0u;
    }
#if SIZE_MAX > UINT_MAX
    if (size > UINT_MAX) {
        size = UINT_MAX;
    }
#endif
    return SEGGER_RTT_Write(0u, data, (unsigned int)size);
}
