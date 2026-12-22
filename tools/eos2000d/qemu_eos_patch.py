#!/usr/bin/env python3
"""Add a provisional EOS 2000D model to reticulatedpines/qemu-eos.

Target source:
    reticulatedpines/qemu-eos, branch qemu-eos-v4.2.1

This modifies emulator source only. The model parameters are a QEMU bring-up
starting point based on the existing 1300D model and historical 2000D.110
evidence. They are NOT verified Canon 2000D firmware 1.3.0 platform constants
and must not be copied into Magic Lantern's physical-camera platform files.
"""

from __future__ import annotations

import argparse
from pathlib import Path

MODEL_DEFINE = '#define MODEL_NAME_2000D "2000D"'

MODEL_BLOCK = r'''    {
        /*
         * EOS 2000D / 1500D / Rebel T7 — provisional QEMU bring-up model.
         *
         * Values below intentionally start from qemu-eos' late DIGIC IV
         * 1300D model, cross-checked where possible against historical
         * 2000D.110 Magic Lantern data. They require validation against the
         * canonical 2000D firmware 1.3.0 images and QEMU traces.
         */
        .name                   = MODEL_NAME_2000D,
        .digic_version          = 4,
        .ram_size               = 0x10000000,   /* provisional: 256MB */
        .rom0_size              = 0x02000000,   /* provisional: 32MB */
        .rom1_size              = 0x02000000,   /* provisional: 32MB */
        .firmware_start         = 0xFF0C0000,   /* qemu-eos D4 late-body convention; verify */
        .firmware_version       = 130,
        .dryos_timer_id         = 1,            /* provisional: copied from 1300D */
        .dryos_timer_interrupt  = 0x09,         /* provisional: copied from 1300D */
        .mpu_request_register   = 0xC022D0C4,   /* provisional */
        .mpu_request_bitmask    = 0x00100000,   /* provisional */
        .mpu_status_register    = 0xC022F484,   /* provisional */
        .current_task_addr      = 0x31170,       /* matches historical 2000D.110 and 1300D.110 */
        .sd_driver_interrupt    = 0x4B,          /* provisional */
        .sd_dma_interrupt       = 0x32,          /* provisional */
        .card_led_address       = 0xC0220134,    /* historical 2000D.110 + 1300D.110 */
        .uart_rx_interrupt      = 0x38,          /* provisional */
        .rtc_time_correct       = 0xFD,          /* provisional */
        .rtc_cs_register        = 0xC022D0B8,    /* provisional */
        .dedicated_movie_mode   = 1,
    },
'''

MACHINE_INIT = r'''static void eos_2000D_machine_init(MachineClass *mc)
{
    mc->desc = "Canon EOS 2000D / Rebel T7 (provisional)";
    mc->init = eos_init;
}

'''

FIRMWARE_110_PROFILE = r'''    /* EOS2000D_110_ROM1_ONLY: exact local 1.1.0 dump; never load invalid ROM0. */
    const char *eos2000d_options = qemu_opt_get(qemu_get_machine_opts(), "firmware");
    if (strcmp(eos_state->model->name, MODEL_NAME_2000D) == 0 &&
        eos2000d_options && atoi(eos2000d_options) == 110)
    {
        eos_state->model->firmware_version = 110;
        eos_state->model->rom0_size = 0;
        eos_state->model->rom1_addr = 0xF8000000;
        eos_state->model->rom1_size = 0x02000000;
        eos_state->model->firmware_start = 0xFE0C0000;
    }

'''

FIRMWARE_110_MAIN_ENTRY = r'''    /* EOS2000D_110_MAIN_ENTRY: explicit experiment, not a reset/bootloader claim. */
    if (strcmp(eos_state->model->name, MODEL_NAME_2000D) == 0 &&
        options && atoi(options) == 110 && strstr(options, "start=main"))
    {
        eos_state->cpu0->env.regs[15] = eos_state->model->firmware_start;
        fprintf(stderr, "[EOS2000D] direct main entry: 0x%08X (reset bypassed)\n",
                eos_state->cpu0->env.regs[15]);
    }

'''


