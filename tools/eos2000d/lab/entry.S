/* SPDX-License-Identifier: GPL-2.0-or-later
 * Only for the qemu-eos lab memory device. The debugger calls this shim
 * at the measured cstart stop. No hooks, firmware writes or Canon APIs. */
#ifndef CONFIG_QEMU
#error "requires the isolated QEMU fixture"
#endif
.syntax unified
.arm
.section .entry,"ax",%progbits
.global lab_start, lab_return, saved_sp, resume_pc
saved_sp: .word 0
resume_pc: .word 0xfe0c3a38  /* docs/2000D-110/startup-map.md, verified before dispatch */
lab_start:
    str sp, saved_sp
    ldr sp, =_stack_top
    push {r0-r12, lr}
    mrs r0, cpsr
    push {r0, r1}
#ifdef STARTUP_FRAME
    /* Debugger-only experiment. The host checks the exact ROM, the stop,
     * stack and masks before the call. Repeat the stack checks on the guest
     * before borrowing any bytes. No executable code in Canon memory. */
    and r0, r0, #0xff
    cmp r0, #0xd3
    bne lab_rejected
    ldr r1, saved_sp
    cmp r1, #0x1000
    bne lab_rejected
    ldr r0, =0x688
    ldr r2, =0xeeeeeeee
1:  ldr r3, [r0], #4
    cmp r3, r2
    bne lab_rejected
    cmp r0, r1
    blo 1b
    mov sp, r1
#endif
    bl ml_loader
#ifdef STARTUP_FRAME
    /* Only restore the two borrowed ranges. Leave both guards intact
     * so a write past either limit remains detectable on return. */
    ldr sp, =_stack_top - 64
    ldr r2, =0xeeeeeeee
    mov r0, #0x700
2:  str r2, [r0], #4
    cmp r0, #0xb00
    blo 2b
    mov r0, #0xc00
3:  str r2, [r0], #4
    cmp r0, #0x1000
    blo 3b
#endif
    pop {r0, r1}
    msr cpsr_f, r0
    pop {r0-r12, lr}
    ldr sp, saved_sp
lab_return:
    ldr pc, resume_pc
.ltorg
