/* SPDX-License-Identifier: GPL-2.0-or-later
 * QEMU generic-loader test before virtual reset. No EOS functions, ROM
 * changes, boot hooks or resident code. All space expires at reset. */
#ifndef POWERON_TEST
#error "Requires the emulator test linker script"
#endif
.syntax unified
.arm
.section .entry,"ax",%progbits
.global poweron, handoff
poweron:
    str sp, initial_sp
    ldr sp, =_stack_top
    push {r0-r12, lr}
    mrs r0, cpsr
    push {r0, r1}
    bl ml_loader
    ldr r0, =mailbox
    ldr r1, [r0]
    cmp r1, #2
    bne lab_rejected
    ldr r1, [r0, #8]
    cmp r1, #0
    bne lab_rejected
    ldr r1, [r0, #12]
    ldr r2, =TEST_COUNT
    cmp r1, r2
    bne lab_rejected
    pop {r0, r1}
    msr cpsr_f, r0
    pop {r0-r12, lr}
    ldr sp, initial_sp
handoff:
    ldr pc, virtual_reset
initial_sp: .word 0
virtual_reset: .word 0xffff0000
.ltorg
