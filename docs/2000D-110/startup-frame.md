# 2000D.110 startup memory tests

See [later software experiments](software-models.md) for the three flash profiles,
heap write observations and debugger-free preflight. This page describes
the earlier baseline.

**QEMU + Experiment, firmware 1.1.0 only.** The diagnostic can borrow data
space for one call under the observed emulator conditions. Canon reuses
the stack immediately. The proposed resident address `00C80000` is on
Canon's free list and can be allocated at any time. Neither location
qualifies as persistent ML storage. No camera image is produced.

## One diagnostic call

The [isolated diagnostic](diagnostic.md) remains the default. The optional
`--startup-frame` mode moves only the CRC table and a temporary stack into
emulated Canon RAM. Executable code, saved context, source and mailbox
stay in the dedicated test device at `70000000`. The debugger supplies
one call. The ROM, its code copy and the machine's reset path are unchanged.

Addresses are hexadecimal and intervals exclude their upper endpoints.
The canonical [ROM1](rom-manifest.json) startup code at FE0C0608–FE0C061C
sets IRQ and supervisor stack pointers to 1000. FE0C0620–FE0C0634 fills
[688, 1000) with EE. At FE0C3A38 the host checks the entire 2,424-byte
pattern, ARM supervisor state, masked interrupts, SP and the full 315,804-byte
copy. The ARM fixture repeats the stack, mode and pattern checks before
writing any low data.

| Interval | Check |
|---|---|
| [688, 700) and [B00, C00) | Both guards must retain their pattern. |
| [700, B00) | ML clears 1,024 bytes. The host checks all 256 CRC table entries against an independent calculation. |
| [C00, 1000) | Temporary call stack. Check alignment, SP and actual changes in this band. |

With GCC 14.2.1 the two initial extended runs saw SP FF8 at diagnostic entry
and FF0 at completion. The lowest changed word observed at completion was
FEC. These samples cannot bound peak stack use. Only this variant disables
sibling-call optimization to keep the frame observable.

The checksum was `6B98C421`. ARM restores the two borrowed ranges. Before
resuming Canon, the harness compares every byte in [0, 84D24) and the whole
debugger register packet to the pre-call values. At FE0C3A6C, SP is F80,
R0 is F84 and R1 is 78. Canon has saved LR 00100100 at FFC and the rest
of the band still contains EE. Two additional controls run without the
device or the call. The runner compares their initial stack, reuse and
first heap snapshot against the corresponding diagnostic runs.

## Who owns the heap?

The [read-only walker](../../tools/eos2000d/heap_lifetime.py) follows the
initialization seen at FE127384–FE127440. Slot 35858 points to 2D0000.
Offsets 1C and 20 give total and remaining bytes. Heads at base and base+C
anchor the allocated and free rings. Each record contains previous, next
and size words. Ignore bit zero for length only. The last free-list node
at CFFFF4 has marker 1.

Each stop checks alignment, bounds, cycles, both directions of each link,
the sentinel, the free total and exact coverage of [2D0058, CFFFF4) with no
holes or overlap. Traversal stops at 16,384 nodes. Only metadata is read.
The table shows the first pair with full scheduler tracing. Timing and
later allocations vary, so the tests require structural consistency
instead of pinning incidental counts.

| Stop | Allocated blocks | Free blocks | Free bytes | 00C80000 |
|---|---:|---:|---:|---|
| FE0C1B80 | 0 | 1 | 10,682,268 | Canon free list |
| FE174BC8 | 976 | 37 | 5,690,380 | Canon free list |
| FE2AA948 | 2,877 | 273 / 274 | 2,298,548 | Canon free list |
| FE0D3D98 | 3,840 | 371 / 372 | 1,714,508 | Canon free list |

Both passive runs also found the candidate on the free list at all four
stops. Snapshots cannot prove uninterrupted ownership between stops.
The conflict report excludes the whole heap, low startup data and code,
relocated reset code, observed task records and stacks, twelve resource
pools and the LV_WORK interval. It folds the 40000000 alias only within
the experimental 512 MiB model. Even an empty conflict list leaves
`reserved_for_ml` false.

## CPU control readback

Two separate reset-window runs omitted the lab device, experimental flash
identity and downstream peripheral options. Each passed 177 FlashIF
checks and reproduced the Startup.c line 220 assertion at 3CBC.
The [paired verifier](../../tools/eos2000d/qemu_reset_report.py) checks
nine extra breakpoint observations in execution order.

