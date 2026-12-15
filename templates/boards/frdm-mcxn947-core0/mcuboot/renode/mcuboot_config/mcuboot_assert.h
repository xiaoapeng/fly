#pragma once
extern void fault(void);
#define ASSERT(x)                                                                                  \
    do {                                                                                           \
        if (!(x))                                                                                  \
            fault();                                                                               \
    } while (0)
