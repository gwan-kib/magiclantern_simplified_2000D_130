/* SPDX-License-Identifier: GPL-2.0-or-later
 * Optional 110 experiment. Mirror only the observed BASIC control handshake.
 * No timing, panel, framebuffer or physical clock behavior is established.
 */
#ifndef EOS2000D_DISPLAY_H
#define EOS2000D_DISPLAY_H
#include <stdint.h>
#include <stdbool.h>

typedef struct {
    bool enabled;
    uint32_t control;
    bool program_a, program_b;
} EosDisplayControl;

static inline void eos_display_reset(EosDisplayControl *s)
{
    *s = (EosDisplayControl){ .enabled = s->enabled };
}

static inline bool eos_display_access(EosDisplayControl *s, uint32_t address,
                                     bool write, uint32_t *value)
{
    if (!s->enabled) return false;
    switch (address) {
    case 0xc04000b4:
        if (write) {
            s->control = *value;
            if (!(*value & 12)) s->program_a = s->program_b = false;
        } else {
            *value = s->control;
        }
        return true;
    case 0xc04000c0:
        if (write && !(s->control & 12)) {
            s->program_a = (*value != 0);
            s->program_b = false;
        }
        return false;
    case 0xc04000c4:
        if (write && !(s->control & 12))
            s->program_b = s->program_a && *value != 0;
        return false;
    case 0xc04000a4:
        if (write || !s->program_a || !s->program_b || !(s->control & 12)) return false;
        /* Preserve the pinned low two ready bits after the reset handshake.
         * Only acknowledge the two additional channels Canon requested. */
        *value = s->control & 15;
        return true;
    default:
        return false;
    }
}
#endif
