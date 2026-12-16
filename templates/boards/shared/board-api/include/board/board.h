/**
 * @file board.h
 * @brief MCU 应用使用的板级初始化、空闲等待与系统复位接口。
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
 * @brief 让当前内核等待中断，唤醒后返回调用方。
 *
 * @pre 在主循环中使用时，先配置能唤醒内核的中断源。
 * @note 每次只等待一次。唤醒返回后，主循环应重新检查待处理的事件。
 */
void board_idle(void);

/**
 * @brief 请求系统复位，等待复位生效，不返回调用方。
 *
 * @pre 在允许发起系统复位的特权上下文调用。
 * @warning 调用前完成必要的持久化和外设收尾。此函数不负责保存数据或刷新日志。
 */
void board_reset(void);

#ifdef __cplusplus
}
#endif

#endif
