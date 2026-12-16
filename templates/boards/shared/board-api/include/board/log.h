/**
 * @file log.h
 * @brief MCU 应用的非阻塞日志输出。
 *
 * 未选用日志后端时丢弃数据并返回 0。中断和并发调用的限制由所选后端决定。
 */

#ifndef FLY_BOARD_LOG_H
#define FLY_BOARD_LOG_H

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief 向当前日志后端提交字节，不重试短写。
 *
 * @param data 调用期间保持可读的缓冲区。
 * @param size 请求写入的字节数。
 * @return 后端实际接受的字节数，可能小于 size。data 为 NULL 或 size 为 0 时返回 0。
 */
size_t board_log_write(const void *data, size_t size);

/**
 * @brief 写入以 NUL 结尾的字符串，不写入结束符，不追加换行。
 *
 * @param str 调用期间保持可读的字符串，允许传入 NULL。
 * @return 后端实际接受的字节数。传入 NULL 或空字符串时返回 0。
 * @see board_log_write()
 */
size_t board_log_write_str(const char *str);

#ifdef __cplusplus
}
#endif

#endif
