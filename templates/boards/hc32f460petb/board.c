#include "board.h"

#include "hc32f4xx.h"
#include "mid/fly_log.h"

#include <string.h>

void board_init(void)
{
    /* Keep the 16 MHz HRC clock selected by the flash configuration. */
}

void board_log(const char *message)
{
    (void)fly_log_write(message, strlen(message));
}

void board_idle(void)
{
    __WFI();
}
