/**
 * @file fly_log.h
 * @brief 固件日志的字节写入接口。
 */

#ifndef FLY_LOG_H
#define FLY_LOG_H

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief 非阻塞地向当前日志后端写入一段数据。
 *
 * @param data 调用方持有的缓冲区，在本次调用期间保持可读。
 * @param size 待写入的字节数。
 * @return 后端实际接受的字节数，可能小于 size。
 *         未启用日志后端、data 为 NULL 或 size 为 0 时返回 0。
 * @note 中断和并发调用的限制由所选后端决定。
 */
size_t fly_log_write(const void *data, size_t size);

#ifdef __cplusplus
}
#endif

#endif
