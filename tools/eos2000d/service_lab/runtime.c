// SPDX-License-Identifier: GPL-2.0-only
// Minimal little-endian ARM EABI helpers for this fixed freestanding test.
#include <stdint.h>

void __aeabi_memcpy4(unsigned char *dst, const unsigned char *src, unsigned len) {
    while (len--)
        *dst++ = *src++;
}

void __aeabi_memclr(unsigned char *dst, unsigned len) {
    while (len--)
        *dst++ = 0;
}

void __aeabi_memclr4(unsigned char *dst, unsigned len) {
    __aeabi_memclr(dst, len);
}

// The only divmod caller computes (value - min) % positive_step after range checks.
uint64_t __aeabi_idivmod(unsigned n, unsigned d) {
    if (!d || (n | d) >> 31)
        __builtin_trap();
    unsigned q = 0, r = 0;
    for (unsigned i = 32; i--;) {
        r = (r << 1) | ((n >> i) & 1);
        if (r >= d) {
            q |= 1u << i;
            r -= d;
        }
    }
    return ((uint64_t)r << 32) | q;
}

unsigned __aeabi_uidiv(unsigned n, unsigned d) {
    return (unsigned)__aeabi_idivmod(n, d);
}
