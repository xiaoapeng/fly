#include <nsshell/rtt.h>

#include <limits.h>
#include <stdint.h>

#include <SEGGER_RTT.h>

static unsigned int channel_number(const void *context)
{
    return context == NULL ? 0u : *(const unsigned int *)context;
}

static unsigned int transfer_size(size_t size)
{
#if SIZE_MAX > UINT_MAX
    if (size > UINT_MAX) {
        return UINT_MAX;
    }
#endif
    return (unsigned int)size;
}

size_t nsshell_rtt_read(void *context, void *data, size_t capacity)
{
    const unsigned int channel = channel_number(context);
    if (data == NULL || capacity == 0u || channel >= SEGGER_RTT_MAX_NUM_DOWN_BUFFERS) {
        return 0u;
    }

    return SEGGER_RTT_Read(channel, data, transfer_size(capacity));
}

size_t nsshell_rtt_write(void *context, const void *data, size_t size)
{
    const unsigned int channel = channel_number(context);
    if (data == NULL || size == 0u || channel >= SEGGER_RTT_MAX_NUM_UP_BUFFERS) {
        return 0u;
    }

    return SEGGER_RTT_Write(channel, data, transfer_size(size));
}
