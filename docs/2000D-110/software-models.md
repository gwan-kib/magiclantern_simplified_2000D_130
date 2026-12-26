# Rebel T7 1.1.0 · Software-only startup experiments

The separate [ARM service test](allocator-lab.md) exercises Canon allocation
and release with synthetic stills. Under pressure Canon uses the proposed
fixed tail. The service test provides no resident reservation or boot proof.

**A QEMU test now starts on its own, runs the stills checks and hands the
virtual CPU to Canon reset.** The test finishes before Canon takes ownership
of the heap. There is no resident ML program or camera installation. No
physical diagnostic, card image, boot flag, ROM change or firmware export
is part of this workflow.

## What public work establishes

- [ccritix's 2000D.110 build settings](https://github.com/ccritix/magic-lantern/blob/a60ada27204544551ab0523517bcc094d9f85995/platform/2000D.110/Makefile.platform.default)
  propose a 512 KiB tail. [Upstream PR 141](https://github.com/reticulatedpines/magiclantern_simplified/pull/141)
  includes the same proposal and a report of QEMU progress. These are
  leads. The [1.1.0 analysis](rom-analysis.md) rejected a historical
  instruction signature. An address alone grants no ownership.
- [romangarms' port notes](https://github.com/romangarms/t7-magic-lantern/blob/23d50dcb03a362f3e30a57bdb8675100932dd1ef/docs/PORTING_NOTES.md)
  describe the same size on **1.3.0** and a cache-related failure absent
  from QEMU. Its [emulator setup](https://github.com/romangarms/t7-magic-lantern/blob/23d50dcb03a362f3e30a57bdb8675100932dd1ef/qemu/add_2000d.py)
  uses 1300D behavior and 512 MiB of emulated RAM. It cannot independently
  identify the installed T7 flash or the Intercom protocol. No 1.3.0 code,
  constants or executables are imported.
- The [processor readback experiment](startup-frame.md#cpu-control-readback)
  shows why a correct relocated checksum and executed code can coexist with
  unverified physical cache behavior. The procedures below keep the CPU
  model unchanged.

## Flash and controller comparison

The three ID sequences come from the canonical [1.1.0 driver table](flashif.md).
Each experimental device changes only its three identification bytes.
All share the existing minimal status and command model. The alternatives
are permitted only for the early reset window. Full peripheral experiments
still require explicit C2 selection. Without a profile the existing
177-access assertion at Startup.c line 220 remains the control.

| ID | Protocol reference | Initializer | Verified accesses per run | After the two identification cycles |
|---|---|---|---:|---|
| C2 25 39 | [Macronix MX25U25635F](https://www.macronix.com/Lists/Datasheet/Attachments/8663/MX25U25635F%2C%201.8V%2C%20256Mb%2C%20v1.5.pdf) | 2938 | 377 | E9 |
| 20 BB 19 | [N25Q256AX1](https://github.com/qemu/u-boot/blob/master/drivers/mtd/spi/spi-nor-ids.c) | 2B0C | 425 | E9 and a status read |
| 01 02 19 | [S25FL256S family](https://code.googlesource.com/linux/torvalds/linux/+/5a5409d90bd05f87fe5623a749ccfbf3f7c7d400/drivers/mtd/spi-nor/spansion.c) | 2CE4 | 329 | Neither |

Two independent runs per ID reached FileMgr and RscMgr after the guest's
Intercom request, IRQ handlers, completion callback and mask transitions.
All six created 13 tasks and stopped before the first unsupported high pool
allocation. The verifier checks guest-received bytes, initializer, bank
commands, status and native I/O coverage. The same generic Intercom response
works under all three assumptions. These results cannot select a chip, even
in principle. Different parts also share IDs, including the
[MX25U25671G](https://www.macronix.com/Lists/Datasheet/Attachments/9155/MX25U25671G%2C%201.8V%2C%20256Mb%2C%20v1.3.pdf).

## Memory under pressure

[Heap budget analysis](../../tools/eos2000d/heap_budget.py) replays two passive
controls and two [frame](startup-frame.md) runs at four stops each. It reduces
the modeled upper boundary, accounts for the 12-byte end marker, preserves
live allocations in place and excludes free fragments too small for a block
header. The experiment does not change Canon's allocator or predict how it
would respond to less memory.

| Hypothetical reduction | Snapshots with an overlap out of 16 | Minimum free bytes | Smallest observed largest free block in bytes |
|---:|---:|---:|---:|
| 0 | 0 | 1,714,496 | 1,502,648 |
| 128 KiB | 0 | 1,583,424 | 1,371,576 |
| 256 KiB | 0 | 1,452,352 | 1,240,504 |
| 512 KiB | 0 | 1,190,208 | 978,360 |
| 1 MiB | 0 | 665,920 | 454,072 |
| 1.5 MiB | 2 | — | — |
| 2 MiB | 4 | — | — |

**Continuous observation caught an actual conflict.** On six additional
debugger-free starts, the [host plugin](../../tools/eos2000d/lab/observe.c)
saw 8,814–8,822 CPU stores per run overlapping the last 12 bytes of the heap.
The rest of the 512 KiB tail saw zero observed Canon CPU stores up through
the Startup epilogue. Counts include the modeled RAM alias. This method
cannot see DMA, host-side writes, future captures, or a longer workload.
Canon still owns its entire heap. No candidate is accepted for residency.

## Preflight versus resident execution

The QEMU generic loader starts a locally compiled freestanding fixture in
existing emulated RAM. No extra lab memory device is mapped. The linker
limits the full test to 512 KiB, including source, relocated body, scratch,
guards and stack. A short copy fails before the diagnostic. The positive
path uses the ML copy, clear and CRC routines on its own data, checks the
test return and assertion count, restores the CPU registers and transfers
to the original emulated reset vector. It has no execution path back into
the fixture. The space expires at reset. The original
[debugger-assisted test](diagnostic.md) separately covers a call during
Canon startup. These two tests cannot be combined into proof that Canon
loaded a persistent module.

| Fixture | Relocated bytes | Zero-initialized bytes | Observed stack span | Assertions |
|---|---:|---:|---:|---:|
| Minimal | 212 | 1,024 | 76 | CRC and transfer checks |
| Stills target | 17,552 | 3,436 | 388 | 68 |
| Feature suite | 30,184 | 3,440 | 5,828 | 232 |

Sizes are from the GCC 14.2.1 fixture build. The stack span measures
changed bytes from the top and cannot establish worst-case depth. The
linked photography programs use substitute services. These are measured
fixture sizes, not a budget for all of ML, photo buffers or a working GUI.

The unattended runner starts QEMU without GDB or a paused CPU. QMP only
negotiates and quits. Translation order alone is weak evidence. With
the plugin, execution callbacks require nine actual CPU milestones or
three on rejection. Two runs per positive case each checked six reads,
sixteen writes and the complete four-directory FAT16 layout on a new
virtual disk. Both negative runs stopped in the rejection loop, leaving
blank images. The separate observed runner verifies register state, the
relocated image, guards and independently calculated CRC at reset, plus
the scheduler trace on the minimal pair. Those runs recorded 50,477 and
57,101 task events. Each verified 74 creations, 73 dispatches, 64 monitored
entries, three queue waits and 32 timer interrupts after Startup returned.
The largest remaining gap is
an independently justified 1.1.0 resident loader and memory contract.

## Reproduction in Bash

Use the same ROM1-only archive and private environment as
[the previous tests](diagnostic.md#reproduction). Rebuild the pinned
qemu-eos source with the latest patcher and plugins enabled. Set QEMU_SRC
to that source directory and STILLS to the companion checkout with tree
`3c080acc6d5be6cc09c3ca130337ecacd0890b33`. Omit the stills option for
minimal tests alone. Keep all output directories new and outside Git.

```bash
set -eu
umask 077
work=$(mktemp -d "$PRIVATE/id.XXXXXXXX")
mkdir -p "$work/2000D/110"
ln -s "$(realpath "$WORKDIR/2000D/110/ROM1.BIN")" "$work/2000D/110/ROM1.BIN"
python3 -m tools.eos2000d.qemu_workdir "$work" --create-disks --sd-only --firmware 110
for id in c22539 20bb19 010219
do
  python3 -m tools.eos2000d.qemu_probe "$work" --binary "$QEMU" \
    --log-dir "$PRIVATE/ids/$id" --sd-only --reset-window --flashif-trace \
    --repeat 2 --timeout 55 --task-trace --flash-id "$id" --sample-interval 5
  python3 -m tools.eos2000d.qemu_reset_report "$PRIVATE/ids/$id"
done
python3 -m tools.eos2000d.unattended "$WORKDIR" --binary "$QEMU" \
  --output "$PRIVATE/unattended" --qemu-source "$QEMU_SRC" \
  --experimental-c22539 --stills "$STILLS"
python3 -m tools.eos2000d.poweron "$WORKDIR" --binary "$QEMU" \
  --output "$PRIVATE/observed" --experimental-c22539 --stills "$STILLS"
```

After the [paired frame runs and independent digest](startup-frame.md#reproduce-privately),
run the counterfactual budget.

```bash
python3 -m tools.eos2000d.heap_budget "$PRIVATE/ownership" --digest "$FRAME_SHA"
```

Keep KI-019 and #41 open for independent identification and controller
evidence. For #44 prove actual allocator ownership and target cache
semantics. For #45 demonstrate Canon → diagnostic → continued Canon
operation through the verified target path. No hardware test is part of
this work. Codex authored these experiments and this report.
