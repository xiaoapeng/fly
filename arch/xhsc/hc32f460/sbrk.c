#include "hc32f4xx.h"

#include <errno.h>
#include <reent.h>
#include <stddef.h>
#include <stdint.h>

extern unsigned char __HeapBase[];
extern unsigned char __HeapLimit[];

/* Store allocation errors in the reentrancy context supplied by newlib. */
void *_sbrk_r(struct _reent *reent, ptrdiff_t increment)
{
    static unsigned char *heap_break = __HeapBase;
    const uintptr_t heap_base = (uintptr_t)__HeapBase;
    const uintptr_t heap_limit = (uintptr_t)__HeapLimit;

    /* Serialize updates on this single-core target, including task switches. */
    const uint32_t primask = __get_PRIMASK();
    __disable_irq();
    const uintptr_t previous_break = (uintptr_t)heap_break;

    /* Take the magnitude in unsigned arithmetic to handle PTRDIFF_MIN. */
    const uintptr_t movement = increment < 0 ? 0U - (uintptr_t)increment : (uintptr_t)increment;
    const uintptr_t available = increment < 0 ? previous_break - heap_base : heap_limit - previous_break;
    if (movement > available) {
        __set_PRIMASK(primask);
        reent->_errno = ENOMEM;
        return (void *)-1;
    }

    heap_break = (unsigned char *)(increment < 0 ? previous_break - movement : previous_break + movement);
    __set_PRIMASK(primask);
    return (void *)previous_break;
}

void *_sbrk(ptrdiff_t increment)
{
    return _sbrk_r(_REENT, increment);
}
