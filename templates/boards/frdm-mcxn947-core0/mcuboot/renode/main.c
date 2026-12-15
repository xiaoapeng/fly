#include <stdint.h>
#include <string.h>
#include "boot_log.h"
#include "bootutil/bootutil.h"
#include "bootutil/image.h"
#include "bootutil/sign_key.h"
#include <flash_map_backend/flash_map_backend.h>
#include <sysflash/sysflash.h>

static const uint8_t pub[] = {
#include <key.inc>
};
static const unsigned int pub_len = sizeof(pub);
const struct bootutil_key bootutil_keys[] = {{pub, &pub_len}};
const int bootutil_key_cnt = 1;
static const struct flash_area primary = {
    .fa_id = FLASH_AREA_IMAGE_PRIMARY(0), .fa_off = 0x10000, .fa_size = 0x30000};

/* Four model-only words: status, successful reads, write and erase attempts. */
extern volatile uint32_t _diag[4];
extern uint32_t _stack_top;

int flash_area_open(uint8_t id, const struct flash_area **out)
{
    if (id != primary.fa_id)
        return -1;
    *out = &primary;
    return 0;
}

void flash_area_close(const struct flash_area *a) {}
uint32_t flash_area_align(const struct flash_area *a) { return 8; }
uint8_t flash_area_erased_val(const struct flash_area *a) { return 0xff; }

int flash_area_read(const struct flash_area *a, uint32_t off, void *buf, uint32_t n)
{
    if (a != &primary || off > a->fa_size || n > a->fa_size - off) {
        boot_log_read_error();
        return -1;
    }
    _diag[1]++;
    memcpy(buf, (const void *)(a->fa_off + off), n);
    return 0;
}

int flash_area_write(const struct flash_area *a, uint32_t off, const void *buf, uint32_t n)
{
    _diag[2]++;
    return -1;
}

int flash_area_erase(const struct flash_area *a, uint32_t off, uint32_t n)
{
    _diag[3]++;
    return -1;
}

static __attribute__((noreturn)) void stop(uint32_t reason)
{
    _diag[0] = reason;
    boot_log_stop(reason);
    for (;;)
        __asm volatile("wfi");
}

void fault(void) { stop(0xef); }

void reset(void);
__attribute__((section(".vectors"))) const uintptr_t vectors[16] = {
    (uintptr_t)&_stack_top, (uintptr_t)reset, [2 ... 15] = (uintptr_t)fault};

void reset(void)
{
    extern uint32_t _idata, _data, _edata, _bss, _ebss;
    uint32_t *src = &_idata;
    for (uint32_t *p = &_data; p < &_edata;)
        *p++ = *src++;
    for (uint32_t *p = &_bss; p < &_ebss;)
        *p++ = 0;
    _diag[0] = 1;
    _diag[1] = _diag[2] = _diag[3] = 0;
    boot_log_start();

    struct boot_rsp rsp = {0};
    const struct image_header *h = (const void *)primary.fa_off;
    if (h->ih_magic != IMAGE_MAGIC || h->ih_hdr_size != 0x400 || h->ih_flags || h->ih_img_size < 8)
        stop(0xe1);

    FIH_DECLARE(result, FIH_FAILURE);
    _diag[0] = 2;
    FIH_CALL(boot_go, result, &rsp);
    if (FIH_NOT_EQ(result, FIH_SUCCESS))
        stop(0xe2);
    boot_log_verified(&rsp.br_hdr->ih_ver);

    uint32_t base = rsp.br_image_off + rsp.br_hdr->ih_hdr_size;
    if (base != 0x10400)
        stop(0xe3);
    const uint32_t *v = (const void *)base;
    uint32_t sp = v[0], pc = v[1];
    if (sp <= 0x20000000 || sp > 0x20050000 || (sp & 7) || !(pc & 1) || pc < base ||
        pc >= base + rsp.br_hdr->ih_img_size)
        stop(0xe3);

    boot_log_jump();
    _diag[0] = 3;
    /* Cold reset only: Boot enables no interrupts or timers. Change VTOR
     * and transfer control without accessing the old stack after MSR. */
    *(volatile uint32_t *)0xe000ed08 = base;
    __asm volatile("dsb\nisb\nmsr msp,%0\nbx %1" ::"r"(sp), "r"(pc) : "memory");
    __builtin_unreachable();
}

void __assert_func(const char *file, int line, const char *func, const char *expr) { stop(0xee); }