FIRMWARE_110_LOW_VECTORS = r'''    /* EOS2000D_110_LOW_VECTORS: optional bootloader-state experiment. */
    if (strcmp(eos_state->model->name, MODEL_NAME_2000D) == 0 &&
        options && atoi(options) == 110 && strstr(options, "start=main") &&
        strstr(options, "vectors=low"))
    {
        uint64_t before = eos_state->cpu0->env.cp15.sctlr_ns;
        eos_state->cpu0->env.cp15.sctlr_ns &= ~SCTLR_V;
        fprintf(stderr, "[EOS2000D] low vectors experiment: SCTLR 0x%08" PRIX64
                " -> 0x%08" PRIX64 " (bootloader state assumed)\n",
                before, eos_state->cpu0->env.cp15.sctlr_ns);
    }

'''


class PatchError(RuntimeError):
    pass


def _insert_once(text: str, marker: str, insertion: str, already: str) -> str:
    if already in text:
        return text
    if marker not in text:
        raise PatchError(f"required anchor not found: {marker!r}")
    return text.replace(marker, insertion + marker, 1)


def patch_texts(model_h: str, model_c: str, eos_c: str) -> tuple[str, str, str]:
    model_h = _insert_once(
        model_h,
        '#define MODEL_NAME_A1100 "A1100"',
        MODEL_DEFINE + "\n",
        MODEL_DEFINE,
    )

    model_c = _insert_once(
        model_c,
        "    {\n        .name                   = MODEL_NAME_A1100,",
        MODEL_BLOCK,
        ".name                   = MODEL_NAME_2000D,",
    )

    eos_c = _insert_once(
        eos_c,
        "static void eos_A1100_machine_init(MachineClass *mc)",
        MACHINE_INIT,
        "static void eos_2000D_machine_init(MachineClass *mc)",
    )

    eos_c = _insert_once(
        eos_c,
        "DEFINE_MACHINE(MODEL_NAME_A1100, eos_A1100_machine_init)",
        "DEFINE_MACHINE(MODEL_NAME_2000D, eos_2000D_machine_init)\n",
        "DEFINE_MACHINE(MODEL_NAME_2000D, eos_2000D_machine_init)",
    )

    if "EOS2000D_110_ROM1_ONLY" not in eos_c:
        init_anchor = "static void eos_init_common(void)\n{\n    eos_init_cpu();"
        if init_anchor not in eos_c:
            raise PatchError("required anchor not found: eos_init_common")
        eos_c = eos_c.replace(
            init_anchor,
            "static void eos_init_common(void)\n{\n" + FIRMWARE_110_PROFILE + "    eos_init_cpu();",
            1,
        )
    eos_c = _insert_once(
        eos_c,
        '    if (options)\n    {\n        /* fixme: reinventing the wheel */',
        FIRMWARE_110_MAIN_ENTRY,
        "EOS2000D_110_MAIN_ENTRY",
    )

    eos_c = _insert_once(
        eos_c,
        '    if (options)\n    {\n        /* fixme: reinventing the wheel */',
        FIRMWARE_110_LOW_VECTORS,
        "EOS2000D_110_LOW_VECTORS",
    )

    return model_h, model_c, eos_c


