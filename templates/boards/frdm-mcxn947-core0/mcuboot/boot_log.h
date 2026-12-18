#pragma once
#include "bootutil/image.h"

#ifdef FLY_BOOT_SILENT
#define boot_log_write(message) ((void)0)
#define boot_log_read_error() ((void)0)
#define boot_log_start() ((void)0)
#define boot_log_verified(version) ((void)0)
#define boot_log_jump() ((void)0)
#define boot_log_stop(reason) ((void)0)
#else
void boot_log_write(const char *message);
void boot_log_read_error(void);
void boot_log_start(void);
void boot_log_verified(const struct image_version *version);
void boot_log_jump(void);
void boot_log_stop(uint32_t reason);
#endif
