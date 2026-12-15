/* Single caller, application context. The host only supplies bytes in SRAM.
 * Pending and trial state are authoritative in the MCUboot trailers. */
#include <stdio.h>
#include <string.h>
#include "fly_update.h"
#include "layout.h"
#include "bootutil_priv.h"
#include "bootutil/bootutil_public.h"
#include "tinycrypt/sha256.h"
#include "fsl_device_registers.h"
#include "SEGGER_RTT.h"

#define LOG(line) SEGGER_RTT_WriteString(0, "[APP] " line "\n")
#define MAX_BLOCK 1024u
#define CANDIDATE (SECONDARY_BASE + SECTOR_SIZE)

struct mailbox {
    uint32_t magic, request, ack, command, offset, length, total, result;
    uint32_t state, received, major, minor, revision, build, flash_error, reserved;
    uint8_t payload[MAX_BLOCK];
};
_Static_assert(sizeof(struct mailbox) == 1088, "Mailbox ABI");
static volatile struct mailbox *const box = (void *)MAILBOX_ADDR;
static const struct image_header *const current = (const void *)PRIMARY_BASE;
static struct boot_loader_state loader;
static struct boot_sector_buffer sectors;
static const struct flash_area *secondary;
static enum fly_update_state state;
static uint32_t received, total;
static uint8_t expected[32];
extern uint32_t mcx_flash_error;

void mcx_boot_fault(void)
{
    LOG("MCUboot assertion");
    for (;;) __WFI();
}

static void report_state(void)
{
    static const char *const names[] = {"confirmed", "downloading", "ready", "pending", "trial", "error"};
    const struct image_version *v = &current->ih_ver;
    char text[96];
    snprintf(text, sizeof(text), "[APP] MCUboot version %u.%u.%u+%lu state=%s\n",
             v->iv_major, v->iv_minor, v->iv_revision, (unsigned long)v->iv_build_num, names[state]);
    SEGGER_RTT_WriteString(0, text);
}

static int fail(int result)
{
    state = FLY_ERROR;
    report_state();
    return result;
}

void fly_update_init(void)
{
    memset((void *)box, 0, sizeof(*box));
    received = total = 0;
    state = FLY_ERROR;
    if (boot_open_all_flash_areas(&loader) == 0 && boot_read_sectors(&loader, &sectors) == 0) {
        loader.secondary_offset[0] = SECTOR_SIZE;
        secondary = BOOT_IMG_AREA(&loader, BOOT_SLOT_SECONDARY);
        switch (boot_swap_type()) {
        case BOOT_SWAP_TYPE_NONE: state = FLY_IDLE; break;
        case BOOT_SWAP_TYPE_TEST:
        case BOOT_SWAP_TYPE_PERM: state = FLY_PENDING; break;
        case BOOT_SWAP_TYPE_REVERT: state = FLY_TRIAL; break;
        }
    }
    report_state();
    box->major = current->ih_ver.iv_major;
    box->minor = current->ih_ver.iv_minor;
    box->revision = current->ih_ver.iv_revision;
    box->build = current->ih_ver.iv_build_num;
    box->state = state;
    __DMB();
    box->magic = 0x31594c46u;
}

enum fly_update_state fly_update_status(void) { return state; }

int fly_update_begin(uint32_t size, const uint8_t sha256[32])
{
    if (state != FLY_IDLE || boot_swap_type() != BOOT_SWAP_TYPE_NONE) return FLY_BUSY;
    if (!sha256 || size < HEADER_SIZE + 8 + sizeof(struct image_tlv_info) ||
        size > SLOT_SIZE - SECTOR_SIZE) return FLY_ARGUMENT;
    memcpy(expected, sha256, sizeof(expected));
    total = size;
    received = mcx_flash_error = 0;
    if (flash_area_erase(secondary, 0, SECONDARY_SIZE)) return fail(FLY_FLASH);
    state = FLY_DOWNLOADING;
    return FLY_OK;
}

int fly_update_write(uint32_t offset, const void *data, uint32_t length)
{
    if (state != FLY_DOWNLOADING) return FLY_STATE;
    if (!data || !length || length > MAX_BLOCK || offset > total || length > total - offset ||
        offset % WRITE_SIZE || (length % WRITE_SIZE && offset + length != total)) return FLY_ARGUMENT;
    if (offset < received && length <= received - offset)
        return memcmp((const void *)(CANDIDATE + offset), data, length) ? FLY_CONFLICT : FLY_OK;
    if (offset != received) return FLY_CONFLICT;

    uint32_t full = length - length % WRITE_SIZE;
    if (full && flash_area_write(secondary, SECTOR_SIZE + offset, data, full)) return fail(FLY_FLASH);
    if (length != full) {
        uint8_t last[WRITE_SIZE];
        memset(last, 0xff, sizeof(last));
        memcpy(last, (const uint8_t *)data + full, length - full);
        if (flash_area_write(secondary, SECTOR_SIZE + offset + full, last, WRITE_SIZE))
            return fail(FLY_FLASH);
    }
    received += length;
    return FLY_OK;
}

