#pragma once

#include <stdint.h>

extern uint32_t mcx_flash_error;

static inline uint32_t port_flash_error(void)
{
    return mcx_flash_error;
}

static inline void port_clear_flash_error(void)
{
    mcx_flash_error = 0;
}
