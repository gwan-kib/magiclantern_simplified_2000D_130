# Magic Lantern — Canon EOS 2000D / Rebel T7 port

> **Experimental porting repository. Not ready for installation on a physical camera.**

This fork tracks current Magic Lantern development while building support for the **Canon EOS 1500D / 2000D / Rebel T7 on firmware 1.1.0**.

The public fork this work started from contained early ROM/cache-hack notes, but the camera-specific platform implementation was not present. This repository therefore treats those notes as leads until they are independently verified against the exact target ROM. Firmware 1.3.0 remains a separate future port; the user's camera stays on 1.1.0.

## Port status

Current active work: **firmware 1.1.0 implementation prerequisites and bounded offline execution**.
Firmware 1.3.0 remains a separate, unverified platform target.

- The user's EOS 2000D / Rebel T7 reports **1.1.0**; the supplied rescue log
  records model ID `0x432`, and ROM1 matches the committed integrity manifest.
- [Physical USB observations](docs/2000D-110/usb-observations.md) cover four JPEG transfers. The Windows firmware prefix remains unverified. Loader and recovery checks remain open.
- Nine ordered startup stages and the 315,804-byte RAM copy have been measured
  in QEMU. The optional C2 25 39 identity remains **QEMU / Experiment**;
  physical flash identity, complete Canon boot and autonomous ML startup
  remain unverified.
- [Software-only startup comparison](docs/2000D-110/software-models.md)
  exercises three flash identities. QEMU can now run the stills tests
  before Canon reset without a debugger. A CPU observer confirmed writes
  to the end of Canon's heap. The test exits before Canon starts and
  cannot provide a resident camera menu.
- [Startup memory tests](docs/2000D-110/startup-frame.md) verified temporary
  stack use and restoration in QEMU. Canon immediately reused the stack.
  The proposed address `00C80000` belongs to Canon's allocator in every snapshot.
- The [isolated ARM diagnostic](docs/2000D-110/diagnostic.md) ran twice
  on the emulated Canon processor. After the debugger-assisted call, Canon
  returned from Startup and delivered 32 further timer interrupts in each
  run. A truncated copy was rejected. Two optional photography suites also
  passed with simulated services. No physical camera build is available.
- [Reset-window experiments and reproduction steps](docs/2000D-110/reset-window.md)
  record two bounded runs reaching Canon's display, GUI and playback queues
  and the return from Startup. These runs use opt-in models.
- The [loader and reservation experiment](docs/2000D-110/loader.md) runs the
  Canon → ML loader → diagnostic → Canon path twice in QEMU + Experiment,
  with a broken-loader negative control. It reserves `[00C80000, 00D00000)`
  before Canon initialization, masks interrupts during the diagnostic copy
  check, and verifies scheduled tasks, queues and timer IRQs after the return.
  This is emulator evidence only; cache behavior, DMA, physical RAM size and
  flash identity remain unproven.
- The [virtual SD test](docs/2000D-110/reset-window.md#virtual-sd-directory-creation-and-remount)
  observed Canon creating and reopening the four camera directories on two
  disposable FAT16 images. No photo was captured.
- The [Known Issues audit](docs/2000D-known-issues.md) includes the completed
  SD-only backend and remaining target evidence.

- Upstream source baseline: `reticulatedpines/magiclantern_simplified:dev`
- Primary target firmware: **1.1.0**
- Separate future platform target: **1.3.0**
- 1.1.0 loader/reservation/minimum interfaces: **QEMU + Experiment complete for the loader path; hardware/cache/lifetime evidence open ([prerequisite task](https://github.com/gwan-kib/magiclantern_simplified_2000D_130/issues/44))**
- 1.1.0 Canon → ML diagnostic → Canon milestone: **two bounded positive emulator runs and negative control passed; hardware and installation open ([execution task](https://github.com/gwan-kib/magiclantern_simplified_2000D_130/issues/45))**
- `platform/2000D.110/` exact-identity skeleton: **implemented; normal camera build blocked**
- 1.1.0 initial Intercom handshake succeeds experimentally. **Open for [target protocol evidence](https://github.com/gwan-kib/magiclantern_simplified_2000D_130/issues/41)**
- Phase 0 repository baseline: **complete**
- `platform/2000D.130/` safe skeleton: **implemented**
- Current-generation minimal build infrastructure: **working and CI-tested on 1100D.105**
- Canonical 2000D firmware 1.3.0 ROM/hash: **not yet verified**
- 2000D.130 boot/memory/task addresses: **not yet verified**
- 2000D.130 minimal payload: **blocked on Phase 2 ROM/stub work**
- qemu-eos 2000D model/workdir/smoke-test scaffolding: **implemented**
- Real QEMU execution of firmware 1.3.0: **blocked on verified ROM + Phase 2 constants**
- Physical-camera execution: **not approved yet**
- Phase 4 hardware-test/recovery protocol: **prepared; execution blocked on QEMU/ROM evidence**
- Phase 5 core/stub/memory/GUI/display bring-up plans: **prepared**
- Phase 6 feature matrix + CI evidence enforcement: **prepared**
- Phase 7 release-hardening gates: **prepared; release remains blocked**

Start here:

- [Agent/contributor operating guide](AGENTS.md)
- [2000D porting and safety guide](docs/2000D-porting.md)
- [Staged issue backlog](docs/2000D-issue-backlog.md)
- [1.1.0 loader, reservation and diagnostic-return evidence](docs/2000D-110/loader.md)
- [Phase 2 ROM analysis workflow](docs/2000D-130/rom-analysis.md)
- [Phase 2 cache-hack map](docs/2000D-130/cache-hack-map.md)
- [Early diagnostic plan](docs/2000D-130/early-diagnostics.md)
- [Minimum stub checklist](docs/2000D-130/minimal-stubs.md)
- [Phase 3 QEMU bring-up guide](docs/2000D-130/qemu.md)
- [Phase 4 hardware-test protocol](docs/2000D-130/hardware-test-protocol.md)
- [Phase 5 restricted core plan](docs/2000D-130/core-bringup.md)
- [Phase 6 feature matrix](docs/2000D-130/feature-matrix.md)
- [Release hardening plan](docs/2000D-130/release-hardening.md)
- [GitHub issues](https://github.com/gwan-kib/magiclantern_simplified_2000D_130/issues)

Do not copy firmware addresses from other cameras. The EOS 1300D can be useful as a late DIGIC 4+ structural reference, but each executable value must be verified against its exact target ROM. Missing 1.3.0 evidence does not block independent 1.1.0 work; 1.1.0 findings do not verify 1.3.0 values.

---

## Upstream Magic Lantern

Magic Lantern (ML) is a software enhancement that offers increased
functionality to the excellent Canon DSLR cameras.

It's an open framework, licensed under GPL, for developing extensions to the
official firmware.

Magic Lantern is not a *hack*, or a modified firmware, **it is an
independent program that runs alongside Canon's own software**.
Each time you start your camera, Magic Lantern is loaded from your memory
card. The project's modification enables the ability to run software
from the memory card.

ML is being developed by photo and video enthusiasts, adding
functionality such as HDR images and video, timelapse, motion
detection, focus assist tools, manual audio controls and much more.

For more details on Magic Lantern see:
http://www.magiclantern.fm/

The sibling QEMU repository used for camera emulation is:
https://github.com/reticulatedpines/qemu-eos

Current ML-team-supported qemu-eos branch noted by upstream:
https://github.com/reticulatedpines/qemu-eos/tree/qemu-eos-v4.2.1
