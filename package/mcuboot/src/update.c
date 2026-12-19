/**
 * @file update.c
 * @brief 串行接收并验证候选镜像，将试启动请求交给 MCUboot。
 */

#include <string.h>

#include <board/boot.h>
#include <board/update.h>
#include "profile.h"
#include "flash_status.h"
#include "bootutil_priv.h"
#include "bootutil/bootutil_public.h"
#include "tinycrypt/sha256.h"
#define MAX_BLOCK 1024u
#define CANDIDATE (SECONDARY_BASE + SECTOR_SIZE)

static struct boot_loader_state loader;
static struct boot_sector_buffer sectors;
static const struct flash_area *secondary;
static board_update_state_t state = BOARD_UPDATE_ERROR;
static uint32_t received, total;
static uint32_t update_flash_error;
static uint8_t expected[32];

static board_fw_result_t fail(board_fw_result_t result)
{
    if (result == BOARD_FW_E_FLASH) update_flash_error = port_flash_error();
    state = BOARD_UPDATE_ERROR;
    return result;
}

void board_update_init(void)
{
    update_flash_error = 0;
    received = total = 0;
    secondary = NULL;
    state = BOARD_UPDATE_ERROR;
    if (boot_open_all_flash_areas(&loader) == 0 && boot_read_sectors(&loader, &sectors) == 0) {
        loader.secondary_offset[0] = SECTOR_SIZE;
        secondary = BOOT_IMG_AREA(&loader, BOOT_SLOT_SECONDARY);
        state = BOARD_UPDATE_IDLE;
    }
}

board_update_state_t board_update_get_state(void)
{
    return state;
}

void board_update_get_info(board_update_info_t *info)
{
    *info = (board_update_info_t) {
        .state = state,
        .received = received,
        .total = total,
        .flash_error = update_flash_error,
    };
}

board_fw_result_t board_update_begin(uint32_t size, const uint8_t sha256[32])
{
    board_update_state_t status = board_update_get_state();
    if (!secondary || (status != BOARD_UPDATE_IDLE && status != BOARD_UPDATE_DOWNLOADING && status != BOARD_UPDATE_READY) ||
        board_boot_get_state() != BOARD_BOOT_NORMAL) return BOARD_FW_E_BUSY;
    if (!sha256 || size < HEADER_SIZE + 8 + sizeof(struct image_tlv_info) ||
        size > SLOT_SIZE - SECTOR_SIZE) return BOARD_FW_E_ARGUMENT;
    memcpy(expected, sha256, sizeof(expected));
    total = size;
    received = 0;
    update_flash_error = 0;
    port_clear_flash_error();
    state = BOARD_UPDATE_DOWNLOADING;
    if (flash_area_erase(secondary, 0, SECONDARY_SIZE)) return fail(BOARD_FW_E_FLASH);
    return BOARD_FW_OK;
}

board_fw_result_t board_update_write(uint32_t offset, const void *data, uint32_t length)
{
    if (state != BOARD_UPDATE_DOWNLOADING) return BOARD_FW_E_STATE;
    if (!data || !length || length > MAX_BLOCK || offset > total || length > total - offset ||
        offset % WRITE_SIZE || (length % WRITE_SIZE && offset + length != total)) return BOARD_FW_E_ARGUMENT;
    /* 允许确认丢失后的完整重传，拒绝覆盖已有内容或跳过未写区间。 */
    if (offset < received && length <= received - offset)
        return memcmp((const void *)(CANDIDATE + offset), data, length) ? BOARD_FW_E_CONFLICT : BOARD_FW_OK;
    if (offset != received) return BOARD_FW_E_CONFLICT;

    /* 分块之间可以串行访问用户存储，不继承上一次硬件命令的错误。 */
    port_clear_flash_error();
    uint32_t full = length - length % WRITE_SIZE;
    if (full && flash_area_write(secondary, SECTOR_SIZE + offset, data, full)) return fail(BOARD_FW_E_FLASH);
    if (length != full) {
        uint8_t last[WRITE_SIZE];
        memset(last, 0xff, sizeof(last));
        memcpy(last, (const uint8_t *)data + full, length - full);
        if (flash_area_write(secondary, SECTOR_SIZE + offset + full, last, WRITE_SIZE))
            return fail(BOARD_FW_E_FLASH);
    }
    received += length;
    return BOARD_FW_OK;
}

board_fw_result_t board_update_finish(void)
{
    if (state != BOARD_UPDATE_DOWNLOADING || received != total) return BOARD_FW_E_STATE;
    struct tc_sha256_state_struct hash;
    uint8_t digest[32];
    tc_sha256_init(&hash);
    tc_sha256_update(&hash, (const uint8_t *)CANDIDATE, total);
    tc_sha256_final(digest, &hash);
    if (memcmp(expected, digest, sizeof(digest))) return fail(BOARD_FW_E_INVALID_IMAGE);
    struct image_header hdr;
    memcpy(&hdr, (const void *)CANDIDATE, sizeof(hdr));
    if (!profile_matches(&hdr, CANDIDATE, total - sizeof(struct image_tlv_info)))
        return fail(BOARD_FW_E_INCOMPATIBLE);
    uint32_t tlv_offset = HEADER_SIZE + hdr.ih_img_size + hdr.ih_protect_tlv_size;
    struct image_tlv_info info;
    memcpy(&info, (const void *)(CANDIDATE + tlv_offset), sizeof(info));
    if (info.it_magic != IMAGE_TLV_INFO_MAGIC || info.it_tlv_tot != total - tlv_offset)
        return fail(BOARD_FW_E_INVALID_IMAGE);

    uint8_t buffer[512];
    FIH_DECLARE(result, FIH_FAILURE);
    FIH_CALL(bootutil_img_validate, result, &loader, &hdr, secondary, buffer, sizeof(buffer), NULL, 0, NULL);
    if (FIH_NOT_EQ(result, FIH_SUCCESS)) return fail(BOARD_FW_E_INVALID_IMAGE);
    if (!profile_vectors_valid(&hdr, CANDIDATE)) return fail(BOARD_FW_E_INCOMPATIBLE);
    state = BOARD_UPDATE_READY;
    return BOARD_FW_OK;
}

board_fw_result_t board_update_request_trial(void)
{
    if (state != BOARD_UPDATE_READY) return BOARD_FW_E_STATE;
    port_clear_flash_error();
    if (boot_set_pending(0) || boot_swap_type() != BOOT_SWAP_TYPE_TEST) return fail(BOARD_FW_E_FLASH);
    /* 安装请求已写入启动记录。保留接收进度，供传输方核对最终偏移。 */
    state = BOARD_UPDATE_IDLE;
    return BOARD_FW_OK;
}

board_fw_result_t board_update_abort(void)
{
    if (!secondary || board_boot_get_state() != BOARD_BOOT_NORMAL) return BOARD_FW_E_BUSY;
    update_flash_error = 0;
    received = total = 0;
    state = BOARD_UPDATE_IDLE;
    return BOARD_FW_OK;
}
