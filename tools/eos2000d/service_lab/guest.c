// SPDX-License-Identifier: GPL-2.0-only
// Emulator-only service exercise. No startup, camera entry or device addresses.
#include "adapter.h"
#include "crc32.h"

enum { WORK = 512 * 1024, GUARD = 900, SAMPLE = 64 + 56 };
struct services {
    void *pool;
    void *(*try_alloc)(void *, unsigned);
    void *(*alloc)(unsigned);
    void (*zero)(void *, unsigned);
    void (*release)(void *);
    unsigned pressure, length, checksum, retry;
    unsigned char sample[SAMPLE];
};

struct scratch {
    unsigned char copy[SAMPLE], y[32], out[32];
    uint16_t raw[32];
    struct stats hist;
};

struct state { int begins, shots, restores; bool fail; };

static bool begin(void *arg, uint32_t id, int count) {
    struct state *s = arg;
    s->begins++;
    return id == 1 && count == 2;
}

static bool expose(void *arg, const Shot *shot) {
    struct state *s = arg;
    s->shots++;
    return shot->index == 0;
}

static bool restore(void *arg, enum status why) {
    struct state *s = arg;
    s->restores++;
    return !s->fail && why == CANCELLED;
}

static bool rollback(void) {
    Settings cfg;
    defaults(&cfg);
    cfg.v[PROGRAM] = INTERVAL;
    cfg.v[COUNT] = 2;
    Sequence seq = {0};
    Inputs in = {.mode = LIVE, .ready = true, .memory_kib = 512, .storage_frames = 2};
    struct state s = {0};
    Driver driver = {&s, begin, NULL, expose, restore};
    if (start(&seq, &cfg, &in, driver, 1, 0) != NO_BACKEND || s.begins)
        return false;
    in.can_capture = true; // only the local mock above
    if (start(&seq, &cfg, &in, driver, 1, 0) != OK || tick(&seq, &in, NULL, 0) != OK ||
        stop(&seq, CANCELLED) != CANCELLED || stop(&seq, CANCELLED) != CANCELLED ||
        seq.running || s.shots != 1 || s.restores != 1)
        return false;
    s.fail = true;
    return start(&seq, &cfg, &in, driver, 1, 0) == OK &&
           tick(&seq, &in, NULL, 0) == OK && tick(&seq, &in, NULL, 5000) == RESTORE_ERROR &&
           seq.cause == IO_ERROR && !seq.running &&
           start(&seq, &cfg, &in, driver, 1, 0) == RESTORE_ERROR &&
           s.begins == 2 && s.shots == 3 && s.restores == 2;
}

static bool images(struct scratch *w) {
    Settings cfg;
    defaults(&cfg);
    cfg.v[PEAK] = 48;
    cfg.v[HIST] = cfg.v[CLIP] = 1;
    Frame uyvy = {w->copy, 64, 8, 4, 16}, luma = {w->y, 32, 8, 4, 8};
    Canvas out = {w->out, 32, 8, 4};
    if (!t7_uyvy(uyvy, w->y, sizeof w->y) || preview(&cfg, LIVE, luma, out) != OK ||
        w->out[10] != GREEN || w->out[0] != CLEAR)
        return false;
    Frame packed = {w->copy + 64, 56, 8, 4, 14}, frame;
    const uint8_t cfa[4] = {0, 1, 1, 2};
    if (!t7_raw14(packed, w->raw, sizeof w->raw, 1, &frame) ||
        review(&cfg, REVIEW, frame, 64, 16000, cfa, out, &w->hist) != OK)
        return false;
    return w->hist.total == 32 && w->hist.under[0] == 1 && w->hist.over[2] == 1 &&
           w->hist.bins[0][0] == 1 && w->hist.bins[2][63] == 1 &&
           w->out[0] == BLUE && w->out[31] == RED && rollback();
}

__attribute__((noinline)) unsigned exercise(const struct services *svc) {
    void *pressure = NULL;
    if (svc->pressure) {
        pressure = svc->try_alloc(svc->pool, svc->pressure);
        if (!pressure)
            return 90;
    }
    struct scratch *w = svc->try_alloc(svc->pool, WORK);
    if (!w) {
        if (pressure)
            svc->release(pressure);
        return 1;
    }
    volatile unsigned char *guard = svc->alloc(GUARD);
    for (unsigned i = 0; i < GUARD; ++i)
        guard[i] = 0x5a;
    svc->zero(w, sizeof *w);
    unsigned result = 2;
    for (unsigned i = 0; i < sizeof *w; ++i)
        if (((volatile unsigned char *)w)[i])
            result = 91;
    if (result == 2 && svc->length <= SAMPLE) {
        for (unsigned i = 0; i < svc->length; ++i)
            w->copy[i] = svc->sample[i];
        crc32_init();
        if (svc->length == SAMPLE && ~crc32(w->copy, SAMPLE, CRC32_DEFAULT_SEED) == svc->checksum)
            result = images(w) ? 0 : 92;
    }
    svc->release(w);
    for (unsigned i = 0; i < GUARD; ++i)
        if (guard[i] != 0x5a)
            result = 93;
    svc->release((void *)guard);
    if (pressure)
        svc->release(pressure);
    return result;
}

extern void ml_loader(void);
extern volatile uint32_t mailbox[];

__attribute__((section(".entry"))) unsigned service_start(const struct services *svc) {
    ml_loader();
    // CRC after the initial heap pointer replaces its startup value.
    if (mailbox[0] != 2 || mailbox[1] != 0xc6cf865d || mailbox[2] || mailbox[3])
        return 94;
    unsigned status = exercise(svc);
    if (!svc->retry)
        return status;
    if (status != 2)
        return 95;
    // A fresh valid sample must work in the same guest after a corrupt one.
    return exercise(svc + 1);
}
