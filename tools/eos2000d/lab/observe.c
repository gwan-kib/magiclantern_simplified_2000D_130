/* SPDX-License-Identifier: GPL-2.0-or-later
 * Host-side QEMU 4.2.1 plugin. Observe one emulated CPU, never guest data.
 * Counts translated CPU stores only. DMA and host writes are out of scope.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <qemu-plugin.h>

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;
static unsigned count, step;
static uint64_t stops[9];
static uint64_t before, heap, tail, sentinel, maximum;
static bool reset;

static void observe_store(unsigned cpu, qemu_plugin_meminfo_t info,
                          uint64_t addr, void *data)
{
    (void)cpu;
    (void)data;
    if (step == count) return;
    if (addr >= 0x40000000 && addr < 0x60000000) addr -= 0x40000000;
    uint64_t end = addr + (1ULL << qemu_plugin_mem_size_shift(info));
    if (end <= 0x2d0000 || addr >= 0xd00000) return;
    if (!reset) {
        before++;
        return;
    }
    heap++;
    if (end > 0xc80000 && addr < 0xcffff4) tail++;
    if (end > 0xcffff4) sentinel++;
    if (addr < 0xcffff4 && end > maximum) maximum = end;
}

static void execute(unsigned cpu, void *data)
{
    (void)cpu;
    uint64_t pc = *(uint64_t *)data;
    if (step >= count) return;
    if (pc == 0xffff0000) reset = true;
    if (pc != stops[step]) {
        fprintf(stderr, "[T7-CPU] out-of-order\n");
        return;
    }
    step++;
    if (step == count) {
        fprintf(stderr, "[T7-CPU] steps=%u before=%"PRIu64" heap=%"PRIu64
                " tail=%"PRIu64" sentinel=%"PRIu64" high=%"PRIu64"\n",
                step, before, heap, tail, sentinel, maximum);
    }
}

static void translate(qemu_plugin_id_t id, struct qemu_plugin_tb *tb)
{
    (void)id;
    for (size_t i = 0; i < qemu_plugin_tb_n_insns(tb); ++i) {
        struct qemu_plugin_insn *insn = qemu_plugin_tb_get_insn(tb, i);
        uint64_t pc = qemu_plugin_insn_vaddr(insn);
        for (unsigned k = 0; k < count; ++k) {
            if (pc == stops[k])
                qemu_plugin_register_vcpu_insn_exec_cb(insn, execute, QEMU_PLUGIN_CB_NO_REGS, &stops[k]);
        }
        qemu_plugin_register_vcpu_mem_cb(insn, observe_store, QEMU_PLUGIN_CB_NO_REGS, QEMU_PLUGIN_MEM_W, NULL);
    }
}

QEMU_PLUGIN_EXPORT int qemu_plugin_install(qemu_plugin_id_t id, const qemu_info_t *info,
                                           int argc, char **argv)
{
    if (!info->system_emulation || strcmp(info->target_name, "arm") ||
        info->system.smp_vcpus != 1 || (argc != 9 && argc != 3)) return -1;
    count = argc;
    for (unsigned i = 0; i < count; ++i) {
        char *end;
        stops[i] = strtoull(argv[i], &end, 16);
        if (!stops[i] || stops[i] > UINT32_MAX || *end) return -1;
    }
    qemu_plugin_register_vcpu_tb_trans_cb(id, translate);
    return 0;
}
