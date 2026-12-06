#include "gd32e53x_device.h"

extern uint32_t _estack;
extern uint32_t _sidata, _sdata, _edata;
extern uint32_t _sbss, _ebss;

extern void __libc_init_array(void);
extern int main(void);

void Reset_Handler(void) __attribute__((noreturn));

static void default_handler(void) __attribute__((noreturn));

static void default_handler(void)
{
    for (;;) {
        __WFI();
    }
}

#define WEAK_HANDLER(name) void name(void) __attribute__((weak, alias("default_handler"), noreturn))
WEAK_HANDLER(NMI_Handler);
WEAK_HANDLER(HardFault_Handler);
WEAK_HANDLER(MemManage_Handler);
WEAK_HANDLER(BusFault_Handler);
WEAK_HANDLER(UsageFault_Handler);
WEAK_HANDLER(SVC_Handler);
WEAK_HANDLER(DebugMon_Handler);
WEAK_HANDLER(PendSV_Handler);
WEAK_HANDLER(SysTick_Handler);
#define GD32E53X_IRQ(name, number) WEAK_HANDLER(name ## _IRQHandler);
#include "gd32e53x_irq.def"
#undef GD32E53X_IRQ
#undef WEAK_HANDLER

typedef union {
    const uint32_t *stack;
    void (*handler)(void);
} vector_entry_t;

/* 131 vector entries require the next power of two for VTOR alignment. */
static const vector_entry_t vectors[] __attribute__((used, section(".isr_vector"), aligned(1024))) = {
    [0].stack = &_estack,
    [1].handler = Reset_Handler,
    [2].handler = NMI_Handler,
    [3].handler = HardFault_Handler,
    [4].handler = MemManage_Handler,
    [5].handler = BusFault_Handler,
    [6].handler = UsageFault_Handler,
    [11].handler = SVC_Handler,
    [12].handler = DebugMon_Handler,
    [14].handler = PendSV_Handler,
    [15].handler = SysTick_Handler,
#define GD32E53X_IRQ(name, number) [16 + number].handler = name ## _IRQHandler,
#include "gd32e53x_irq.def"
#undef GD32E53X_IRQ
};

void Reset_Handler(void)
{
    /* Initialize ECC for the first 64 KiB of SRAM0 with aligned word stores. */
    for (uintptr_t address = 0x20000000U; address < 0x20010000U; address += sizeof(uint32_t)) {
        *(volatile uint32_t *)address = 0U;
    }

    SCB->VTOR = (uint32_t)(uintptr_t)vectors;
    SCB->CPACR |= 0xFU << 20; /* Full access to CP10 and CP11 for hard-float code. */
    __DSB();
    __ISB();

    const uint32_t *source = &_sidata;
    for (volatile uint32_t *dest = &_sdata; dest < &_edata; ++dest) {
        *dest = *source++;
    }
    for (volatile uint32_t *dest = &_sbss; dest < &_ebss; ++dest) {
        *dest = 0U;
    }

    __libc_init_array();
    (void)main();
    default_handler();
}
