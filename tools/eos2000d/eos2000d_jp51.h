/* SPDX-License-Identifier: GPL-2.0-or-later
 * QEMU-only model of JP51 mode 7 initialization. See docs/2000D-110/reset-window.md.
 * No firmware execution, image processing, DMA or IRQ injection.
 */
#ifndef EOS2000D_JP51_H
#define EOS2000D_JP51_H
#include <stdint.h>
#include <stdbool.h>

typedef struct {
    bool enabled;
    uint32_t firm, ext_stream, mode;
    bool reset_complete, configured, init_started;
} EosJP51;

static inline void eos_jp51_reset(EosJP51 *s)
{
    *s = (EosJP51){ .enabled = s->enabled };
}

static inline void eos_jp51_write(EosJP51 *s, uint32_t address, uint32_t value)
{
    if (!s->enabled) return;
    switch (address) {
    case 0xc0e00928: s->firm = value; break;
    case 0xc0e0092c: s->ext_stream = value; break;
    case 0xc0e00004: s->mode = value; break;
    case 0xc0e00040:
        s->configured = s->reset_complete && value == 0x600;
        s->init_started = false;
        return;
    case 0xc0e00000:
        s->init_started = s->configured && value == 1;
        s->configured = false;
        /* Canon requests reset, polls bit 31, then tests bit 24.
         * Keep unrelated operations on the pinned core's existing path. */
        s->reset_complete = value == 0x80000000 && s->mode == 7 &&
            s->firm && s->firm < 0x20000000 &&
            s->ext_stream && s->ext_stream < 0x20000000;
        return;
    default:
        return;
    }
    s->reset_complete = s->configured = s->init_started = false;
}

static inline uint32_t eos_jp51_status(const EosJP51 *s, uint32_t upstream)
{
    return s->enabled && s->reset_complete ? (1u << 24) : upstream;
}
/* Upstream raises the existing JP51 interrupt on a start command. Report
 * the initialization source only for that command. The pinned 1300D model
 * reports this bit for every access. Other 110 operations stay unmodeled. */
static inline bool eos_jp51_init_irq(const EosJP51 *s)
{
    return s->enabled && s->init_started;
}
#endif