def patch_flashif_texts(eos_h: str, eos_c: str) -> tuple[str, str]:
    """Install the disabled-by-default experiment without altering firmware."""
    eos_h = _insert_once(eos_h, '#include "target/arm/cpu.h"',
                         '#include "hw/eos/eos2000d_flashif.h"\n', 'hw/eos/eos2000d_flashif.h')
    eos_h = _insert_once(eos_h, '    uint32_t flash_state_machine;',
                         '    EosFlashIF experimental_flashif;\n', 'EosFlashIF experimental_flashif;')
    eos_c = _insert_once(eos_c, '#include "sysemu/sysemu.h"',
                         '#include "sysemu/reset.h"\n', '#include "sysemu/reset.h"')
    glue = Path(__file__).with_name('eos2000d_flashif_glue.c.inc').read_text()
    # Refresh the older generated log labels when upgrading a patched tree.
    if 'EOS2000D_FLASHIF_EXPERIMENT' in eos_c and 'id=c22539 (hypothesis)' in eos_c:
        eos_c = eos_c.replace("id=c22539 (hypothesis)", "id=%06x (hypothesis)")
        eos_c = eos_c.replace("s->experimental_flashif.address4 ? 4 : 3);",
                              "s->experimental_flashif.address4 ? 4 : 3, eos_fi_rdid(&s->experimental_flashif));")
        eos_c = eos_c.replace("experimental c22539 controller latch", "experimental flash controller latch")
    eos_c = _insert_once(eos_c, '// io range access', glue, 'EOS2000D_FLASHIF_EXPERIMENT')
    eos_c = _insert_once(eos_c, '    return eos_handler(addr, type, 0);',
                         '    unsigned value = 0;\n'
                         '    if (eos_fi_mmio(addr, size, false, &value)) return value;\n',
                         'eos_fi_mmio(addr, size, false')
    eos_c = _insert_once(eos_c, '    eos_handler(addr, type, val);',
                         '    unsigned value = val;\n'
                         '    if (eos_fi_mmio(addr, size, true, &value)) return;\n',
                         'eos_fi_mmio(addr, size, true')
    read_anchor = '    fprintf(stderr, "ROM read: %x %x\\n", (int)addr, (int)size);'
    read_hook = r'''    /* EOS2000D_FLASHIF_ROM_READ: use the backing array for ordinary reads. */
    EOSState *s = (EOSState *)((intptr_t) opaque & ~1);
    unsigned rom_id = (intptr_t) opaque & 1;
    if (s->experimental_flashif.enabled && rom_id == 1) {
        uint32_t value = 0;
        if (eos_fi_bank_read(&s->experimental_flashif, addr, size, &value)) {
            eos_fi_log(s, "data-read", addr, size, value);
            return value;
        }
        uint64_t raw = 0;
        uint8_t *backing = memory_region_get_ram_ptr(&s->rom1);
        for (unsigned i = 0; i < size; i++) raw |= (uint64_t)backing[addr + i] << (8 * i);
        return raw;
    }
'''
    eos_c = _insert_once(eos_c, read_anchor, read_hook, 'EOS2000D_FLASHIF_ROM_READ')
    write_hook = r'''    /* EOS2000D_FLASHIF_ROM_WRITE: commands never modify ROM backing. */
    if (rom_id == 1 && eos_fi_bank_write(&s->experimental_flashif, addr, size, value)) {
        eos_fi_log(s, "command-write", addr, size, value);
        memory_region_rom_device_set_romd(&s->rom1,
                                          s->experimental_flashif.phase == EOS_FI_IDLE);
        return;
    }

'''
    eos_c = _insert_once(eos_c, '    if (strcmp(s->model->name, MODEL_NAME_1300D) == 0)',
                         write_hook, 'EOS2000D_FLASHIF_ROM_WRITE')
    selection = r'''    /* EOS2000D_FLASHIF_SELECTION: reject unsupported/ambiguous experiments. */
    int flash_selection = eos_fi_select(&eos_state->experimental_flashif,
                                        eos_state->model->name, eos2000d_options);
    if (flash_selection < 0) {
        fprintf(stderr, "Invalid experimental flash-id or reset-window: requires 2000D firmware 110; "
                "an explicit flash-id and supported option tokens\n");
        exit(1);
    }
    if (flash_selection)
        fprintf(stderr, "[EOS2000D] EXPERIMENTAL flash-id=%06x; "
                "physical T7 identity UNVERIFIED\n", eos_fi_rdid(&eos_state->experimental_flashif));

'''
    if "EOS2000D_FLASHIF_SELECTION" in eos_c and "EXPERIMENTAL flash-id=c22539" in eos_c:
        old = selection.replace("an explicit flash-id and supported", "flash-id=c22539 and exact supported")
        old = old.replace("flash-id=%06x", "flash-id=c22539").replace(", eos_fi_rdid(&eos_state->experimental_flashif)", "")
        if old not in eos_c:
            raise PatchError("unexpected previous FlashIF selector")
        eos_c = eos_c.replace(old, selection)
    eos_c = _insert_once(eos_c, '    eos_init_cpu();', selection, 'EOS2000D_FLASHIF_SELECTION')
    reset = r'''    /* EOS2000D_FLASHIF_RESET: registration only for the opt-in device. */
    if (eos_state->experimental_flashif.enabled)
        qemu_register_reset(eos_fi_qemu_reset, eos_state);

'''
    eos_c = _insert_once(eos_c, '    /* hijack machine option "firmware"', reset,
                         'EOS2000D_FLASHIF_RESET')
    return eos_h, eos_c


