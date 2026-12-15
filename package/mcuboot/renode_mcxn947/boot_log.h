#pragma once
#include "bootutil/image.h"

void boot_log_read_error(void);
void boot_log_start(void);
void boot_log_verified(const struct image_version *version);
void boot_log_jump(void);
void boot_log_stop(uint32_t reason);
