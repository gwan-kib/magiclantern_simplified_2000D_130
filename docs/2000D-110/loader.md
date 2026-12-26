# Rebel T7 firmware 1.1.0 loader, reservation and diagnostic return

**QEMU + Experiment only. No camera build or installation.**

This document records the emulator experiment for steps 4–8 of the 1.1.0 port:

1. reserve a safe tail of the Canon heap before Canon initializes it;
2. patch the Canon init-task pointer through a verified pre-reset loader;
3. use minimum tasks and interfaces;
4. reject any non-exact ROM identity;
5. run the Canon → ML loader → minimal diagnostic → Canon proof twice, plus
   one failing negative control.

The canonical ROM is the 32 MiB ROM1 with SHA-256
`7c17f49c5521ffe2fa140371a1bcb6353874b94d5c2669982b86f35e639c1a12`,
model ID `0x432`, firmware `1.1.0`. Private ROM bytes and logs stay outside Git.

## Verified patch words

The historical cache-hack values are verified against this exact ROM1:

| Address | Original word | Meaning | Patched word |
| --- | --- | --- | --- |
| `FE0C3B34` | `FE129718` | Canon init-task literal, called through `FE0C3B0C` BL `00005254` | address of `my_init_task` in the reserved tail |
| `FE0C1B74` | `E3A0160D` | `MOV R1, #0x00D00000` (measured heap end) | `E3A018C8` = `MOV R1, #0x00C80000` |

`FE0C1B78` is `E3A0082D` = `MOV R0, #0x002D0000`, the measured heap start.
The loader repeats the `boot-d45-ch` rotation math and checks the original
instruction, the original heap end and the 524,288-byte reduction before it
writes the new word. The new heap is `[002D0000, 00C80000)`. The ML tail is
`[00C80000, 00D00000)`, including stack and BSS. The tail is no longer claimed
at `00C80000` by the old allocator call.

## Experiment pieces

- `tools/eos2000d/lab/loader.S`: pre-reset entry at `00C80000`. It loads the
  QEMU generic loader image, runs `ml_loader`, checks the loader result tuple
  `(2, my_init_task, FE129718)`, restores the reset context and jumps to
  `FFFF0000`. If the check fails it spins in `loader_rejected`.
- `tools/eos2000d/lab/loader.c`: checks six exact ROM words, patches
  `FE0C3B34` with the address of `my_init_task`, stores progress, and lets
  `my_init_task` patch `FE0C1B74` before it calls the saved original init task
  pointer. No Canon service is called by the loader.
- `tools/eos2000d/lab/diagnostic.c`: the existing minimal copy/CRC diagnostic.
  Under `LOADER_LAB` it has no active platform hooks. It masks interrupts
  during its checksum so the result agrees with one consistent live copy.
- `tools/eos2000d/loader_lab.py`: builds the loader, prepares a private SD
  fixture, runs the reset window with `ml-loader=1`, records ordered stops,
  verifies the RAM copy, allocator arguments, heap header, pool lists, FlashIF,
  SD tree and the negative control.
- `tools/eos2000d/eos2000d_flashif.h`: opt-in selector token `ml-loader=1`
  permits only the two 32-bit patch writes at ROM offsets `0xC1B74` and
  `0xC3B34` to reach the ROM backing. All other ROM1 writes remain blocked.
- `tools/eos2000d/qemu_task_trace.py`: a loader-installed init task that calls
  the historical init-task entry as a function is recorded as context, not as
  a mismatched task entry.

## Positive result (two independent runs)

Both runs used fresh private work directories and reached the Startup return
without error:

- `ml_loader` at `00C80204`, then reset vector `FFFF0000`, Canon entry
  `FE0C0000`, `cstart` `FE0C3A38`, `bzero32` `00029898`, `create_init_task`
  `00005254`, and `my_init_task` at `00C80118`.
