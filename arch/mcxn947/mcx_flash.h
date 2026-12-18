/**
 * @file mcx_flash.h
 * @brief MCXN947 内部 Flash 原语。调用方负责分区边界、对齐及串行访问。
 */
#ifndef FLY_MCX_FLASH_H
#define FLY_MCX_FLASH_H

#include <stdint.h>
#include "fsl_k4_controller.h"

#ifdef __cplusplus
extern "C" {
#endif

/** 最近一次失败的 K4 命令状态。 */
extern uint32_t mcx_flash_error;

/** 从映射的内部 Flash 物理地址 base 读取 size 字节。 */
void mcx_flash_read(uint32_t base, void *dest, uint32_t size);

/** 按完整写入单元编程并读回，返回已验证的连续字节数，遇错即停。 */
uint32_t mcx_flash_write(uint32_t base, const void *src, uint32_t size);

/** 擦除从物理地址 base 开始的完整扇区，成功返回 0，遇错停止并返回 -1。 */
int mcx_flash_erase(uint32_t base, uint32_t size);

#ifdef __cplusplus
}
#endif
#endif