def patch_storage(eos_c: str) -> str:
    """Make only the 2000D.110 IDE drive optional on the pinned EOS tree."""
    def replace(old, new):
        nonlocal eos_c
        if eos_c.count(new) == 1 and old not in eos_c.replace(new, ""):
            return
        if eos_c.count(old) != 1 or new in eos_c:
            raise PatchError(f"missing or ambiguous EOS storage anchor: {old[:55]}")
        eos_c = eos_c.replace(old, new)

    # qtest's accelerator never executes a guest. Use it to exercise the
    # live EOS wrappers and real IDE core in CI with no camera files.
    replace('#include "sysemu/reset.h"',
            '#include "sysemu/reset.h"\n#include "sysemu/qtest.h"')
    for index in (0, 1):
        anchor = f"    /* populate ROM{index} */\n    if (ROM{index}_SIZE"
        replace(anchor + ")", anchor + " && !qtest_enabled())")

    replace('    if (!dj) {\n        fprintf(stderr, "CF init failed',
            '''    if (!dj && (strcmp(eos_state->model->name, MODEL_NAME_2000D) ||
                eos_state->model->firmware_version != 110)) {
        fprintf(stderr, "CF init failed''')
    replace('''    ide_create_drive(&eos_state->cf.bus, 0, dj);
    eos_state->cf.bus.ifs[0].drive_kind = IDE_CFATA;''',
            '''    if (dj) {
        ide_create_drive(&eos_state->cf.bus, 0, dj);
        eos_state->cf.bus.ifs[0].drive_kind = IDE_CFATA;
    }''')

    anchor = "static int cfdma_read_data(CFState *cf);"
    replace(anchor, '''/* The bus is initialized even without a drive. No transfer can
 * complete and no CF IRQ may be queued without a block backend. */
static bool eos_cf_present(void)
{
    return eos_state->cf.bus.ifs[0].blk != NULL;
}

''' + anchor)
    for field in ("dma_read_request", "dma_write_request", "pending_interrupt"):
        anchor = "if (eos_state->cf." + field
        # The pending IRQ has an additional enable condition.
        replace(anchor, "if (eos_cf_present() && eos_state->cf." + field)
    dma = "        return eos_handle_A1100_IS_init(parm,address,type,value);\n    }"
    ata = ("unsigned int eos_handle_cfata(unsigned int parm, unsigned int address, "
           "unsigned char type, unsigned int value)\n{")
    for anchor, label in ((dma, "CFDMA"), (ata, "CFATA")):
        replace(anchor, anchor + '''
    if (!eos_cf_present()) {
        io_log("''' + label + '''", address, type, value, 0, "no CF backend", 0, 0);
        return 0;
    }''')
    return eos_c


