# 2000D.110 offline memory and photography experiment

**No camera installation.** This test runs two isolated Canon startup routines
and then a host-selected ARM entry in Unicorn. The ARM guest relocates the
existing ML diagnostic, calls emulated Canon memory services and processes
synthetic stills. No guest card, DMA, I/O devices, boot flags, flash identity,
scheduler, GUI, real sensor or capture service participate.

## Repeat the private test

Use the matching ML checkout and a trusted local copy of the stills repository
at `e675eb9f8f83d57881c675ed2c9a1e9ff5765324`. The harness copies only 13
named source files to a temporary directory and checks their combined SHA-256
after normalizing line endings. No companion build scripts run. Keep the
original private ZIP outside the checkout. It must contain exactly one
32 MiB ROM1.BIN matching the [manifest](rom-manifest.json). ROM0 is ignored.

Tested with Python 3.13, Unicorn 2.1.4, pyelftools 0.32 and the Zig 0.14.1
distribution with its sibling lib/include. From the ML repository root in
PowerShell, substitute your local paths.

```powershell
python -m tools.eos2000d.allocator_lab --archive "PRIVATE.zip" --zig "PATH\zig.exe" --stills "PATH\rebel-t7-stills"
```

The test builds temporary ARM946E-S objects with Zig's Clang frontend and
links a virtual guest with LLD. The small test runtime supports the bounded
positive divisors and nonnegative numerators of these fixtures only.
Each of three execution intervals has a five-second and six-million-instruction
limit. Two fresh instances per case must agree on the reported milestones
and accounting. No private input, binary or raw memory is saved to Git.

## Observations on December 25, 2026

Based on ML `7660e06b5c6fbc7962fc601beff9925816e14b28`. All twelve
runs passed. Two independent host selections execute stock code at
`FE0C0090..FE0C00C0` and `FE0C1B74..FE0C1B80` (end addresses excluded).
The first interval must reproduce all 315,804 startup bytes from ROM1 and
their recorded SHA-256, then clear the prefilled BSS through `00084D24`
exclusive. The second initializes the heap. In the copied range only the
heap pointer at `00035858` changes. The guest CRC32 of that range after
initialization is `C6CF865D`. The host checks the entire copy again on return.

The third interval starts in synthetic memory. It runs without a debugger or
host intervention between the ML loader, diagnostic, photography code and
Canon calls. Execution callbacks read the two allocation lists at service
boundaries. A store observer checks writes by the test guest into the heap
against live payloads. The Canon allocator itself updates metadata. Only
the virtual device holds guest code. The entire Canon heap is non-executable.

| Service in this ROM | Evidence and limit |
| --- | --- |
| Heap initialization | Stock call at the end of the second interval enters FE127444. The observed pool covers 002D0000 through 00D00000 exclusive. |
| Allocate | FE127B78 takes a byte count in r0 and calls FE127A08 with pool in r0 and bytes in r1. The latter returns a payload pointer or zero. Only the inner routine is used for the exhaustion check. |
| Clear | The copied RAM routine 00029898 takes the payload and byte count. Poisoned scratch becomes zero. |
| Release | FE127F14 accepts the payload in r0. Both rings reconcile after freeing the first block while a second stays live, then releasing the second. The size word may retain a low flag bit. |

These are isolated emulator observations. None is an enabled platform stub.
The diagnostic needs no task structure, callback installation or hardware indicator.

| Case, twice each | Required result |
| --- | --- |
| Short executable | ML rejects the missing final word before diagnostic entry. The final word and CRC table retain their poison. Heap rings stay unchanged. |
| Complete | The relocated ML diagnostic checks the copy. A 512 KiB workspace and adjacent 900-byte guard leave 10,157,056 bytes free. UYVY peaking, RAW14 clipping and histogram checks pass on 8 by 4 samples. |
| Short image | Reject before frame CRC or imaging. Release both buffers. |
| Corrupt image | Reject after frame CRC and before imaging. Release both buffers. |
| Pressure | A competing allocation covers 00C80000. With 4,084 bytes free the workspace request returns zero. No frame code executes. |
| Retry | Reject a corrupt image and recover the initial free count before processing a clean sample in the same guest without reset. |

Successful returns restore one free block of 10,682,268 bytes and zero live
allocations. Mock sequence callbacks also check missing backend refusal,
single cancellation restore, capture failure and restart lockout after failed
restore. The real emulated Canon services in this test provide memory only.

## Remaining evidence

- **#44** — Canon demonstrably claims the proposed fixed tail under pressure.
  A temporary allocation cannot establish a resident executable region.
  Verify target entry, cache transition and a lifetime that survives startup,
  stacks, task activity, real buffer use and DMA. No location is approved.
- **#45** — repeat the [startup experiment](startup-frame.md) with a verified
  target loader, without a host-selected entry or extra virtual memory. Two
  bounded traces must show real Canon task dispatch, queues and IRQs after
  the diagnostic. Do not combine these slices with earlier QEMU traces.
- **Photography** — verify actual frame ownership, geometry, display, event,
  shutter, lens and settings restoration services independently. Synthetic
  frame processing cannot identify them.
- **Installation and recovery** — no eligible package or validated rollback
  exists. Before physical testing, demonstrate interrupted installation,
  recovery and clean restart against the exact candidate in a disposable
  environment. Verify media and persistent state against the baseline.
  Heap cleanup and virtual FAT checks cannot certify body recovery.

Keep physical testing disabled. See [software experiments](software-models.md)
and [reset and storage controls](reset-window.md) for separate evidence.