int fly_update_finish(void)
{
    if (state != FLY_DOWNLOADING || received != total) return FLY_STATE;
    struct tc_sha256_state_struct hash;
    uint8_t digest[32];
    tc_sha256_init(&hash);
    tc_sha256_update(&hash, (const uint8_t *)CANDIDATE, total);
    tc_sha256_final(digest, &hash);
    if (memcmp(expected, digest, sizeof(digest))) {
        LOG("Download SHA-256 mismatch");
        return fail(FLY_INVALID);
    }
    struct image_header hdr;
    memcpy(&hdr, (const void *)CANDIDATE, sizeof(hdr));
    if (hdr.ih_magic != IMAGE_MAGIC || hdr.ih_hdr_size != HEADER_SIZE || hdr.ih_flags ||
        hdr.ih_protect_tlv_size || hdr.ih_load_addr || hdr.ih_img_size < 8 ||
        hdr.ih_img_size > total - HEADER_SIZE - sizeof(struct image_tlv_info)) {
        LOG("Incompatible MCUboot image layout");
        return fail(FLY_INCOMPATIBLE);
    }
    struct image_tlv_info info;
    memcpy(&info, (const void *)(CANDIDATE + HEADER_SIZE + hdr.ih_img_size), sizeof(info));
    if (info.it_magic != IMAGE_TLV_INFO_MAGIC || info.it_tlv_tot != total - HEADER_SIZE - hdr.ih_img_size)
        return fail(FLY_INVALID);

    uint8_t buffer[512];
    FIH_DECLARE(result, FIH_FAILURE);
    FIH_CALL(bootutil_img_validate, result, &loader, &hdr, secondary, buffer, sizeof(buffer), NULL, 0, NULL);
    if (FIH_NOT_EQ(result, FIH_SUCCESS)) {
        LOG("Image verification failed: check trusted key, signature and digest");
        return fail(FLY_INVALID);
    }
    const uint32_t *vectors = (const void *)(CANDIDATE + HEADER_SIZE);
    uint32_t sp = vectors[0], pc = vectors[1];
    if (sp <= 0x20000000 || sp > 0x20050000 || (sp & 7) || !(pc & 1) || pc < APP_BASE ||
        pc >= APP_BASE + hdr.ih_img_size) {
        LOG("Incompatible APP vectors");
        return fail(FLY_INCOMPATIBLE);
    }
    LOG("Candidate verified");
    state = FLY_READY;
    return FLY_OK;
}

int fly_update_request_test(void)
{
    if (state != FLY_READY) return FLY_STATE;
    if (boot_set_pending(0) || boot_swap_type() != BOOT_SWAP_TYPE_TEST) return fail(FLY_FLASH);
    state = FLY_PENDING;
    report_state();
    return FLY_OK;
}

__attribute__((weak)) bool fly_update_self_test(void)
{
    return SCB->VTOR == APP_BASE && current->ih_magic == IMAGE_MAGIC && current->ih_hdr_size == HEADER_SIZE;
}

int fly_update_confirm(void)
{
    if (state != FLY_TRIAL || boot_swap_type() != BOOT_SWAP_TYPE_REVERT) return FLY_STATE;
    if (!fly_update_self_test()) return FLY_SELF_TEST;
    if (boot_set_confirmed() || boot_swap_type() != BOOT_SWAP_TYPE_NONE) return fail(FLY_FLASH);
    state = FLY_IDLE;
    report_state();
    return FLY_OK;
}

void fly_update_reset(void)
{
    box->magic = 0;
    __DSB();
    NVIC_SystemReset();
}

void fly_update_poll(void)
{
    uint32_t request = box->request;
    if (!request || request == box->ack) return;
    __DMB();
    uint32_t command = box->command, length = box->length;
    int rc;
    switch (command) {
    case 1: rc = FLY_OK; break;
    case 2: rc = length == 32 ? fly_update_begin(box->total, (const uint8_t *)box->payload) : FLY_ARGUMENT; break;
    case 3: rc = fly_update_write(box->offset, (const void *)box->payload, length); break;
    case 4: rc = fly_update_finish(); break;
    case 5: rc = fly_update_request_test(); break;
    case 6: rc = fly_update_confirm(); break;
    case 7: rc = FLY_OK; break;
    default: rc = FLY_ARGUMENT; break;
    }
    box->result = rc;
    box->received = received;
    box->state = state;
    box->flash_error = mcx_flash_error;
    __DMB();
    box->ack = request;
    if (command == 7) fly_update_reset();
}
