#pragma once
#include <stdint.h>
#include <stdbool.h>

enum fly_update_state { FLY_IDLE, FLY_DOWNLOADING, FLY_READY, FLY_PENDING, FLY_TRIAL, FLY_ERROR };
enum fly_update_result {
    FLY_OK, FLY_ARGUMENT, FLY_BUSY, FLY_FLASH, FLY_CONFLICT, FLY_INVALID,
    FLY_STATE, FLY_SELF_TEST, FLY_INCOMPATIBLE
};

struct fly_update_info {
    enum fly_update_state state;
    uint32_t received, total, flash_error;
    uint32_t major, minor, revision, build;
};

/* The boot state and confirmation API can be used without the receiver. */
enum fly_update_state fly_update_boot_status(void);
void fly_update_get_boot_info(struct fly_update_info *info);
int fly_update_confirm(void);
bool fly_update_self_test(void);
void fly_update_reset(void);

/* Drive the receiver serially from application context. */
void fly_update_init(void);
enum fly_update_state fly_update_status(void);
void fly_update_get_info(struct fly_update_info *info);
int fly_update_begin(uint32_t total, const uint8_t sha256[32]);
int fly_update_write(uint32_t offset, const void *data, uint32_t length);
int fly_update_finish(void);
int fly_update_request_test(void);
int fly_update_abort(void);
