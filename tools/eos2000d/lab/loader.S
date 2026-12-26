/* SPDX-License-Identifier: GPL-2.0-or-later
 * Pre-reset loader-test entry in the reserved tail [0x00C80000, 0x00D00000).
 * It applies the two ROM patches through a small resident loader and then
 * enters Canon's ROM1 reset vector. No debugger call; the test image is
 * loaded by QEMU's generic loader before the guest starts. */
#ifndef LOADER_LAB
#error "Requires the loader lab linker script"
#endif
.syntax unified
.arm
.section .entry,"ax",%progbits
.global loader_entry, loader_rejected
loader_entry:
    str sp, initial_sp
    ldr sp, =_stack_top
    push {r0-r12, lr}
    mrs r0, cpsr
    push {r0, r1}
    bl ml_loader
    /* The loader may start Canon only after its verified patch succeeded. */
    ldr r0, =loader_result
    ldr r1, [r0]
    cmp r1, #2
    bne loader_rejected
    ldr r1, [r0, #4]
    ldr r2, =my_init_task
    cmp r1, r2
    bne loader_rejected
    ldr r1, [r0, #8]
    ldr r2, =ORIGINAL_INIT_TASK
    cmp r1, r2
    bne loader_rejected
    pop {r0, r1}
    msr cpsr_f, r0
    pop {r0-r12, lr}
    ldr sp, initial_sp
    ldr pc, =0xffff0000
loader_rejected:
    b loader_rejected
initial_sp: .word 0
.ltorg