def patch_reset_window(eos_c: str) -> str:
    """Optional 110 vector mapping. See docs/2000D-110/reset-window.md."""
    pool = r'''    /* EOS2000D_110_RAM_LAYOUT: the 110 LV_WORK range ends at
     * 0x5fffff80. Subtract the D4 uncached alias and round up to a page.
     * Experimental guest backing only, never a hardware capacity claim. */
    if (eos_ram_layout(eos2000d_options)) {
        if (CACHING_BIT != 0x40000000) {
            fprintf(stderr, "Unexpected 2000D.110 RAM alias\n");
            exit(1);
        }
        eos_state->model->ram_size = 0x20000000;
        fprintf(stderr, "[EOS2000D] EXPERIMENTAL 512 MiB guest RAM\n");
    }

'''
    eos_c = _insert_once(eos_c, '    eos_init_cpu();', pool, 'EOS2000D_110_RAM_LAYOUT')
    block = r'''    /* EOS2000D_110_RESET_WINDOW: opt-in ROM1 alias, never a guest patch. */
    if (eos_reset_window(eos_state->model->name, options) == 1) {
        if (qtest_enabled() || ROM1_SIZE != 0x02000000) {
            fprintf(stderr, "Invalid experimental 2000D.110 reset-window options\n");
            exit(1);
        }
        gchar *digest = g_compute_checksum_for_data(G_CHECKSUM_SHA256,
            memory_region_get_ram_ptr(&eos_state->rom1), ROM1_SIZE);
        bool exact = digest && !strcmp(digest,
            "7c17f49c5521ffe2fa140371a1bcb6353874b94d5c2669982b86f35e639c1a12");
        g_free(digest);
        if (!exact) {
            fprintf(stderr, "Reset window requires the canonical 2000D.110 ROM1\n");
            exit(1);
        }
        MemoryRegion *window = g_new(MemoryRegion, 1);
        memory_region_init_alias(window, NULL, "eos.110.reset-window",
                                 &eos_state->rom1, 0x10000, 0x10000);
        memory_region_set_readonly(window, true);
        memory_region_add_subregion_overlap(eos_state->system_mem,
                                            0xffff0000, window, 1);
        fprintf(stderr, "[EOS2000D] EXPERIMENTAL ROM1 reset window (+10000)\n");
    }

'''
    eos_c = _insert_once(eos_c, '    /* init SD card */', block, 'EOS2000D_110_RESET_WINDOW')
    lab = r'''    /* EOS2000D_110_ML_LAB: dedicated synthetic test memory, not EOS RAM.
     * Only accessible after the exact model, selector and ROM checks above. */
    if (eos_ml_lab_selected(options)) {
        MemoryRegion *test = g_new(MemoryRegion, 1);
        memory_region_init_ram(test, NULL, "eos.110.lab", 0x100000, &error_abort);
        memset(memory_region_get_ram_ptr(test), 0xa5, 0x100000);
        memory_region_add_subregion(eos_state->system_mem, 0x70000000, test);
    }

'''
    return _insert_once(eos_c, '    /* init SD card */', lab, 'EOS2000D_110_ML_LAB')


def patch_jp51(eos_h, eos_c, engine):
    """Opt-in JPEG initialization behavior restricted to one observed initialization path."""
    eos_h = _insert_once(eos_h, '#include "hw/eos/eos2000d_flashif.h"',
                         '#include "hw/eos/eos2000d_jp51.h"\n', 'hw/eos/eos2000d_jp51.h')
    eos_h = _insert_once(eos_h, '    EosFlashIF experimental_flashif;',
                         '    EosJP51 experimental_jp51;\n', 'EosJP51 experimental_jp51;')
    eos_c = _insert_once(eos_c, '    eos_fi_reset(&s->experimental_flashif);',
                         '    eos_jp51_reset(&s->experimental_jp51);\n', 'eos_jp51_reset(')
    enable = r'''    if (eos_jp51_selected(eos2000d_options)) {
        eos_state->experimental_jp51.enabled = true;
        fprintf(stderr, "[EOS2000D] EXPERIMENTAL JP51 mode 7 initialization\n");
    }
'''
    eos_c = _insert_once(eos_c, '    eos_init_cpu();', enable, 'eos_jp51_selected(')
    marker = "unsigned int eos_handle_jpcore("
    if engine.count(marker) != 1:
        raise PatchError("missing or ambiguous JPCORE handler")
    start = engine.index(marker)
    hook = '''    /* EOS2000D_JP51_HOOK: track programmed buffers and mode. */
    if (parm == 0 && (type & MODE_WRITE))
        eos_jp51_write(&eos_state->experimental_jp51, address, value);
'''
    # Place the write hook before the common switch so all four registers count.
    engine = engine[:start] + _insert_once(engine[start:], '    /* common */',
        hook, 'EOS2000D_JP51_HOOK')
    read = '''            if (parm == 0 && !(type & MODE_WRITE))
                ret = eos_jp51_status(&eos_state->experimental_jp51, ret);
'''
    target = '            break;\n\n        case 0x0004:\n            msg = "mode? (encode, decode etc)";'
    engine = engine[:start] + _insert_once(engine[start:], target, read, 'eos_jp51_status(')
    irq = '''            if (parm == 0 && !(type & MODE_WRITE) &&
                eos_jp51_init_irq(&eos_state->experimental_jp51)) {
                ret = 0x400;
                break;
            }
'''
    engine = engine[:start] + _insert_once(engine[start:], '            ret = rand();',
                                            irq, 'eos_jp51_init_irq(')
    return eos_h, eos_c, engine


