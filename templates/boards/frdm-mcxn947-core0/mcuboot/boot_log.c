#include <stdint.h>
#include <string.h>
#include "boot_log.h"
#include "bootutil/fault_injection_hardening.h"
#include "SEGGER_RTT.h"

#if SEGGER_RTT_MODE_DEFAULT != SEGGER_RTT_MODE_NO_BLOCK_SKIP
#error "Boot logging must never wait for a reader"
#endif

#define LOG(line) ((void)SEGGER_RTT_WriteString(0, "[BOOT] " line "\n"))

static const char read_error[] = "primary slot read failed";
static const char *validation_error;

void boot_log_write(const char *message)
{
    (void)SEGGER_RTT_WriteString(0, message);
}

void boot_log_read_error(void) { validation_error = read_error; }

void boot_log_upstream_error(const char *function)
{
    if (!validation_error && strcmp(function, "boot_image_load_header") == 0)
        validation_error = "invalid image header";
}

/* v2.5.0 logs TLV entry, not comparison results. Observe the real outcome,
 * never change it. This fixed EC256 profile uses boot_fih_memequal only
 * for the image digest (not the key lookup, which uses memcmp). */
fih_ret __real_boot_fih_memequal(const void *, const void *, size_t);
fih_ret __wrap_boot_fih_memequal(const void *a, const void *b, size_t n)
{
    fih_ret result = __real_boot_fih_memequal(a, b, n);
    if (FIH_NOT_EQ(result, FIH_SUCCESS))
        validation_error = "SHA-256 digest mismatch";
    return result;
}

/* This single-slot loader makes one complete validation pass. Absence is
 * knowable only when MCUboot reaches the end of the full TLV area cleanly. */
int __real_bootutil_tlv_iter_next(struct image_tlv_iter *, uint32_t *, uint16_t *, uint16_t *);
int __wrap_bootutil_tlv_iter_next(struct image_tlv_iter *it, uint32_t *off, uint16_t *len,
                                 uint16_t *type)
{
    static bool saw_signature;
    int rc = __real_bootutil_tlv_iter_next(it, off, len, type);
    if (rc < 0) {
        /* A read failure is more specific than the iterator's generic error. */
        if (validation_error != read_error)
            validation_error = "image TLV scan failed";
    } else if (it->type == IMAGE_TLV_ANY && !it->prot && type) {
        if (rc == 0 && *type == IMAGE_TLV_ECDSA_SIG)
            saw_signature = true;
        if (rc == 1 && it->tlv_off == it->tlv_end && !saw_signature)
            validation_error = "missing ECDSA-P256 signature";
    }
    return rc;
}

int __real_bootutil_find_key(uint8_t *, uint8_t);
int __wrap_bootutil_find_key(uint8_t *hash, uint8_t length)
{
    int key = __real_bootutil_find_key(hash, length);
    validation_error = key < 0 ? "untrusted signing key" : NULL;
    return key;
}

fih_ret __real_bootutil_verify_sig(uint8_t *, uint32_t, uint8_t *, size_t, uint8_t);
fih_ret __wrap_bootutil_verify_sig(uint8_t *hash, uint32_t length, uint8_t *signature, size_t size,
                                   uint8_t key)
{
    fih_ret result = __real_bootutil_verify_sig(hash, length, signature, size, key);
    validation_error =
        FIH_NOT_EQ(result, FIH_SUCCESS) ? "ECDSA-P256 signature verification failed" : NULL;
    return result;
}

void boot_log_start(void)
{
    SEGGER_RTT_Init();
    LOG("MCUboot 2.5.0 starting");
    LOG("Checking primary slot 0x00010000");
}

static void decimal(uint32_t value)
{
    char digits[10];
    char *end = digits + sizeof(digits), *p = end;
    do {
        *--p = (char)('0' + value % 10);
        value /= 10;
    } while (value);
    SEGGER_RTT_Write(0, p, (unsigned)(end - p));
}

void boot_log_verified(const struct image_version *version)
{
    LOG("SHA-256 and ECDSA-P256 verified");
    SEGGER_RTT_WriteString(0, "[BOOT] APP version ");
    decimal(version->iv_major);
    SEGGER_RTT_WriteString(0, ".");
    decimal(version->iv_minor);
    SEGGER_RTT_WriteString(0, ".");
    decimal(version->iv_revision);
    SEGGER_RTT_WriteString(0, "+");
    decimal(version->iv_build_num);
    SEGGER_RTT_WriteString(0, "\n");
}

void boot_log_jump(void) { LOG("Jumping to APP at 0x00010400"); }

void boot_log_stop(uint32_t reason)
{
    const char *why;
    switch (reason) {
    case 0xe1:
        why = "invalid image header";
        break;
    case 0xe2:
        why = validation_error ? validation_error : "image validation failed";
        break;
    case 0xe3:
        why = "invalid APP vectors";
        break;
    case 0xee:
        why = "bootloader assertion";
        break;
    default:
        why = "bootloader exception";
        break;
    }
    SEGGER_RTT_WriteString(0, "[BOOT] Rejected: ");
    SEGGER_RTT_WriteString(0, why);
    SEGGER_RTT_WriteString(0, "\n");
    LOG("Halted");
}
