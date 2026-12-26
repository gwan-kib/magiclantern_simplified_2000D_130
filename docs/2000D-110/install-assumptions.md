# EOS 2000D / Rebel T7 firmware 1.1.0 — experimental install assumptions

**Status: ASSUMPTION-BASED FIRST HARDWARE TEST BUILD. Not hardware-verified.**

This build deliberately bypasses the repository's pre-ROM safety policy at the
operator's request. Every value below that is not explicitly marked VERIFIED is
an **assumption** and must be confirmed against the camera/ROM in the future.

Risk: the camera may freeze, show an error, or not boot with the card. Magic
Lantern does not flash the firmware; removing the card or holding SET at
power-on should return to stock Canon firmware. See the recovery section.

## 1. Verified values (from local 1.1.0 ROM / loader lab)

| Item | Value | Evidence |
|---|---|---|
| Model ID | `0x432` | `docs/2000D-110/rom-manifest.json` |
| Firmware | `1.1.0` | ROM header / manifest |
| ROM1 SHA-256 | `7c17f49c5521ffe2fa140371a1bcb6353874b94d5c2669982b86f35e639c1a12` | manifest |
| Firmware signature `SIG_2000D_110` | `0x70ca4ca6` | sum of 0x10000 32-bit words at `0xFE0C0000`; matches historical port |
| `MAIN_FIRMWARE_ADDR` / `firmware_entry` | `0xFE0C0000` | ROM analysis |
| `cstart` | `0xFE0C3A38` | ROM disassembly / loader lab |
| `bzero32` | `0x29898` | kernel code |
| `create_init_task` | `0x5254` | kernel code |
| `init_task` | `0xFE129718` | passed to `create_init_task` |
| `HIJACK_CACHE_HACK_BSS_END_ADDR` | `0xFE0C1B74` | ROM word `0xE3A0160D` (MOV R1, #0xD00000) |
| `HIJACK_CACHE_HACK_BSS_END_INSTR` | `0xE3A018C8` | patched to MOV R1, #0xC80000 (heap end) |
| `HIJACK_CACHE_HACK_INITTASK_ADDR` | `0xFE0C3B34` | literal `0xFE129718` |
| Heap range | `[0x2D0000, 0xC80000)` | loader lab |
| `RESTARTSTART` | `0xC80000` | heap end above |

The historical `2000D.110` consts used `0xE3A01732` for the BSS-end instruction;
we use `0xE3A018C8`, which is what the verified loader patch wrote.

## 2. Assumptions taken from the historical public 2000D.110 port (ccritix)

Source: old public `ccritix/magic-lantern` branch with a 2000D 1.1.0 platform.

- **Platform stubs (`stubs.S`)**: copied from the historical 1.1.0 port
  (271 `NSTUB` entries, including `_get_task_info_by_id = 0x24c4`). Only the
  startup symbols listed in section 1 were independently checked for this
  build. Every other stub address is an **assumption** until checked against
  the local ROM.
- **Constants (`consts.h`)**: all addresses/register values other than the
  loader values in section 1, including:
  - `CARD_LED_ADDRESS = 0xC0220134`, `LEDON = 0x46`, `LEDOFF = 0x44`;
  - `DRYOS_ASSERT_HANDLER = 0x35888`, `MVR_992_STRUCT` at `0x315DC`;
  - `YUV422_LV_BUFFER_1..3`, `REG_EDMAC_WRITE_LV_ADDR`, `REG_EDMAC_WRITE_HD_ADDR`;
  - `DISPLAY_STATEOBJ = *(0x318B8)`, `CURRENT_GUI_MODE = *(0x36560)`,
    `SHOOTING_MODE`, `LV_BOTTOM_BAR_STATE`, `AE_STATE`, `AE_VALUE`;
  - `LVAE_STRUCT = 0x3B7A4`, `VIDEO_PARAMETERS_SRC_3 = 0x6A5D4`,
    `MALLOC_STRUCT = 0x66760`, `BFNT_*` font addresses, `IMGPLAY_*`,
    `GUIMODE_*`, `DIALOG_MnCardFormat*`, `WINSYS_BMP_DIRTY_BIT_NEG`;
  - `SRM_BUFFER_SIZE = 0x1F68000`, `SRM_MAX_BUF_COUNT_VIDEO_MODE = 3`;
  - `MALLOC_STRUCT_ADDR` alias was added for the newer core (same value as
    the historical `MALLOC_STRUCT`).
- **GUI button codes (`gui.h`)**: BGMT codes and the AV/trash key handling.
  `BTN_ZEBRAS_FOR_PLAYBACK = BGMT_PRESS_DISP` is an assumption copied from
  the 2000D.130 template.
- **Camera internals (`internals.h`)**: DIGIC IV, LiveView/Movie, 4:3 screen,
  Q menu playback, state-object hooks, new-style DryOS task hooks,
  `CONFIG_MENU_WITH_AV`, no additional_version, audio/beep/mirror/MLU/bulb/raw
  options as in the historical port.
- **Features (`features.h`)**: historical 1.1.0 feature selection
  (`all_features.h` plus its `#undef`s). `FEATURE_HISTOGRAM`,
  `FEATURE_WAVEFORM` and `FEATURE_VECTORSCOPE` are disabled because the raw
  histogram path is unavailable while `CONFIG_RAW_LIVEVIEW`/`CONFIG_RAW_PHOTO`
  are off. Individual features were not validated on 1.1.0 hardware. No
  loadable modules are included in this package.
- **`cfn.c` / `function_overrides.c`**: custom-function numbers and the
  `get_task_info_by_id` wrapper are assumptions.

## 3. Assumptions taken from the 2000D.130 template (romangarms) and 1300D

- **Task layout**:
  - `CONFIG_TASK_STRUCT_V2`: V2 matches the limited 1.1.0 lab observations
    (offsets/size `0x54`), but hardware task manipulation is unverified.
  - `CONFIG_TASK_ATTR_STRUCT_V4`: the task-attribute layout was not observed;
    V4 is assumed from the 2000D.130 port.
  - `CONFIG_MALLOC_STRUCT_V2`: assumed; memory layout allocations were not
    verified beyond the loader heap range.
  - `get_task_info_by_id` wrapper indexes `first_task` with the low 16 bits
    of the task ID and calls `_get_task_info_by_id(task->taskId, attr)`;
    assumed from 2000D.130 and partly supported by the task lab stride `0x54`.
- **EDMAC channels**: read `0x19`, write `0x04` (same as 1300D/2000D.130).
  `CONFIG_EDMAC_MEMCPY` is left **disabled** for this first build.
- **FPS data** (`src/fps-engio.c`, `fps-engio_per_cam.c/.h`): timer base
  `28,800,000 Hz`, `FPS_TIMER_A_MIN`/`FPS_TIMER_B_MIN` and FPS register
  addresses are copied from the 1300D/2000D.130 data. `FEATURE_FPS_OVERRIDE`
  is disabled by the historical `features.h`.
- **Raw data** (`src/raw.c`): color matrix and dynamic ranges are placeholder
  1300D values; `CONFIG_RAW_LIVEVIEW` and `CONFIG_RAW_PHOTO` are disabled.
  `RAW_PHOTO_EDMAC = 0xC0F04208` is assumed, not exercised in this build.
- **Build flags**: `-Wno-missing-field-initializers` is added because the
  current generic `mem.c` menu initializer triggers a GCC 10 warning; the
  build tool Python scripts had CRLF line endings on this Windows checkout and
  were run after stripping CR (line endings only).

## 4. Installation assumptions

- The camera boot flag can be enabled over USB with MLinstall's **Enable
  Custom Boot** (Canon PTP `EnableBootDisk`, opcode `0x9052`) on firmware
  1.1.0. This was used on 2000D 1.3.0/1.2.1, but has **not** been confirmed on
  1.1.0. The fallback `canon_bootdisk.py` sends the same request and has not
  been run on a camera.
- Card boot flags in the FAT boot sector are:
  - FAT32: `EOS_DEVELOP` at offset `0x47`, `BOOTDISK` at `0x5C`;
  - FAT16: `EOS_DEVELOP` at offset `0x2B`, `BOOTDISK` at `0x40`.
  `set_card_bootflags.ps1` implements these; it was used on 2000D 1.3.0.
- Holding **SET** while powering on bypasses Magic Lantern; Wi-Fi/NFC must be
  off during USB boot-flag setup; the card must be FAT16/FAT32 (format in the
  camera; exFAT is refused).
- **Menu opening**: `CONFIG_MENU_WITH_AV` is enabled (the 2000D.130 template's
  setting). A short press of the exposure-compensation/AV button is expected
  to open the ML menu; the trash button is also mapped to `BGMT_TRASH` in
  `gui.h`. Which button works on 1.1.0 is unconfirmed; if the menu does not
  open, check whether the card LED/other basic ML behavior occurs at all.
- SD card LED behavior depends on the assumed `CARD_LED_ADDRESS`/`LEDON`/
  `LEDOFF`; do not use the LED as proof of anything until confirmed.

## 5. Emulator-only assumptions (not part of the camera install)

These were used in QEMU research and remain unconfirmed on physical hardware:

- Flash chip identity `C2 25 39` (hypothesis; KI-019). The physical flash chip
  marking/ID still needs to be read.
- Intercom/MPU initial state and the first unserved Intercom request (`#41`);
  the model's zero/latch assumptions are not physical measurements.
- RAM size / memory map beyond the verified loader heap range.

## 6. How to confirm these assumptions later

1. Compare each active `stubs.S` address and `consts.h` address against the
   local 1.1.0 ROM disassembly; record evidence per symbol.
2. On hardware, start with non-destructive checks: does `AUTOEXEC.BIN` load
   (camera still boots to Canon UI, no error), then test menu access, card
   LED, task list, simple menu toggles, then individual features.
3. Read the physical flash chip ID (SPI/CFI or board inspection) to replace
   the `C2 25 39` hypothesis.
4. Verify task/task_attr/malloc layouts by comparing runtime memory dumps
   before enabling any task- or memory-modifying feature.
5. Confirm boot flag behavior on 1.1.0 and record exact MLinstall/PTP output.

## 7. Recovery

- Remove the SD card, or hold **SET** while turning the camera on: camera
  should boot stock firmware.
- If it still hangs, pull and reinsert the battery.
- To clear the camera flag: MLinstall → **Disable Custom Boot** (or
  `canon_bootdisk.py disable`).
- To clear the card flags: `set_card_bootflags.ps1 -Drive <letter> -Disable`.
- Reformat the card in the camera removes ML files.
