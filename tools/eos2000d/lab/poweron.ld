/* QEMU pre-reset experiment. Test for a 512 KiB budget only. */
ENTRY(poweron)
MEMORY {
    trial (rwx) : ORIGIN = 0xc80000, LENGTH = 512K
}
SECTIONS {
    .loader : { KEEP(*(.entry)) *(.loader) } > trial
    ASSERT(SIZEOF(.loader) <= 0x800, "test loader too large")
    mailbox = ORIGIN(trial) + 0x800;
    .body 0xcc0000 : AT(0xc81000) {
        _body = .;
        *(.text* .rodata* .data* .module*)
        . = ALIGN(4);
        LONG(0x31444e45)
        _body_end = .;
    } > trial
    _source = LOADADDR(.body);
    _source_end = _source + SIZEOF(.body);
    ASSERT(_source_end <= _body - 4096, "source overflow")
    .bss (NOLOAD) : {
        _bss_start = .;
        *(.bss* COMMON)
        . = ALIGN(4);
        _bss_end = .;
    } > trial
    _stack_top = ORIGIN(trial) + LENGTH(trial) - 4096;
    ASSERT(_bss_end <= _stack_top - 65536 - 4096, "test stack overlap")
    /DISCARD/ : { *(.comment .note* .ARM.exidx* .ARM.extab*) }
}
