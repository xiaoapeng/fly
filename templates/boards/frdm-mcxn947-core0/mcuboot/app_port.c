/** @file app_port.c
 *  @brief MCXN947 应用侧断言处理和默认启动自检。
 */
#include <board/boot.h>
#include "layout.h"
#include "bootutil/image.h"
#include "fsl_device_registers.h"

void mcx_boot_fault(void)
{
    for (;;) __WFI();
}

__attribute__((weak)) bool board_boot_self_test(void)
{
    const struct image_header *current = (const void *)PRIMARY_BASE;
    return SCB->VTOR == APP_BASE && current->ih_magic == IMAGE_MAGIC && current->ih_hdr_size == HEADER_SIZE;
}
