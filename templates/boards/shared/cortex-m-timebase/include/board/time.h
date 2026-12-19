/**
 * @file time.h
 * @brief Cortex-M 裸机单调时钟。
 *
 * 时基独占 SysTick 及其中断。FreeRTOS 工程由内核管理 SysTick。
 */

#ifndef FLY_BOARD_TIME_H
#define FLY_BOARD_TIME_H

#include "autoconf.h"

#if defined(CONFIG_PACKAGE_SCHEDULER_NONE)

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief 配置 SysTick 并将计时起点重置为零。
 *
 * @pre 在 board_init() 之后、使用时钟之前由裸机入口调用。
 * @retval true 时基已启动，每毫秒触发一次中断。
 * @retval false 内核时钟无法产生所需的重载值，保留原配置。
 * @warning 重复启动会清零计数。依赖单调时间的模块运行期间应保持时基连续。
 */
bool board_time_init(void);

/**
 * @brief 读取自上次启动时基以来的单调时间。
 *
 * @pre board_time_init() 已成功。从主循环读取，不能在可抢占 SysTick 的中断里读取。
 * @return 累计时间，单位为微秒，分辨率为 1 ms。
 * @note 32 位内核更新 64 位计数时可能分两次写入，读取时屏蔽中断无法保护被抢占的写入。
 *       计数依赖 SysTick 中断。长时间屏蔽中断可能漏计经过的时间。
 */
uint64_t board_time_now_us(void);

#ifdef __cplusplus
}
#endif

#endif /* CONFIG_PACKAGE_SCHEDULER_NONE */

#endif /* FLY_BOARD_TIME_H */
