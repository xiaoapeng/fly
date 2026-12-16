/**
 * @file fw_types.h
 * @brief 启动确认和固件接收共用的操作结果。
 */

#ifndef FLY_BOARD_FW_TYPES_H
#define FLY_BOARD_FW_TYPES_H

#ifdef __cplusplus
extern "C" {
#endif

/** 单次操作的结果，不能按位组合。Shell 的 ERR code 使用这些数值。 */
typedef enum {
    BOARD_FW_OK = 0,               /**< 操作成功。 */
    BOARD_FW_E_ARGUMENT = 1,       /**< 参数、长度或对齐不符合要求。 */
    BOARD_FW_E_BUSY = 2,           /**< 接收器不可用，或启动状态不允许当前操作。 */
    BOARD_FW_E_FLASH = 3,          /**< Flash 操作失败或启动记录未按预期更新。 */
    BOARD_FW_E_CONFLICT = 4,       /**< 偏移、重复数据或传输会话冲突。 */
    BOARD_FW_E_INVALID_IMAGE = 5,  /**< 镜像摘要、格式或签名校验失败。 */
    BOARD_FW_E_STATE = 6,          /**< 当前状态或接收进度不允许此操作。 */
    BOARD_FW_E_SELF_TEST = 7,      /**< 应用自检尚未通过，试运行未确认。 */
    BOARD_FW_E_INCOMPATIBLE = 8    /**< 镜像与板卡布局或启动要求不匹配。 */
} board_fw_result_t;

#ifdef __cplusplus
}
#endif

#endif
