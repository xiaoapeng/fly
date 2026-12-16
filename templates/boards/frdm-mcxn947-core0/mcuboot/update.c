/* Single caller in application context. The receiver owns the download state. */
#include <string.h>
#include "fly_update.h"
#include "profile.h"
#include "bootutil_priv.h"
#include "bootutil/bootutil_public.h"
#include "tinycrypt/sha256.h"
#define MAX_BLOCK 1024u
#define CANDIDATE (SECONDARY_BASE + SECTOR_SIZE)

static struct boot_loader_state loader;
static struct boot_sector_buffer sectors;
static const struct flash_area *secondary;
static enum fly_update_state state = FLY_ERROR;
static uint32_t received, total;
static uint8_t expected[32];
extern uint32_t mcx_flash_error;

static int fail(int result)
{
    state = FLY_ERROR;
    return result;
}

void fly_update_init(void)
{
    received = total = 0;
    secondary = NULL;
    state = FLY_ERROR;
    if (boot_open_all_flash_areas(&loader) == 0 && boot_read_sectors(&loader, &sectors) == 0) {
        loader.secondary_offset[0] = SECTOR_SIZE;
        secondary = BOOT_IMG_AREA(&loader, BOOT_SLOT_SECONDARY);
        state = fly_update_boot_status();
    }
}

enum fly_update_state fly_update_status(void)
{
    return state == FLY_TRIAL ? fly_update_boot_status() : state;
}

void fly_update_get_info(struct fly_update_info *info)
{
    fly_update_get_boot_info(info);
    if (state != FLY_TRIAL) info->state = state;
    info->received = received;
    info->total = total;
}

int fly_update_begin(uint32_t size, const uint8_t sha256[32])
{
    enum fly_update_state status = fly_update_status();
    if (!secondary || (status != FLY_IDLE && status != FLY_DOWNLOADING && status != FLY_READY) ||
        fly_update_boot_status() != FLY_IDLE) return FLY_BUSY;
    if (!sha256 || size < HEADER_SIZE + 8 + sizeof(struct image_tlv_info) ||
        size > SLOT_SIZE - SECTOR_SIZE) return FLY_ARGUMENT;
    memcpy(expected, sha256, sizeof(expected));
    total = size;
    received = mcx_flash_error = 0;
    state = FLY_DOWNLOADING;
    if (flash_area_erase(secondary, 0, SECONDARY_SIZE)) return fail(FLY_FLASH);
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
    if (memcmp(expected, digest, sizeof(digest))) return fail(FLY_INVALID);
    struct image_header hdr;
    memcpy(&hdr, (const void *)CANDIDATE, sizeof(hdr));
    if (!profile_matches(&hdr, CANDIDATE, total - sizeof(struct image_tlv_info)))
        return fail(FLY_INCOMPATIBLE);
    uint32_t tlv_offset = HEADER_SIZE + hdr.ih_img_size + hdr.ih_protect_tlv_size;
    struct image_tlv_info info;
    memcpy(&info, (const void *)(CANDIDATE + tlv_offset), sizeof(info));
    if (info.it_magic != IMAGE_TLV_INFO_MAGIC || info.it_tlv_tot != total - tlv_offset)
        return fail(FLY_INVALID);

    uint8_t buffer[512];
    FIH_DECLARE(result, FIH_FAILURE);
    FIH_CALL(bootutil_img_validate, result, &loader, &hdr, secondary, buffer, sizeof(buffer), NULL, 0, NULL);
    if (FIH_NOT_EQ(result, FIH_SUCCESS)) return fail(FLY_INVALID);
    if (!profile_vectors_valid(&hdr, CANDIDATE)) return fail(FLY_INCOMPATIBLE);
    state = FLY_READY;
    return FLY_OK;
}

int fly_update_request_test(void)
{
    if (state != FLY_READY) return FLY_STATE;
    if (boot_set_pending(0) || boot_swap_type() != BOOT_SWAP_TYPE_TEST) return fail(FLY_FLASH);
    state = FLY_PENDING;
    return FLY_OK;
}

int fly_update_abort(void)
{
    if (!secondary || fly_update_boot_status() != FLY_IDLE) return FLY_BUSY;
    received = total = 0;
    state = FLY_IDLE;
    return FLY_OK;
}
