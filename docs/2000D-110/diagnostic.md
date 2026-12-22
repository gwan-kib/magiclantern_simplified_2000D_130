# Rebel T7 firmware 1.1.0 · isolated ARM diagnostic

See [later software experiments](software-models.md) for the three flash profiles,
heap write observations and debugger-free preflight. This page describes
the earlier baseline.

**QEMU + Experiment.** Canon ran through startup after an ARM diagnostic
executed on the same emulated processor. A debugger supplied the call and
QEMU supplied a separate memory region. This establishes an offline test
for the diagnostic and its return. The camera still lacks a verified way
to launch or reserve memory for Magic Lantern. No camera install is available.

For the later `--startup-frame` variant, heap controls and newer stills
suite, see [startup memory tests](startup-frame.md). The measurements
below describe the original isolated variant.

## What ran

The [runner](../../tools/eos2000d/qemu_lab.py) builds a temporary image
from [the fixture](../../tools/eos2000d/lab) and the repository's ML sources.
It takes the unchanged freestanding functions `blob_memcpy` and `zero_bss`
from `src/arm-mcr.h` and `src/boot.h` and compiles `src/crc32.c`. The entry,
relocation checks, mailbox and return are test code. This does not boot the
full ML core, install a module, use a Canon service, or test the camera cache.

