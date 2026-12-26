/* Loader lab only. The 512 KiB tail is reserved by the patched heap end. */
ENTRY(loader_entry)
MEMORY {
    reserved (rwx) : ORIGIN = 0xc80000, LENGTH = 512K
}
SECTIONS {
    .text : {
        KEEP(*(.entry))
        *(.text* .rodata* .data* .module*)
    } > reserved
    .bss (NOLOAD) : {
        _bss_start = .;
        *(.bss* COMMON)
        . = ALIGN(4);
        _bss_end = .;
    } > reserved
    _stack_top = ORIGIN(reserved) + LENGTH(reserved) - 0x1000;
    ASSERT(_bss_end <= ORIGIN(reserved) + 0x40000, "loader build too large")
    /DISCARD/ : { *(.comment .note* .ARM.exidx* .ARM.extab*) }
}
