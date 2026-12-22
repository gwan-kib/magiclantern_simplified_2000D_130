# Rebel T7 · firmware 1.1.0 · startup from the ROM1 vector block

**QEMU + Experiment.** The normal profile still fails at reset. The optional
mapping below lets Canon initialize its own request line and enter the file,
capture and controller tasks. This is an offline Canon experiment. No Magic
Lantern loader, installation, visible UI or photo capture has been demonstrated.
The physical chip, mapping and peripheral behavior remain unverified.
Keep KI-019, #41, #44 and #45 open.

A [subsequent experiment](diagnostic.md) adds an isolated ARM diagnostic
to this baseline and checks the return to Canon. The Canon-only runs and
their original limitations below remain the controls.

## What was reproduced

ROM1 was rehashed against [the manifest](rom-manifest.json). Only the
33,554,432-byte 1.1.0 image with SHA-256
`7c17f49c5521ffe2fa140371a1bcb6353874b94d5c2669982b86f35e639c1a12`
was used. The invalid ROM0 stayed excluded. Raw output, ROM, disassembly and
register dumps stay private. The [pinned build](qemu.md) uses qemu-eos
`4b667a1d3c08ab7a55835d15ddbd884fa754946d`.

Each of the four older controls was run twice with an empty emulated CF
backend and twice with SD alone. Reset reached the filler at FFFF0004.
Direct main entry completed the nine startup stops and full 315,804-byte
copy before the high-vector failure. Low vectors reached Startup.c line 220
after 153 FlashIF accesses. Adding the hypothetical C2/25/39 reached 353.
The longer direct-entry controls with each storage configuration still
entered ten tasks, with timers but no MREQ or SIO3 interrupts in 120 seconds.
The optional CF correction also has firmware-free 50D identification, DMA,
reset and interrupt regression tests. See [KI-012](qemu.md#sd-only-operation-for-firmware-110-ki-012).

The following private pairs add one hypothesis at a time. Every row checks
the 64 KiB reset window, the copied GPIO routine, the nine main-entry stops,
the full bootstrap copy and exact debugger/device FlashIF equality.

| Reset-window experiment | FlashIF accesses per run | Paired result |
|---|---:|---|
| No chip assumption | 177 | Startup.c line 220. The extra 24 accesses precede main entry. |
| Add C2/25/39 | 377 | Intercom callback, FileMgr and RscMgr, then stop before the first high allocation. |
| Add provisional RAM backing | 377 | ShootCapture encounters the JP51 error path and KerSem.c line 314. |
| Add JP51 initialization, 120 seconds | 377 | 53 and 41 task creations, 42 and 36 observed entries, MainCtrl and subsequent timer interrupts. |
| JP51 with the default display registers, up to 290 seconds | 377 | Both hit the unsatisfied display poll with 65 creations and 56 entry observations. |
| Add display control, 295 seconds | 377 | Both had 71 creations, 61 observed entries, all six Startup dispatches and a return from Startup. |

Task counts depend on wall time, host scheduling and instrumented entry
points. They do not count user-facing features. The 120-second pair recorded
44 and 34 MREQ interrupts, 196 and 160 SIO3 interrupts and 3,680 and 3,860
timer events. Both reached the next Startup dispatch at 31130.

## Reproduce privately in Bash

Use a fresh work directory with only the canonical `2000D/110/ROM1.BIN` and a
new virtual SD image. Set `QEMU` to the absolute path of the rebuilt binary,
`WORKDIR` to the private work directory and `PRIVATE` to a new external output
directory. Both directories must be outside Git. No physical disk is needed.
From the repository root, use a separate output directory for every pair.

```bash
set -eu
umask 077
: "${QEMU:?}" "${WORKDIR:?}" "${PRIVATE:?}"
python3 -m tools.eos2000d.qemu_workdir "$WORKDIR" --firmware 110 --create-disks --sd-only
run_reset_pair() {
    local name="$1"
    shift
    python3 -m tools.eos2000d.qemu_probe "$WORKDIR" --binary "$QEMU" \
        --log-dir "$PRIVATE/$name" --sd-only --reset-window --flashif-trace --repeat 2 "$@"
    python3 -m tools.eos2000d.qemu_reset_report "$PRIVATE/$name"
}
trace=(--flash-id c22539 --task-trace --sample-interval 5)
run_reset_pair reset --timeout 15
run_reset_pair intercom "${trace[@]}" --timeout 60
run_reset_pair pools "${trace[@]}" --ram-layout --timeout 90
run_reset_pair jpeg "${trace[@]}" --ram-layout --jp51-init --timeout 120
run_reset_pair display_baseline "${trace[@]}" --ram-layout --jp51-init --timeout 290
run_reset_pair display_control "${trace[@]}" --ram-layout --jp51-init --display-control --timeout 295
```

The probe stops on assertions, high-vector errors, unbacked pool access
and the unsupported display poll. Use a fresh pair if the time budget did
not reach the intended stop. A report accepts only the documented experiment
outcome for both repetitions. Confirm the outcome name. A bounded run with
continued scheduling alone cannot demonstrate a working display.

## Why the request line changes (#41, KI-020)

1. ROM1 offset 10000 contains an ARM vector block referring to FFFF0040 and
   FFFF06D0. The explicit `reset-window=rom1` alias maps those 64 KiB read-only
   at FFFF0000 after checking the loaded ROM digest. It is incompatible with
   direct main entry, forced low vectors and qtest. The default stays unchanged.
2. Observed PCs in order were FFFF0000, FFFF0040, FFFF017C, 00100000, 00100028,
   001028DC, 0010297C, 00102980, 0010002C and then FE0C0000. The first 0x2980
   relocated bytes at 00100000 matched file offset 110CC. The validator binds
   both hashes and the later full RAM copy to the original image.
3. The relocated code at 0010297C writes 0093D800 to C022D0C4. The later
   FE121EC8 write of 0083DC00 produces the falling edge of bit 00100000.
   Logical port 6 resolves through the ROM output table at FE87B068 and
   input table at FE87B204. No latch value was preloaded by the patch.
4. The guest's first request reaches the existing upstream MPU model via
   FE298370 and FE2983F4. The validator requires the SIO3 writes and reads,
   callback FE0C3A10 returning to FE10BFD8 with argument 2, and mask
   transitions 20000002 → 20000000 → 0. Startup dispatches 31118 and 31124.
   No reply, interrupt or completion was manually inserted. The generic
   emulator responses still need independent T7 protocol corroboration.

## What the memory measurements exclude (#44)

The allocator at FE127444 received 002D0000 and 00D00000. FE127384 received
the same start and size 00A30000. FE0C1B80 returned zero. The pointer at
35858, initial block at start + 58, free size and sentinel at end − 12 agree.
**Reject the historical unreserved address 00C80000.** It lies inside this
active Canon heap. No free region has been proved safe throughout startup.

The new report checks observed creation descriptors, saved SP at stack top
minus 64, entry SP at top minus 16, R0 and LR 4200. It treats stacks as live
until an observed return to 4200 and a switch away at 1D28. A retired task
resuming, overlapping live stacks or a mismatched entry fails the check.
These are observations for this image, insufficient to select a full ABI.

At FE174BC8, six lists based at 5C09C contain twelve resource descriptors.
The [validator](../../tools/eos2000d/qemu_reset_report.py) checks each address,
size and tag. FE2B9CF8 requests 55400000 with size 02A00000, outside the
provisional 256 MiB alias. LV_WORK at FE183A28 and FE0D59FC uses
5FFE0000 + 1FF80 = 5FFFFF80. Subtracting the 40000000 alias and rounding
to a page motivates the explicit 512 MiB backing. This sizes a guest address
range only. Installed RAM and free space are separate questions.

## Peripheral limits

With the high pools backed, FE29F248 requests a JP51 reset. Upstream returns
zero, leading through FE29F280 and FE423DF8 to FE423E00 waiting on the zero
semaphore at 3F054. Both runs assert at KerSem.c line 314. The independent
`--jp51-init` option requires two programmed buffers, mode 7 and a reset.
Bit 24 is tested by the T7 at FE29F26C and occurs in the pinned 1300D model.
After the observed 600 configuration and start command, the existing device
IRQ uses the initialization source 400, handled at FE29F18C and FE29F290.
This models initialization only. No encoding or file output is implemented.

The display experiment is independent of JP51 status. The control path at
FE2AA918 clears bits 2 and 3 of C04000B4, programs C04000C0 and C04000C4,
then enables both bits. At FE2AA940 it waits for them in C04000A4. Pinned
qemu-eos always returns 3 for a different model. The optional
`--display-control` retains the guest's earlier B4 value 3, tracks both
programming writes and reports the enabled low four bits. All other models
and default runs retain upstream behavior. This is a register handshake
hypothesis. There is no claim about panel timing or pixels.

## End of the measured startup sequence

Both display-control runs executed six dispatches with arguments 3110C,
31118, 31124, 31130, 3113C and 31148. DisplayMgr, GuiMainTask and ImgPlayDrv
reached the message receive service at 75D0 from FE2C13F0, FE0CC520 and
FE27D9DC respectively (return addresses). The final Startup debug
call at FE0D3D84 entered FE11F3C8 with LR FE0D3D88, R0 = 0, R1 = 5 and
R2 = FE0D3EFC in both traces. The exact ROM contains a terminated format
string there. The observer requires these arguments before accepting the
return to 4200 with LR FE0D3D98 and the subsequent switch at 1D28. Each run delivered further
timer interrupts after that transition, 689 in one and 3,949 in the other.
The checker requires evidence of these transitions. It rejects a timeout
alone, a substituted second trace, an unexpected assertion or a mismatch
between the requested experiment and its machine selector.

These observations establish that Canon reached its own task queues on a
blank virtual SD image. They give no evidence of a rendered menu, successful
Canon image save, safe overlay buffer, working button input or a loaded ML
module. The experiment never patches the guest to obtain the milestone.

## Virtual SD directory creation and remount

The [private storage check](../../tools/eos2000d/qemu_card_probe.py) uses
two fresh 64 MiB FAT16 fixtures. It creates only temporary regular files
using exclusive creation. It has no option for a device or an existing image.
Each fixture has a single inactive data partition at sector 2048, no boot
program, no photo data, no ML files and an empty root. A second emulator
process reopens the same fixture for each trial. Neither trial uses the
physical card or anything from it.

**Bash, repository root** — use the same private variables as above and a
new output path. This explicitly opts into the hypothetical flash ID and
the experimental reset, RAM, JPEG initialization and display behavior.

```bash
python3 -m tools.eos2000d.qemu_card_probe "$WORKDIR" --binary "$QEMU" \
  --output "$PRIVATE/volume-check" --experimental-c22539
```

| Stage | CMD18 read requests | CMD25 write requests | Verified in both trials |
|---|---:|---:|---|
| Empty FAT16 filesystem | 6 | 16 | DCIM, MISC, DCIM/100CANON and DCIM/EOSMISC, including their parent links and matching FATs |
| Reopen the same image | 10 | 0 | Directory sectors reread, entire image unchanged |

The command decoder follows `sdio_send_command` in the pinned qemu-eos source.
These counts measure multi-block requests, not the number of sectors. The
checker compares the ordered request addresses, both allocation tables,
directory entries, partition and volume headers, and unused space. It checks
377 FlashIF accesses, the canonical startup copy, GUI and image playback
entry and the Startup epilogue at FE0D3D98 in each process. The longer
scheduler trace above separately establishes return and later timers.
The firmware-free tests reject a changed FAT, incorrect parent, unexpected
data, missing command half and new writes on remount.

This qualifies creation and reuse of the camera directory tree on the
two virtual fixtures. It leaves still-image capture, file contents, power
loss, large cards, exFAT and physical media untested.

## What remains

Qualify the T7-specific peripherals, buffers, input events and still-photo
path separately. Establish a conflict-free reservation, loader/return path,
cache behavior and minimal interface evidence before #45. Its acceptance
test still requires repeated Canon → ML diagnostic → Canon execution and a
failing negative control. No physical installer or hardware test follows
from this report. Firmware 1.3.0 is a separate target.

Codex authored the patch, tests and this record. Independent review remains
pending. No camera, card, boot flag, Canon instruction or active platform
constant was changed.