def patch_display(eos_h, eos_c):
    """Observe the opt-in display controller sequence in the BASIC handler."""
    eos_h = _insert_once(eos_h, '#include "hw/eos/eos2000d_jp51.h"',
                         '#include "hw/eos/eos2000d_display.h"\n', 'hw/eos/eos2000d_display.h')
    eos_h = _insert_once(eos_h, '    EosJP51 experimental_jp51;',
                         '    EosDisplayControl experimental_display;\n', 'EosDisplayControl experimental_display;')
    eos_c = _insert_once(eos_c, '    eos_jp51_reset(&s->experimental_jp51);',
                         '    eos_display_reset(&s->experimental_display);\n', 'eos_display_reset(')
    enable = r'''    if (eos_display_selected(eos2000d_options)) {
        eos_state->experimental_display.enabled = true;
        fprintf(stderr, "[EOS2000D] EXPERIMENTAL display control\n");
    }
'''
    eos_c = _insert_once(eos_c, '    eos_init_cpu();', enable, 'eos_display_selected(')
    hook = r'''    uint32_t display_value = value;
    if (eos_display_access(&eos_state->experimental_display, address,
                           type & MODE_WRITE, &display_value)) {
        ret = (type & MODE_WRITE) ? 0 : display_value;
        io_log("BASIC", address, type, value, ret, "experimental display control", 0, 0);
        return ret;
    }
'''
    return eos_h, _insert_once(eos_c, '    /* from C0400000 */', hook, 'eos_display_access(')


def patch_tree(root: Path, check_only: bool = False) -> bool:
    targets = {
        "model_h": root / "hw/eos/model_list.h",
        "model_c": root / "hw/eos/model_list.c",
        "eos_c": root / "hw/eos/eos.c",
        "eos_h": root / "hw/eos/eos.h",
        "engine": root / "hw/eos/engine.c",
    }
    missing = [str(path) for path in targets.values() if not path.is_file()]
    if missing:
        raise PatchError("qemu-eos source files not found: " + ", ".join(missing))

    original = {key: path.read_text(encoding="utf-8") for key, path in targets.items()}
    patched = dict(zip(
        ("model_h", "model_c", "eos_c"),
        patch_texts(original["model_h"], original["model_c"], original["eos_c"]),
    ))

    patched["eos_h"], patched["eos_c"] = patch_flashif_texts(original["eos_h"], patched["eos_c"])
    patched["eos_c"] = patch_storage(patched["eos_c"])
    patched["eos_c"] = patch_reset_window(patched["eos_c"])
    patched["eos_h"], patched["eos_c"], patched["engine"] = patch_jp51(
        patched["eos_h"], patched["eos_c"], original["engine"])
    patched["eos_h"], patched["eos_c"] = patch_display(patched["eos_h"], patched["eos_c"])
    helpers = {root / "hw/eos" / name: Path(__file__).with_name(name).read_text()
               for name in ("eos2000d_flashif.h", "eos2000d_jp51.h", "eos2000d_display.h")}
    changed = (any(original[key] != patched[key] for key in original) or
               any(not path.exists() or path.read_text() != text for path, text in helpers.items()))
    if check_only:
        return changed

    for key, path in targets.items():
        if original[key] != patched[key]:
            path.write_text(patched[key], encoding="utf-8")

    for helper, text in helpers.items():
        if not helper.exists() or helper.read_text() != text:
            helper.write_text(text, encoding="utf-8")
    return changed


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("qemu_root", type=Path)
    parser.add_argument(
        "--check",
        action="store_true",
        help="validate anchors and report whether changes would be needed",
    )
    args = parser.parse_args()

    try:
        changed = patch_tree(args.qemu_root, check_only=args.check)
    except PatchError as exc:
        parser.error(str(exc))

    if args.check:
        print("patch required" if changed else "2000D model already present")
    else:
        print("qemu-eos 2000D model added" if changed else "qemu-eos already patched")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
