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
    bl ml_loader
    pop {r0, r1}
    msr cpsr_f, r0
    pop {r0-r12, lr}
    ldr sp, saved_sp
lab_return:
    ldr pc, resume_pc
.ltorg
