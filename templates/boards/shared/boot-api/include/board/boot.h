/**
 * @file boot.h
 * @brief 启动状态、应用自检与试运行确认。
 *
 * 在应用上下文中与固件接收操作串行调用。无需启用接收器。
 */

#ifndef FLY_BOARD_BOOT_H
#define FLY_BOARD_BOOT_H

#include <stdbool.h>
#include <stdint.h>

#include <board/fw_types.h>

#ifdef __cplusplus
extern "C" {
#endif

/** 启动记录对应的互斥状态。 */
typedef enum {
    BOARD_BOOT_NORMAL = 0,  /**< 正常启动，无待执行的交换。 */
    BOARD_BOOT_PENDING = 3, /**< 已登记升级，等待重启安装。 */
    BOARD_BOOT_TRIAL = 4,   /**< 当前镜像正在试运行，未确认时重启将回退。 */
    BOARD_BOOT_ERROR = 5    /**< 无法识别启动记录。 */
} board_boot_state_t;

/** 当前运行镜像的启动信息。 */
typedef struct {
    board_boot_state_t state; /**< 启动记录状态。 */
    uint32_t flash_error;     /**< 最近一次启动确认的驱动错误码，每次确认开始清零。 */
    uint32_t major;           /**< 主版本号。 */
    uint32_t minor;           /**< 次版本号。 */
    uint32_t revision;        /**< 修订号。 */
    uint32_t build;           /**< 构建号。 */
} board_boot_info_t;

/** @return 从启动记录读取的状态。 */
board_boot_state_t board_boot_get_state(void);

/** @param[out] info 非空，接收当前镜像版本、启动状态和 Flash 错误码。 */
void board_boot_get_info(board_boot_info_t *info);

/**
 * @brief 自检通过后确认当前试运行镜像，使其在重启后继续使用。
 * @retval BOARD_FW_OK 确认成功。
 * @retval BOARD_FW_E_STATE 当前镜像未处于试运行状态。
 * @retval BOARD_FW_E_SELF_TEST 自检尚未通过，可稍后重试。
 * @retval BOARD_FW_E_FLASH 确认记录写入或复核失败。
 */
board_fw_result_t board_boot_confirm(void);

/**
 * @brief 裸机试运行自检未就绪时等待一次事件，返回后应重新尝试确认。
 * @pre 在中断开启的主循环中紧接 BOARD_FW_E_SELF_TEST 调用，已配置唤醒源。
 * @note 自检取样后至调用前不要另行消费唤醒事件。无关事件也可能使等待返回。
 */
void board_boot_wait_retry(void);

/**
 * @brief 由 board_boot_confirm() 同步调用的应用自检钩子。
 * @return 仅当当前版本满足确认条件时返回 true。
 * @note 默认弱实现检查向量表和镜像头。应用可定义同名函数加入业务检查。
 *       NanoSig 在试运行时定期重试，纯裸机在中断唤醒后重试。钩子须允许重复调用。
 */
bool board_boot_self_test(void);

#ifdef __cplusplus
}
#endif

#endif
