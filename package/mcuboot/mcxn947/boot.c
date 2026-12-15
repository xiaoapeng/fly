#include <stdint.h>
#include <string.h>
#include "bootutil/bootutil.h"
#include "bootutil/bootutil_public.h"
#include "boot_log.h"
#include "layout.h"
#include "SEGGER_RTT.h"

extern volatile uint32_t _diag[4];
extern uint32_t _stack_top;
extern uint32_t mcx_flash_error;

static __attribute__((noreturn)) void halt(unsigned reason)
{
    _diag[0] = reason;
    _diag[1] = mcx_flash_error;
    boot_log_stop(reason);
    for (;;) __asm volatile("wfi");
}

void mcx_boot_fault(void) { halt(0xef); }
void __assert_func(const char *file, int line, const char *func, const char *expr) { halt(0xee); }
void reset(void);
__attribute__((section(".vectors"))) const uintptr_t vectors[16] = {
    (uintptr_t)&_stack_top, (uintptr_t)reset, [2 ... 15] = (uintptr_t)mcx_boot_fault};

void reset(void)
{
    *(volatile uint32_t *)MAILBOX_ADDR = 0;
    extern uint32_t _idata, _data, _edata, _bss, _ebss;
    uint32_t *src = &_idata;
    for (uint32_t *p = &_data; p < &_edata;) *p++ = *src++;
    for (uint32_t *p = &_bss; p < &_ebss;) *p++ = 0;
    _diag[0] = 1;
    _diag[1] = 0;
    boot_log_start();
    int swap = boot_swap_type();
    if (swap == BOOT_SWAP_TYPE_TEST) SEGGER_RTT_WriteString(0, "[BOOT] Installing trial image\n");
    if (swap == BOOT_SWAP_TYPE_REVERT) SEGGER_RTT_WriteString(0, "[BOOT] Restoring confirmed image\n");
    struct boot_rsp rsp = {0};
    FIH_DECLARE(result, FIH_FAILURE);
    _diag[0] = 2;
    FIH_CALL(boot_go, result, &rsp);
    if (FIH_NOT_EQ(result, FIH_SUCCESS)) halt(0xe2);
    if (rsp.br_image_off != PRIMARY_BASE || rsp.br_hdr->ih_hdr_size != HEADER_SIZE ||
        rsp.br_hdr->ih_flags || rsp.br_hdr->ih_img_size < 8) halt(0xe1);
    boot_log_verified(&rsp.br_hdr->ih_ver);
    const uint32_t *v = (const void *)APP_BASE;
    uint32_t sp = v[0], pc = v[1];
    if (sp <= 0x20000000 || sp > 0x20050000 || (sp & 7) || !(pc & 1) || pc < APP_BASE ||
        pc >= APP_BASE + rsp.br_hdr->ih_img_size) halt(0xe3);
    boot_log_jump();
    _diag[0] = 3;
    *(volatile uint32_t *)0xe000ed08 = APP_BASE;
    __asm volatile("dsb\nisb\nmsr msp,%0\nbx %1" ::"r"(sp), "r"(pc) : "memory");
    __builtin_unreachable();
}
