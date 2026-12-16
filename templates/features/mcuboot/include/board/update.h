/**
 * @file update.h
 * @brief MCUboot 候选镜像接收与试启动申请。
 *
 * 启用 CONFIG_PACKAGE_MCUBOOT_UPDATE 后，在应用上下文串行调用。
 * 擦写和校验同步完成，调用返回后可复用输入缓冲区。不得在中断中调用。
 */

#ifndef FLY_BOARD_UPDATE_H
#define FLY_BOARD_UPDATE_H

#include "autoconf.h"

#if defined(CONFIG_PACKAGE_MCUBOOT_UPDATE)

#include <stdint.h>

#include <board/fw_types.h>

#ifdef __cplusplus
extern "C" {
#endif

/** 接收器的互斥状态。待重启或试运行请查询 board_boot_get_state()。 */
typedef enum {
    BOARD_UPDATE_IDLE = 0,        /**< 没有正在接收或等待提交的镜像。 */
    BOARD_UPDATE_DOWNLOADING = 1, /**< 正在擦除或接收候选镜像。 */
    BOARD_UPDATE_READY = 2,       /**< 镜像已经校验，可申请试启动。 */
    BOARD_UPDATE_ERROR = 5        /**< 初始化、Flash 操作或镜像校验失败。 */
} board_update_state_t;

/** 本次接收的进度与错误信息。当前运行镜像的版本见 board_boot_info_t。 */
typedef struct {
    board_update_state_t state; /**< 接收状态。 */
    uint32_t received;          /**< 已连续写入的字节数，也是下一块的起始偏移。 */
    uint32_t total;             /**< 已声明的镜像总字节数。 */
    uint32_t flash_error;       /**< 板级 Flash 驱动记录的错误码，0 表示无错误。 */
} board_update_info_t;

/**
 * @brief 在首次接收前打开 Flash 分区并清零进度，重复调用会丢失当前进度。
 * @post 失败时 board_update_get_state() 返回 BOARD_UPDATE_ERROR。
 */
void board_update_init(void);

/** @return 接收器的当前状态。 */
board_update_state_t board_update_get_state(void);

/** @param[out] info 非空，接收当前进度、接收状态和 Flash 错误码。 */
void board_update_get_info(board_update_info_t *info);

/**
 * @brief 在正常启动状态下开始接收，擦除整个备用槽并重置进度。
 * @pre 已调用 board_update_init()，接收器处于空闲、下载中或就绪状态。
 * @param total 完整签名镜像的字节数，不得超过槽容量减去保留尾区。
 * @param sha256 非空，指向完整镜像的 32 字节 SHA-256 摘要。
 * @return 成功返回 BOARD_FW_OK，失败返回参数、忙或 Flash 错误。
 */
board_fw_result_t board_update_begin(uint32_t total, const uint8_t sha256[32]);

/**
 * @brief 顺序写入候选镜像。完整重传已写入的相同数据不推进进度。
 * @param offset 相对镜像起点的字节偏移，须按 Flash 写入粒度对齐。
 * @param data 非空，指向本块数据。
 * @param length 本块长度为 1 至 1024 字节，仅最后一块可不按写入粒度对齐。
 * @return 成功返回 BOARD_FW_OK，失败返回状态、参数、冲突或 Flash 错误。
 */
board_fw_result_t board_update_write(uint32_t offset, const void *data, uint32_t length);

/**
 * @brief 接收完成后校验摘要、布局、签名和启动向量。
 * @return 成功进入就绪状态并返回 BOARD_FW_OK，失败返回状态、镜像或兼容性错误。
 */
board_fw_result_t board_update_finish(void);

/**
 * @brief 将已校验的镜像登记为下次重启试用，调用方负责重启。
 * @return 成功返回 BOARD_FW_OK，接收器回到空闲，启动状态变为 BOARD_BOOT_PENDING。
 *         失败返回状态或 Flash 错误。
 */
board_fw_result_t board_update_request_trial(void);

/**
 * @brief 在正常启动状态下放弃接收，清空进度，保留已写入的 Flash 数据。
 * @return 成功返回 BOARD_FW_OK，接收器不可用、待安装或试运行时返回 BOARD_FW_E_BUSY。
 */
board_fw_result_t board_update_abort(void);

#ifdef __cplusplus
}
#endif

#endif
#endif
