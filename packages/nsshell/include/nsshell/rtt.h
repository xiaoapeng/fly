#ifndef FLY_NSSHELL_RTT_H
#define FLY_NSSHELL_RTT_H

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Pass NULL for RTT channel 0, or a pointer to a persistent channel number. */
size_t nsshell_rtt_read(void *context, void *data, size_t capacity);
size_t nsshell_rtt_write(void *context, const void *data, size_t size);

#ifdef __cplusplus
}
#endif

#endif
