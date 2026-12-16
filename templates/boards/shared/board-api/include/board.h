/**
 * @file board.h
 * @brief MCU 应用使用的板级初始化、日志和空闲等待接口。
 */

#ifndef FLY_BOARD_H
#define FLY_BOARD_H

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief 完成应用启动所需的板级初始化。
 *
 * @pre 在芯片启动代码执行后，由应用入口调用一次。
 * @post 板级时钟已就绪，可以启动裸机时基或调度器。
 */
void board_init(void);

/**
 * @brief 将一条消息交给当前固件日志后端。
 *
 * @param message 非空指针，指向以 NUL 结尾的字符串。调用期间保持可读。
 * @note 不追加换行或重试。未启用日志后端时消息会被丢弃。
 * @see fly_log_write()
 */
void board_log(const char *message);

/**
 * @brief 让当前内核等待中断，唤醒后返回调用方。
 *
 * @pre 在主循环中使用时，先配置能唤醒内核的中断源。
 * @note 每次只等待一次。唤醒返回后，主循环应重新检查待处理的事件。
 */
void board_idle(void);

#ifdef __cplusplus
}
#endif

#endif