| PC | R0 | Interpretation |
|---|---|---|
| FFFF0B30 | 00002078 | Initial read |
| FFFF0B50 | C000307D | Write requested |
| FFFF00D0 | C000307C | Next read, bit zero clear |
| FFFF00D4 | C004307C | Write requested |
| FFFF00E4 | C004307C | Read |
| FFFF00E8 | C005307C | Write requested |
| FFFF0114 | C005307C | Read, R1 mask FFFFDFFF |
| FFFF0118 | C005107C | Write requested |
| FFFF011C | C005107C | R0 at the next instruction, no further read |

In the pinned qemu-eos source, `hw/eos/eos.c` selects arm946-eos.
`target/arm/cpu.c` enables PMSA but leaves the region count at zero,
so CPU realization clears `has_mpu`. In `target/arm/helper.c`,
`sctlr_write` clears SCTLR_M in that configuration. This explains the
emulator result. The memory protection unit here is distinct from the
camera's Intercom controller. No change to CPU behavior was made.
The experiment cannot establish physical cache coherency or a loader handoff.

## Reproduce privately

Use Bash at the port root with the [diagnostic prerequisites](diagnostic.md#reproduction)
and pinned qemu-eos base `4b667a1d3c08ab7a55835d15ddbd884fa754946d`.
Use a private ROM1-only archive, fresh output directories outside Git
and disposable virtual disks. Never supply a real card or ROM0.

```bash
python3 -m tools.eos2000d.qemu_lab "$WORKDIR" --binary "$QEMU" \
  --output "$PRIVATE/ownership" --experimental-c22539 --startup-frame --trace
```

The local frame image had SHA-256
`33576d9d6cc95454a0e544d65f7b397f94e1d1aa14602533fe31dc9a184b9311`.
Rebuild the fixture in a temporary directory to obtain FRAME_SHA
independently. Check [40C80000, 40D00000) against both extended traces.

```bash
FRAME_SHA=$(python3 - <<'BUILD'
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from tools.eos2000d.qemu_lab import build
with TemporaryDirectory() as d:
    print(sha256(build(Path(d) / "build", "frame").image).hexdigest())
BUILD
)
python3 -m tools.eos2000d.heap_lifetime "$PRIVATE/ownership/frame" \
  --digest "$FRAME_SHA" --start 0x40c80000 --end 0x40d00000
```

For the separate system control test, use a new SD-only directory.

```bash
work=$(mktemp -d "$PRIVATE/reset.XXXXXXXX")
mkdir -p "$work/2000D/110"
ln -s "$(realpath "$WORKDIR/2000D/110/ROM1.BIN")" "$work/2000D/110/ROM1.BIN"
python3 -m tools.eos2000d.qemu_workdir "$work" --create-disks --sd-only --firmware 110
watch=()
for pc in 0xffff0b30 0xffff0b50 0xffff00d0 0xffff00d4 0xffff00e4 \
          0xffff00e8 0xffff0114 0xffff0118 0xffff011c
do
  watch+=(--watch-at "$pc")
done
python3 -m tools.eos2000d.qemu_probe "$work" --binary "$QEMU" \
  --log-dir "$PRIVATE/cpu" --sd-only --reset-window --flashif-trace \
  --repeat 2 --timeout 35 "${watch[@]}"
python3 -m tools.eos2000d.qemu_reset_report "$PRIVATE/cpu" --control-registers
```

## Continuation and stills checks

The truncated copy failed before diagnostic entry. The first extended
pair recorded 74 task creations, 73 dispatches, 64 monitored entries,
55 MREQ and 231 SIO3 interrupts each. Display, GUI and playback reached
queue waits. Both runs saw all six Startup dispatches, return, switch
and 32 further timer interrupts. C2/25/39, RAM, JP51 and display behavior
remain experimental.

Adding `--stills "$STILLS"` runs independent cases in synthetic memory.
The newer Git tree `3c080acc6d5be6cc09c3ca130337ecacd0890b33` passed
68 target checks and 232 feature assertions twice each. The older tree
retains its 224-assertion requirement. Services are simulated. These
checks do not verify a photographed image or a running camera menu.

For #44 the remaining evidence includes a persistent reservation across
buffer use, the target entry and cache handoff. For #45 repeat the full
continuation proof through that verified path without the debugger call
or synthetic device. [USB metadata](usb-observations.md) cannot supply
these observations. KI-019 and #41 remain open.
