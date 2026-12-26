# EOS 2000D / Rebel T7 — firmware 1.1.0 experimental platform

**This is an experimental, assumption-based first-hardware-test port.**
It is built at the operator's explicit request by bypassing the repository's
pre-ROM safety policy. See
[docs/2000D-110/install-assumptions.md](../../docs/2000D-110/install-assumptions.md)
for every assumption and how to confirm it.

Only these values are verified from the local 1.1.0 ROM/loader lab:

- model `0x432`, firmware `1.1.0`, exact ROM1 SHA-256
  `7c17f49c5521ffe2fa140371a1bcb6353874b94d5c2669982b86f35e639c1a12`;
- signature `SIG_2000D_110 = 0x70ca4ca6`;
- `MAIN_FIRMWARE_ADDR = 0xFE0C0000`, `cstart = 0xFE0C3A38`,
  `bzero32 = 0x29898`, `create_init_task = 0x5254`,
  `init_task = 0xFE129718`;
- cache-hack patch at `0xFE0C1B74` (`0xE3A0160D` → `0xE3A018C8`),
  init-task literal at `0xFE0C3B34`, heap `[0x2D0000, 0xC80000)`.

Everything else (stubs, constants, GUI codes, EDMAC channels, task/malloc/
task-attr layouts, FPS data, raw placeholders, feature selection and install
boot-flag behavior) is an assertion that still needs confirmation.

## Build

From the `ml` directory on Linux/WSL with `arm-none-eabi-gcc` and Python 3:

```bash
make -C platform/2000D.110 -j$(nproc)
```

Outputs:

- `platform/2000D.110/build/autoexec.bin`
- `platform/2000D.110/build/magiclantern.zip` (contains `AUTOEXEC.BIN` and `ML/`)

Note: on a Windows checkout with CRLF, `build_tools/*.py` must have Unix line
endings before running `make` in WSL.

## Install (summary)

See the installation notes in the generated `t7-install-2000D-110` folder and
[docs/2000D-110/install-assumptions.md](../../docs/2000D-110/install-assumptions.md).
Do **not** flash any FIR. The boot-flag method only changes the camera's
boot flag and the SD card boot sector.

## Risk

The camera may freeze or show an error with the card inserted. Removing the
card or holding SET at power-on should return to stock Canon firmware. This
has not been verified on 1.1.0.
