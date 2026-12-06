#include "board.h"

#include "gd32e53x_device.h"
#include "mid/fly_log.h"

#include <string.h>

void board_init(void)
{
    /* Keep the 8 MHz IRC8M reset clock used by the board timebase. */
    __enable_irq();
}

void board_log(const char *message)
{
    (void)fly_log_write(message, strlen(message));
}

void board_idle(void)
{
    __WFI();
}
