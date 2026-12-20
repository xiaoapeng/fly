#include <stdint.h>
#include <board/bootloader.h>
#include <string.h>
#include "bootutil/bootutil.h"
#include "bootutil/bootutil_public.h"
#include "boot_log.h"
#include "profile.h"
#include <flash_map_backend/flash_map_backend.h>

extern volatile uint32_t _diag[4];
extern uint32_t _stack_top;
extern uint32_t mcx_flash_error;

/* Enforce the board contract on each image MCUboot authenticates, including
 * the secondary candidate before any exchange. Never turn failure into success. */
extern __typeof__(bootutil_img_validate) __real_bootutil_img_validate;
fih_ret __wrap_bootutil_img_validate(struct boot_loader_state *state, struct image_header *hdr,
                                    const struct flash_area *area, uint8_t *tmp, uint32_t size,
                                    uint8_t *seed, int seed_size, uint8_t *digest)
{
    FIH_DECLARE(result, FIH_FAILURE);
    FIH_CALL(__real_bootutil_img_validate, result, state, hdr, area, tmp, size, seed, seed_size, digest);
    if (FIH_NOT_EQ(result, FIH_SUCCESS)) FIH_RET(result);
    uint32_t offset = boot_get_state_secondary_offset(state, area);
    uint32_t base = flash_area_get_off(area) + offset;
    if (!profile_matches(hdr, base, SLOT_SIZE - SECTOR_SIZE)) {
        boot_log_write("[BOOT] Rejected: incompatible signed layout\n");
        FIH_RET(FIH_FAILURE);
    }
    if (!profile_vectors_valid(hdr, base)) {
        boot_log_write("[BOOT] Rejected: invalid APP vectors\n");
        FIH_RET(FIH_FAILURE);
    }
    FIH_RET(result);
}

static __attribute__((noreturn)) void halt(unsigned reason)
{
    _diag[0] = reason;
    _diag[1] = mcx_flash_error;
    boot_log_stop(reason);
    for (;;) __asm volatile("wfi");
}

void mcx_boot_fault(void) { halt(0xef); }
void __assert_func(const char *file, int line, const char *func, const char *expr)
{
    (void)file;
    (void)line;
    (void)func;
    (void)expr;
    halt(0xee);
}
void reset(void);
__attribute__((used, section(".vectors"))) const uintptr_t vectors[16] = {
    (uintptr_t)&_stack_top, (uintptr_t)reset,
    /* Keep 0x20, 0x24, 0x28 and 0x34 zero as in NXP's Core 0 startup. */
    [2 ... 7] = (uintptr_t)mcx_boot_fault,
    [11 ... 12] = (uintptr_t)mcx_boot_fault,
    [14 ... 15] = (uintptr_t)mcx_boot_fault,
};

__attribute__((target("general-regs-only"))) void reset(void)
{
    /* BOOT 不经过 SystemInit。硬浮点编译时，普通数据复制也可能使用浮点寄存器。 */
#if defined(__ARM_FP) && __ARM_FP
    volatile uint32_t *cpacr = (volatile uint32_t *)0xe000ed88;
    *cpacr |= 0xfu << 20; /* CP10、CP11 */
    __asm volatile("dsb\nisb" ::: "memory");
#endif
    extern uint32_t _idata, _data, _edata, _bss, _ebss;
    uint32_t *src = &_idata;
    for (uint32_t *p = &_data; p < &_edata;) *p++ = *src++;
    for (uint32_t *p = &_bss; p < &_ebss;) *p++ = 0;
    _diag[0] = 1;
    _diag[1] = 0;
    boot_log_start();
    extern int main(void);
    main();
    /* 入口意外返回时不允许落入跳转路径。 */
    halt(0xe4);
}

void board_boot_run(void)
{
    int swap = boot_swap_type();
    if (swap == BOOT_SWAP_TYPE_TEST) boot_log_write("[BOOT] Installing trial image\n");
    if (swap == BOOT_SWAP_TYPE_REVERT) boot_log_write("[BOOT] Restoring confirmed image\n");
    struct boot_rsp rsp = {0};
    FIH_DECLARE(result, FIH_FAILURE);
    _diag[0] = 2;
    FIH_CALL(boot_go, result, &rsp);
    if (FIH_NOT_EQ(result, FIH_SUCCESS)) halt(0xe2);
    if (rsp.br_image_off != PRIMARY_BASE ||
        !profile_matches(rsp.br_hdr, PRIMARY_BASE, SLOT_SIZE - SECTOR_SIZE)) halt(0xe1);
    if (!profile_vectors_valid(rsp.br_hdr, PRIMARY_BASE)) halt(0xe3);
    boot_log_verified(&rsp.br_hdr->ih_ver);
    const uint32_t *v = (const void *)APP_BASE;
    uint32_t sp = v[0], pc = v[1];
    boot_log_jump();
    _diag[0] = 3;
    *(volatile uint32_t *)0xe000ed08 = APP_BASE;
    __asm volatile("dsb\nisb\nmsr msp,%0\nbx %1" ::"r"(sp), "r"(pc) : "memory");
    __builtin_unreachable();
}
