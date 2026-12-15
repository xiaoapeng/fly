#pragma once
extern void mcx_boot_fault(void);
#define ASSERT(x) do { if (!(x)) mcx_boot_fault(); } while (0)
