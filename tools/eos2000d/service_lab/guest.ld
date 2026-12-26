ENTRY(service_start)
SECTIONS {
    mailbox = 0x70011000;
    .loader 0x70000000 : { KEEP(*(.entry)) *(.loader) *(.got*) }
    .body 0x70040000 : AT(0x70002000) {
        _body = .;
        *(.text*) *(.rodata*) *(.data*)
        . = ALIGN(4);
        LONG(0x31444e45)
        _body_end = .;
    }
    _source = LOADADDR(.body);
    _source_end = _source + SIZEOF(.body);
    .bss 0x70010000 (NOLOAD) : {
        _bss_start = .;
        *(.bss*) *(COMMON)
        . = ALIGN(4);
        _bss_end = .;
    }
    ASSERT(SIZEOF(.bss) == 1024, "unexpected CRC table size")
    /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) }
}