The private image is the [manifest's ROM1](rom-manifest.json) for K432,
model ID 0x432, firmware 1.1.0. Its size is 33,554,432 bytes and SHA-256 is
`7c17f49c5521ffe2fa140371a1bcb6353874b94d5c2669982b86f35e639c1a12`.
The harness checks this before running, validates each new work directory
and checks the source again at the end. The emulator checks its own backing
bytes. ROM0 is excluded. A different model, image, incomplete selector,
missing device, incorrect CPU state or changed copy fails the experiment.

1. Start with [the reset-window experiment](reset-window.md). Its C2/25/39
   identity, RAM size, display control and JP51 behavior remain assumptions.
   QEMU starts from reset. The test image has no CPU start option.
2. Verify the reset mapping, GPIO copy and the complete 315,804-byte RAM
   copy at the [cstart stop](startup-map.md), FE0C3A38. Its SHA-256 is
   `9c57fd4e542d72f3e96a6c5641e91d85f3edb9f1364dbba1049118c587d179e2`.
   Require ARM supervisor state with interrupts already masked and SP 1000.
3. Require the QEMU memory map to show a single dedicated 1 MiB RAM device
   at 70000000 through 700FFFFF. This range was absent in the control.
   Bounds and marker checks separate the mailbox, source, relocated body,
   BSS and test stack. The hardware capacity of this range is unknown.
4. The debugger changes the emulated PC once. The ARM entry preserves the
   interrupted registers and uses its own stack. The loader copies the
   body, compares every word and clears its BSS. Hardware breakpoints check
   the executed stages, the full destination and the initially nonzero BSS.
   The diagnostic computes CRC32 over the Canon copy and reports 6B98C421.
   The host independently computes the same CRC using zlib.
5. The ARM return instruction reaches the original breakpoint. Check the
   complete debugger register packet, unchanged bytes in [0, 84D24), source
   image apart from the saved stack pointer, and all guard ranges. No ROM
   instructions, task hooks, registers of a peripheral or boot flags are patched.
6. Continue Canon. The extended run requires the recorded Intercom exchange,
   task dispatch, image and display initialization, queue waits, all six
   Startup dispatches, return to 4200, switch away at 1D28 and 32 subsequent
   IRQ 9 events. The time limit alone cannot pass. The two runs must have
   distinct timestamps and the same diagnostic digest.

## Results

| Case | Observations |
|---|---|
| Control without the device | Canon reaches the GUI and playback entries and the Startup epilogue. |
| Deliberately short copy | Withhold the final word. The guest rejects the copy before clearing BSS or entering the diagnostic. The entire virtual disk stays unchanged. |
| Minimal image, two extended runs | Each restored the original context, created 74 task records, observed 73 dispatcher loads and hit 64 monitored task entries. DisplayMgr, GuiMainTask and ImgPlayDrv reached queue receive. Timers continued after Startup returned. |
| Optional stills target, two runs | Each executed 68 checks against the target sources linked with four service substitutes. |
| Optional stills feature tests, two runs | Each executed 224 assertions using simulated inputs and services. |

The two extended traces recorded 42,444 and 43,113 task events. Each
contained 55 MREQ and 231 SIO3 interrupts. IRQ 9 occurred 4,499 and
4,596 times overall. The limit of 32 applies after Startup switched out.
The counts can change with host scheduling.

Each successful run checks 377 FlashIF accesses against native logs and
validates the observed resource lists and heap. Canon made six read and
sixteen write requests to initialize a new FAT16 fixture. The complete
directory and allocation layout is checked. No card image is accepted as
input. Task counts describe one workload and the monitored addresses only.
No physical buttons, screen pixels, review buffer, lens motor, shutter
release or captured photo were verified. The additional stills cases
exercise application logic before Canon resumes. They do not attach that
logic to the running Canon tasks.

The dedicated [task checks](task-structure.md#initial-context-and-dispatch)
bind the task IDs and stored pointers to observed memory, creation descriptors,
stack bounds and dispatch loads. The diagnostic itself needs no task layout,
task attributes, imported Canon function, GUI, LED, file or property API.

## Reproduction

Use Bash from the port root with the [pinned emulator build](qemu.md)
rebuilt using this revision's patcher. The recorded base was qemu-eos
`4b667a1d3c08ab7a55835d15ddbd884fa754946d`. The local test used GNU Arm
Embedded GCC 14.2.1, binutils and newlib. The source checkout is required.
Keep logs in a new private directory outside Git. Set WORKDIR to the private
ROM1-only archive, QEMU to the rebuilt executable and PRIVATE to the parent
of the new output directory. The runner saves the commands, input hashes,
compiler, revision, binary digest and local evidence there. Keep all raw
results private.

```bash
python3 -m tools.eos2000d.qemu_lab "$WORKDIR" --binary "$QEMU" \
  --output "$PRIVATE/diagnostic" --experimental-c22539 --trace
```

The default short pair stops at the Startup epilogue and checks the early
IRQ, dispatch, callback, queues and file system. Add `--trace` as shown for
the full return and scheduler check, bounded at 360 seconds per extended run.
To include the separate photography checks, also pass `--stills "$STILLS"`
with STILLS pointing to a checkout of the companion tree
`66cda17ec52a5d44db35865c3ad429366cc26ed1`. The runner also accepts the [newer pinned tree](startup-frame.md).
Each run reads only the selected Git objects. The optional code is never distributed with this port.

| Local test image | SHA-256 |
|---|---|
| Minimal | `c60d6aa2bdb070c16a5c99fde748b0e4e2d46bf8231d222cc3a37d96513f0f50` |
| Short copy | `3a2ded81163e0319f5b589bad08373bbd1848adbab036ab76ba5f0efef7c9774` |
| Target checks | `c3331568e9a067ae800d5f86d18212f2603379a550f2992010aadcf3ee27bcb2` |
| Feature checks | `4f25945f84eca0e901eab5afa067bf42c74074f5fb26e04ab255a7492ff11e9f` |

The ROM-free tests require the ARM compiler and Python Unicorn bindings.

```bash
python3 -m unittest tools.eos2000d.test_qemu_lab
```

They execute the normal and damaged images on synthetic read-only data,
compare layout candidates and exercise fail-closed validation. They cannot
replace the private paired runs.

## Remaining work

- [#44](https://github.com/gwan-kib/magiclantern_simplified_2000D_130/issues/44)
  needs a demonstrated memory reservation with no competing Canon owner
  through all relevant lifetimes, plus a justified loader and cache handoff.
  The old 00C80000 candidate overlaps Canon's heap. Neither the synthetic
  region nor an unobserved gap establishes a camera reservation.
- [#45](https://github.com/gwan-kib/magiclantern_simplified_2000D_130/issues/45)
  retains the target-loader requirement. Repeat the measured continuation
  and negative control when the verified target path replaces the debugger
  call. The diagnostic regression is available now.
- KI-019 still needs independent flash identification and #41 needs
  T7-specific protocol evidence. Physical testing, installation and
  recovery require their own review. Firmware 1.3.0 stays separate.

Codex authored this experiment and evidence record. Independent review is pending.
