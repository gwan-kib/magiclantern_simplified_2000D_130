/* SPDX-License-Identifier: GPL-2.0-or-later
 * Minimal cache-hack loader test for the exact 2000D 1.1.0 ROM1.
 *
 * Mirrors the two writes in src/boot-d45-ch.c:
 *   - copy_and_restart patches HIJACK_CACHE_HACK_INITTASK_ADDR in ROM
 *   - local_pre_init_task patches HIJACK_CACHE_HACK_BSS_END_ADDR in ROM
 * The expected words and call sites are read from the canonical ROM1 and
 * checked again here before any write. In a CONFIG_QEMU build cache_fake()
 * writes the backing RAM of the ROM alias. No camera service is called. */
#ifndef LOADER_LAB
#error "Requires the loader lab fixture"
#endif
#include <stdint.h>

#define HIJACK_INSTR_BSS_END_ADDR       0xFE0C1B74u
#define HIJACK_INSTR_MY_ITASK           0xFE0C3B34u
#define ORIGINAL_BSS_END_INSTR          0xE3A0160Du  /* MOV R1, #0x00D00000 */
#define EXPECTED_ORIGINAL_BSS_END       0x00D00000u
#ifndef ORIGINAL_INIT_TASK
#define ORIGINAL_INIT_TASK              0xFE129718u
#endif
#define ROM_BASE                        0xFE0C0000u
#define RESTART_END                     0x00D00000u

/* Verified against the manifest ROM1 hash in tools/eos2000d/loader_lab.py. */
#define ROM_ENTRY_INSTR                 (*(volatile uint32_t *)(ROM_BASE + 0x00000u))
#define ROM_CSTART_BRANCH               (*(volatile uint32_t *)(ROM_BASE + 0x00638u))
#define ROM_BZERO_CALL                  (*(volatile uint32_t *)(ROM_BASE + 0x03A6Cu))
#define ROM_CREATE_TASK_CALL            (*(volatile uint32_t *)(ROM_BASE + 0x03B0Cu))
#define ROM_BSS_END_INSTR               (*(volatile uint32_t *)HIJACK_INSTR_BSS_END_ADDR)
#define ROM_INIT_TASK_PTR               (*(volatile uint32_t *)HIJACK_INSTR_MY_ITASK)

extern uint32_t _bss_start[], _bss_end[];
extern void diagnostic_entry(void);
#include "ml_primitives.h"

volatile uint32_t mailbox[4];           /* diagnostic output */
volatile uint32_t loader_result[4];     /* pre-reset loader observation */
volatile uint32_t pre_init_result[4];   /* pre-init heap reservation */
volatile uint32_t task_state[4];        /* my_init_task progress */
static uint32_t canon_init_task;

static uint32_t ror32(uint32_t value, unsigned shift)
{
    shift &= 31u;
    return shift ? (value >> shift) | (value << (32u - shift)) : value;
}

__attribute__((noinline)) static int identity_matches(void)
{
    return ROM_ENTRY_INSTR == 0xEA000001u &&
           ROM_CSTART_BRANCH == 0xEA000CFEu &&
           ROM_BZERO_CALL == 0xEB7D9789u &&
           ROM_CREATE_TASK_CALL == 0xEB7D05D0u &&
           ROM_BSS_END_INSTR == ORIGINAL_BSS_END_INSTR &&
           ROM_INIT_TASK_PTR == ORIGINAL_INIT_TASK;
}

static int pre_init_patch(void)
{
    uint32_t orig_instr = ROM_BSS_END_INSTR;
    uint32_t base = orig_instr & 0xFFFFF000u;
    pre_init_result[0] = 1;
    if (base != 0xE3A01000u)
        return 0;
    /* boot-d45-ch: new_end = RESTARTSTART rounded down to 64 KiB. */
    uint32_t new_instr = base | (8u << 8) | ((ML_RESTARTSTART >> 16) & 0xFFu);
    uint32_t orig_end = ror32(orig_instr & 0xFFu, 2u * ((orig_instr >> 8) & 0xFu));
    uint32_t new_end = ror32(new_instr & 0xFFu, 2u * ((new_instr >> 8) & 0xFu));
    if (orig_end != EXPECTED_ORIGINAL_BSS_END || new_end != ML_RESTARTSTART ||
            orig_end <= new_end || orig_end - new_end != ML_RESERVED_BYTES)
        return 0;
    pre_init_result[1] = orig_instr;
    pre_init_result[2] = new_instr;
    pre_init_result[3] = orig_end - new_end;
    *(volatile uint32_t *)HIJACK_INSTR_BSS_END_ADDR = new_instr;
    if (ROM_BSS_END_INSTR != new_instr)
        return 0;
    pre_init_result[0] = 2;
    return 1;
}

int my_init_task(int a, int b, int c, int d);

void ml_loader(void)
{
    zero_bss();
    loader_result[0] = 1;
#ifdef BROKEN_LOADER
    /* Deliberately broken negative control: patched heap end is withheld. */
    return;
#endif
    loader_result[3] = 1;
    if (!identity_matches())
        return;
    canon_init_task = ROM_INIT_TASK_PTR;
    if (canon_init_task != ORIGINAL_INIT_TASK)
        return;
    loader_result[3] = 2;
    *(volatile uint32_t *)HIJACK_INSTR_MY_ITASK = (uint32_t)&my_init_task;
    loader_result[3] = 3;
    if (ROM_INIT_TASK_PTR != (uint32_t)&my_init_task)
        return;
    loader_result[3] = 4;
    loader_result[1] = (uint32_t)&my_init_task;
    loader_result[2] = canon_init_task;
    loader_result[0] = 2;
}

int my_init_task(int a, int b, int c, int d)
{
    int (*init_task)(int, int, int, int);
    uint32_t cpsr;
    int answer;
    task_state[0] = 1;
    if (!pre_init_patch())
        return 0;
    task_state[1] = 1;
    /* Keep the checksum over one consistent copy while interrupts are
     * disabled; Canon's scheduler updates data words in the copied range. */
    __asm__ volatile ("mrs %0, cpsr" : "=r"(cpsr) :: "memory");
    __asm__ volatile ("msr cpsr_c, %0" :: "r"(cpsr | 0x80u) : "memory");
    diagnostic_entry();
    __asm__ volatile ("msr cpsr_c, %0" :: "r"(cpsr) : "memory");
    task_state[2] = 1;
    init_task = (int (*)(int, int, int, int))canon_init_task;
    answer = init_task(a, b, c, d);
    task_state[3] = (uint32_t)answer;
    return answer;
}
