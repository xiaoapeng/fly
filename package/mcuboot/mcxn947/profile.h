#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include "bootutil/image.h"
#include "layout.h"

/* One vendor TLV in the authenticated area. The image is always linked for
 * the primary slot, including when inspected in slot 1 before an offset swap. */
#define LAYOUT_ID "fly:frdm-mcxn947-core0:offset-v1"
struct profile_tlv {
    struct image_tlv_info info;
    struct image_tlv tlv;
    uint8_t value[sizeof(LAYOUT_ID) - 1];
} __attribute__((packed));

static inline bool profile_matches(const struct image_header *hdr, uint32_t base, uint32_t limit)
{
    if (hdr->ih_magic != IMAGE_MAGIC || hdr->ih_hdr_size != HEADER_SIZE ||
        hdr->ih_flags || hdr->ih_load_addr || hdr->ih_protect_tlv_size != sizeof(struct profile_tlv) ||
        hdr->ih_img_size < 8 || limit < HEADER_SIZE + sizeof(struct profile_tlv) ||
        hdr->ih_img_size > limit - HEADER_SIZE - sizeof(struct profile_tlv)) return false;

    const struct profile_tlv *profile = (const void *)(base + HEADER_SIZE + hdr->ih_img_size);
    return profile->info.it_magic == IMAGE_TLV_PROT_INFO_MAGIC &&
           profile->info.it_tlv_tot == sizeof(*profile) && profile->tlv.it_type == 0xa0 &&
           profile->tlv.it_len == sizeof(profile->value) &&
           memcmp(profile->value, LAYOUT_ID, sizeof(profile->value)) == 0;
}

static inline bool profile_vectors_valid(const struct image_header *hdr, uint32_t base)
{
    const uint32_t *vectors = (const void *)(base + HEADER_SIZE);
    uint32_t sp = vectors[0], pc = vectors[1];
    return sp > 0x20000000 && sp <= 0x20050000 && !(sp & 7) && (pc & 1) &&
           pc >= APP_BASE && pc < APP_BASE + hdr->ih_img_size;
}
