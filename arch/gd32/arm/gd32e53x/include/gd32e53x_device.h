#ifndef FLY_GD32E53X_DEVICE_H
#define FLY_GD32E53X_DEVICE_H

#include <autoconf.h>

#if !defined(CONFIG_ARCH_VENDOR_ARCHIVE_STARTUP_ONLY)
#include <gd32e53x.h>
/* The vendor calls this interrupt AES_IRQn and names its handler CAU_IRQHandler. */
#define CAU_IRQn AES_IRQn
#else

typedef enum {
    NonMaskableInt_IRQn = -14,
    HardFault_IRQn = -13,
    MemoryManagement_IRQn = -12,
    BusFault_IRQn = -11,
    UsageFault_IRQn = -10,
    SVCall_IRQn = -5,
    DebugMonitor_IRQn = -4,
    PendSV_IRQn = -2,
    SysTick_IRQn = -1,
#define GD32E53X_IRQ(name, number) name ## _IRQn = number,
#include "gd32e53x_irq.def"
#undef GD32E53X_IRQ
} IRQn_Type;

#define __DSP_PRESENT 1U
#define __FPU_PRESENT 1U
#define __MPU_PRESENT 1U
#define __NVIC_PRIO_BITS 4U
#define __Vendor_SysTickConfig 0U
#define __VTOR_PRESENT 1U
#include <core_cm33.h>

#endif /* CONFIG_ARCH_VENDOR_ARCHIVE_STARTUP_ONLY */

#endif /* FLY_GD32E53X_DEVICE_H */
