/* HC32F460PETB main flash, contiguous SRAM and retention SRAM. */
ENTRY(Reset_Handler)

MEMORY
{
    /* The final 32 bytes of the physical flash are reserved. */
    FLASH   (rx)  : ORIGIN = 0x00000000, LENGTH = 0x0007FFE0
    RAM     (rwx) : ORIGIN = 0x1FFF8000, LENGTH = 188K
    RET_RAM (rwx) : ORIGIN = 0x200F0000, LENGTH = 4K
}

PHDRS
{
    flash PT_LOAD FLAGS(5);
    ram PT_LOAD FLAGS(6);
    retention PT_LOAD FLAGS(6);
}

SECTIONS
{
    .vectors :
    {
        KEEP(*(.vectors))
    } > FLASH :flash

    /* The silicon reads these eight configuration words on reset. */
    .icg_sec 0x00000400 :
    {
        KEEP(*(.icg_sec))
    } > FLASH :flash

    .text :
    {
        *(.text .text.*)
        *(.rodata .rodata.*)
        PROVIDE_HIDDEN (__start_ns_init_fini_array = ALIGN(., 4));
        KEEP (*(SORT(.ns_init_fini_array.*)));
        PROVIDE_HIDDEN (__end_ns_init_fini_array = ALIGN(., 4));
        *(.glue_7 .glue_7t)
        KEEP(*(.init))
        KEEP(*(.fini))
        . = ALIGN(4);
    } > FLASH :flash

    .ARM.extab :
    {
        *(.ARM.extab* .gnu.linkonce.armextab.*)
    } > FLASH :flash

    .ARM.exidx :
    {
        __exidx_start = .;
        *(.ARM.exidx* .gnu.linkonce.armexidx.*)
        __exidx_end = .;
    } > FLASH :flash

    .preinit_array :
    {
        PROVIDE_HIDDEN(__preinit_array_start = .);
        KEEP(*(.preinit_array))
        PROVIDE_HIDDEN(__preinit_array_end = .);
    } > FLASH :flash

    .init_array :
    {
        PROVIDE_HIDDEN(__init_array_start = .);
        KEEP(*(SORT_BY_INIT_PRIORITY(.init_array.*)))
        KEEP(*(.init_array))
        PROVIDE_HIDDEN(__init_array_end = .);
    } > FLASH :flash

    .fini_array :
    {
        PROVIDE_HIDDEN(__fini_array_start = .);
        KEEP(*(SORT_BY_INIT_PRIORITY(.fini_array.*)))
        KEEP(*(.fini_array))
        PROVIDE_HIDDEN(__fini_array_end = .);
    } > FLASH :flash

    __etext = LOADADDR(.data);
    .data :
    {
        . = ALIGN(4);
        __data_start__ = .;
        *(vtable)
        *(.data .data.*)
        *(.ramfunc .ramfunc.*)
        . = ALIGN(4);
        __data_end__ = .;
    } > RAM AT > FLASH :ram

    /* Keep the RAM segment's LMA offset across alignment gaps. */
    .bss (NOLOAD) : AT(LOADADDR(.data) + ADDR(.bss) - ADDR(.data))
    {
        . = ALIGN(4);
        __bss_start__ = .;
        *(.bss .bss.*)
        *(COMMON)
        . = ALIGN(4);
        __bss_end__ = .;
    } > RAM :ram

    .noinit (NOLOAD) : AT(LOADADDR(.data) + ADDR(.noinit) - ADDR(.data))
    {
        *(.noinit .noinit.*)
    } > RAM :ram

    /* The startup object defines the heap and stack reservations in RAM. */
    .heap_stack (NOLOAD) :
    {
        . = ALIGN(8);
        __end__ = .;
        PROVIDE(end = .);
        PROVIDE(_end = .);
        KEEP(*(.heap))
        KEEP(*(.stack))
    } > RAM :NONE

    __etext_ret_ram = LOADADDR(.ret_ram_data);
    .ret_ram_data :
    {
        . = ALIGN(4);
        __data_start_ret_ram__ = .;
        *(.ret_ram_data .ret_ram_data.*)
        . = ALIGN(4);
        __data_end_ret_ram__ = .;
    } > RET_RAM AT > FLASH :retention

    .ret_ram_bss (NOLOAD) : AT(LOADADDR(.ret_ram_data) + ADDR(.ret_ram_bss) - ADDR(.ret_ram_data))
    {
        . = ALIGN(4);
        __bss_start_ret_ram__ = .;
        *(.ret_ram_bss .ret_ram_bss.*)
        . = ALIGN(4);
        __bss_end_ret_ram__ = .;
    } > RET_RAM :retention

    .ARM.attributes 0 : { *(.ARM.attributes) } :NONE
}

ASSERT(ADDR(.vectors) == ORIGIN(FLASH) && SIZEOF(.vectors) == 640, "Missing HC32F460 exception vectors at flash base")
ASSERT(SIZEOF(.icg_sec) == 32, "HC32F460 flash configuration must contain eight words")
ASSERT(__HeapLimit <= __StackLimit, "HC32F460 heap overlaps the stack")
ASSERT(__StackTop <= ORIGIN(RAM) + LENGTH(RAM), "Not enough SRAM for the heap and stack")
