#include <stddef.h>
#include <stdint.h>

#include "autoconf.h"
#include "mid/fly_log.h"

#if defined(CONFIG_PACKAGE_SCHEDULER_NONE)
void stdout_write(void *stream, const uint8_t *data, size_t size)
#else
void platform_stdout_write(void *stream, const uint8_t *data, size_t size)
#endif
{
    (void)stream;
    (void)fly_log_write(data, size);
}
