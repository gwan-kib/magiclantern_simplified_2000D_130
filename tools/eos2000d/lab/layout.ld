/* Virtual test device only. No platform or card image is produced. */
ENTRY(lab_start)
MEMORY {
    test (rwx) : ORIGIN = 0x70000000, LENGTH = 1M
#ifdef STARTUP_FRAME
    scratch (rw) : ORIGIN = 0x700, LENGTH = 1024
#endif
}
SECTIONS {
    mailbox = ORIGIN(test) + 0x100;
    .loader 0x70001000 : { KEEP(*(.entry)) *(.loader) } > test
    ASSERT(SIZEOF(.loader) <= 0x1000, "loader exceeds the test page")
    .body 0x70040000 : AT(0x70002000) {
        _body = .;
        *(.text* .rodata* .data* .module*)
        . = ALIGN(4);
        LONG(0x31444e45)
        _body_end = .;
    } > test
    _source = LOADADDR(.body);
    _source_end = _source + SIZEOF(.body);
    ASSERT(_source_end <= _body - 0x1000, "overlap with destination")
    .bss (NOLOAD) : {
        _bss_start = .;
        *(.bss* COMMON)
        . = ALIGN(4);
        _bss_end = .;
#ifdef STARTUP_FRAME
    } > scratch
    ASSERT(SIZEOF(.bss) == 1024 && _bss_start == 0x700, "unexpected scratch data")
#else
    } > test
    ASSERT(_bss_end <= 0x700bf000, "stack guard overlap")
#endif
    _stack_top = ORIGIN(test) + LENGTH(test) - 0x1000;
    /DISCARD/ : { *(.comment .note* .ARM.exidx* .ARM.extab*) }
}
