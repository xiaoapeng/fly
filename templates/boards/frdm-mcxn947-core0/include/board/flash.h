/**
 * @file flash.h
 * @brief 访问应用 partitions.json 中声明的 storage 分区。
 *
 * 板级初始化后从应用上下文同步调用，与其他 Flash 操作（含固件升级）串行使用。
 * 偏移均从分区起点计算，长度均为字节。零长度读写和擦除不操作硬件，
 * 允许偏移等于分区容量。仅零长度读写允许传入空指针。
 */
#ifndef FLY_BOARD_FLASH_H
#define FLY_BOARD_FLASH_H

#if defined(CONFIG_BOARD_FLASH)
#include <stdint.h>
#include <board/flash_ids.h>

#ifdef __cplusplus
extern "C" {
#endif

/** 分区操作结果。 */
typedef enum {
    BOARD_FLASH_OK = 0,         /**< 操作成功。 */
    BOARD_FLASH_E_INVALID = -1, /**< 分区标识无效或缺少缓冲区。 */
    BOARD_FLASH_E_RANGE = -2,   /**< 请求超出分区。 */
    BOARD_FLASH_E_ALIGN = -3,   /**< 起点或终点未按操作粒度对齐。 */
    BOARD_FLASH_E_IO = -4       /**< 擦写失败或需要先擦除。 */
} board_flash_result_t;

/** 分区属性。 */
typedef struct {
    uint32_t size;        /**< 分区容量，单位字节。 */
    uint32_t write_size;  /**< 最小写入粒度，单位字节。 */
    uint8_t erased_value; /**< 擦除后的字节值。 */
} board_flash_info_t;

/** 指定位置所属的完整擦除扇区。 */
typedef struct {
    uint32_t offset; /**< 扇区起点相对于分区的偏移，单位字节。 */
    uint32_t size;   /**< 扇区大小，单位字节。 */
} board_flash_sector_t;

/** 查询分区属性，成功时填充 info 并返回 BOARD_FLASH_OK。 */
board_flash_result_t board_flash_get_info(board_flash_id_t id, board_flash_info_t *info);

/** 查询包含 offset 的扇区，成功时填充 sector 并返回 BOARD_FLASH_OK。 */
board_flash_result_t board_flash_get_sector(board_flash_id_t id, uint32_t offset, board_flash_sector_t *sector);

/** 读取 size 字节到 data，全部读出返回 BOARD_FLASH_OK。 */
board_flash_result_t board_flash_read(board_flash_id_t id, uint32_t offset, void *data, uint32_t size);

/**
 * @brief 按 write_size 对齐写入，调用方须先擦除目标区，函数不会自动擦除。
 * @return 已读回验证的连续字节数，可能短写。非空请求首个单元即失败时返回负错误码。
 */
int32_t board_flash_write(board_flash_id_t id, uint32_t offset, const void *data, uint32_t size);

/**
 * @brief 擦除指定范围的完整扇区。边界检查失败时不执行任何擦除，不自动扩大范围。
 * @return 全部擦除成功返回 BOARD_FLASH_OK，硬件出错即停止，此前扇区可能已擦除。
 */
board_flash_result_t board_flash_erase(board_flash_id_t id, uint32_t offset, uint32_t size);

#ifdef __cplusplus
}
#endif
#endif
#endif