- `my_init_task` patched `FE0C1B74` to `E3A018C8`, ran the diagnostic at
  `00C802BC`, restored interrupts and called the original `FE129718`.
- Canon read the new allocator end: `FE127444` received `R0=002D0000,
  R1=00C80000`; `FE127384` received `R0=002D0000, R1=009B0000`.
- At `FE0C1B80` the allocator returned zero and the heap header was
  `[002D0000, 009B0000, 002D0058, 00C7FFF4, 009AFF9C, 002D0058, 1]`.
- The complete 315,804-byte startup copy at `cstart` matched the canonical
  ROM1 source, SHA-256
  `9c57fd4e542d72f3e96a6c5641e91d85f3edb9f1364dbba1049118c587d179e2`.
- Before `my_init_task` ran, Canon startup had already updated scheduler data
  in the copied range (111 bytes, for example `0031078`, `0031170`, `00358xx`).
  The diagnostic therefore checks the live copy: its CRC32 was `DE3B01FC`,
  matching the host CRC32 of the live bytes. The earlier pre-startup CRC
  `6B98C421` is not expected at this later point.
- Canon then reached queue waits (`000075D0`), Startup dispatch
  (`FE0D3D1C`), intercom callback (`FE0C3A10`), display control
  (`FE2AA948` / `FE2AA98C`), playback (`FE0CC4E8`, `FE27D9B8`), the final
  Startup call (`FE0D3D84`) and Startup return (`FE0D3D98`).
- The resource pool lists and FlashIF counts (497 events, 377 MMIO coverage)
  were unchanged. The private FAT16 tree passed the card checks.

## Bounded scheduler trace (two runs)

The task-trace variant records 69,066 and 72,577 validated task events in the
two runs, with 74 created tasks, 73 dispatches/initial contexts, and a bounded
stop after Startup returned, switched away and 32 timer IRQs (`IRQ 9`)
completed in each run. The
validator checks the real queue consumers (`GuiMainTask`, `ImgPlayDrv`,
`DisplayMgr` message waits), Startup dispatch records, the final debug call,
context return at `FE0D3D98`, the switch, stack/TCB separation, creation
descriptors and initial contexts. This is scheduler, task, queue and IRQ
evidence after the loader path, not just a final PC.

## Negative control

The `BROKEN_LOADER` build skips the allocator-end patch. It stops at
`00C8005C` before reset. `loader_result` shows stage 1, progress 0, and the
original words at `FE0C3B34` and `FE0C1B74` remain unchanged. The virtual disk
stays blank; Canon never starts and the diagnostic never runs.

## Minimum interfaces and limits

- The loader needs no Canon service. It uses one generic-loader image at
  `00C80000`, six ROM identity words and the two documented ROM writes.
- The minimal diagnostic uses no task, `task_attr`, callback or Canon API.
  `my_init_task` only forwards the original init-task arguments to the saved
  original `FE129718` pointer.
- No task-structure variant is selected. The V2 subset observed in
  [task-structure.md](task-structure.md) remains an observation, not a platform
  configuration.
- The fixed tail is proven only in this emulator model. Real cache behavior,
  real DMA, physical RAM size, the hypothetical flash ID `C2 25 39`, the real
  Intercom initial state (#41) and the physical flash chip ID (KI-019) are
  not proven here.
- This experiment does not approve a camera build, boot flag, installer FIR or
  physical installation. `platform/2000D.110` stays an identity-gated skeleton.

## Repeat

From the ML checkout in WSL, with the patched private QEMU binary and private
ROM archive outside Git:

```bash
python3 -m tools.eos2000d.loader_lab PRIVATE_WORK \
  --binary PATH/qemu-system-arm \
  --output PRIVATE_OUTPUT \
  --task-trace
```

The output directory must not be inside the repository. The command runs two
positive runs, two bounded scheduler traces, and one broken-loader negative
control. Each run builds a fresh loader and private disk fixture.
