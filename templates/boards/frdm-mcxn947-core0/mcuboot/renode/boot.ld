/* Only for the FLY MCXN947 Core 0 Renode model. The APP must leave
 * the top 64 KiB of model SRAM untouched, including after handoff. */
ENTRY(reset)
MEMORY {
    FLASH(rx) : ORIGIN = 0, LENGTH = 64K
    RAM(rw) : ORIGIN = 0x20050000, LENGTH = 64K
}
SECTIONS {
    .text : {
        KEEP(*(.vectors))
        *(.text*) *(.rodata*)
        . = ALIGN(4);
    } > FLASH

    .rtt (NOLOAD) : { KEEP(*(.bss._SEGGER_RTT)) } > RAM
    ASSERT(_SEGGER_RTT == ORIGIN(RAM), "Unexpected Boot RTT address")

    .data : {
        _data = .;
        *(.data*)
        . = ALIGN(4);
        _edata = .;
    } > RAM AT> FLASH
    _idata = LOADADDR(.data);
    .bss (NOLOAD) : {
        _bss = .;
        *(.bss*) *(COMMON)
        . = ALIGN(4);
        _ebss = .;
    } > RAM

    _diag = ORIGIN(RAM) + LENGTH(RAM) - 16;
    _stack_top = _diag - 16;
    ASSERT(_ebss <= _stack_top - 16K, "Boot data and RTT leave less than 16 KiB for stack")
    .diagnostics _diag (NOLOAD) : { . += 16; } > RAM
}
