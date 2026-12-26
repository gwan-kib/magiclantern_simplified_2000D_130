/* SPDX-License-Identifier: GPL-2.0-or-later
 * Minimal isolated ML copy, clear and CRC test. No camera services. */
#ifndef CONFIG_QEMU
#error "requires the isolated QEMU fixture"
#endif
#include <stdint.h>
#include "crc32.h"
extern uint32_t _bss_start[], _bss_end[], _body[], _body_end[], _source[], _source_end[];
extern volatile uint32_t mailbox[];
#include "ml_primitives.h"

#ifdef STILLS_CHECKS
extern int contracts(void);
extern int result_count(void);
#endif

#define LOADER __attribute__((section(".loader"), noinline))

#ifndef LOADER_LAB
LOADER __attribute__((noreturn)) void lab_rejected(void)
{
    /* Stop before executing any incomplete copy, even without a debugger. */
    for (;;) __asm__ volatile ("nop");
}
#endif

__attribute__((noinline)) void diagnostic_done(void)
{
    __asm__ volatile ("" ::: "memory");
}

__attribute__((noinline)) void diagnostic_entry(void)
{
#ifdef POWERON_TEST
    /* Canon has not started yet. Only checksum our relocated fixture. */
    crc32_init();
    mailbox[1] = crc32(_body, (uintptr_t)_body_end - (uintptr_t)_body,
                       CRC32_DEFAULT_SEED) ^ 0xffffffff;
#else
    /* Read only the canonical copied range from startup-map.md. The host
     * independently verifies its size, SHA-256 and contents before dispatch. */
    crc32_init();
    mailbox[1] = crc32((void *)0x1900, 315804, CRC32_DEFAULT_SEED) ^ 0xffffffff;
#endif
#ifdef STILLS_CHECKS
    mailbox[2] = contracts();
    mailbox[3] = result_count();
#else
    mailbox[2] = mailbox[3] = 0;
#endif
    mailbox[0] = 2;
    diagnostic_done();
}

#ifndef LOADER_LAB
LOADER void ml_loader(void)
{
    mailbox[0] = 1;
#ifdef SHORT_COPY
    blob_memcpy(_body, _source, _source_end - 1);
#else
    blob_memcpy(_body, _source, _source_end);
#endif
    for (volatile uint32_t *dst = _body, *src = _source; dst < _body_end; ++dst, ++src)
        if (*dst != *src)
            lab_rejected();
    zero_bss();
    diagnostic_entry();
}
#endif
