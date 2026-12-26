#ifndef _cameraspecific_consts_h_
#define _cameraspecific_consts_h_

/*
 * Canon EOS 2000D / 1500D / Rebel T7 — firmware 1.1.0
 *
 * Exact identity only. Any other model, firmware or ROM is refused by
 * platform/2000D.110/Makefile and tools/eos2000d/identity_gate.py.
 *
 * The emulator loader experiment (docs/2000D-110/loader.md) verifies the
 * startup copy, reservation and loader path for this exact ROM. It does not
 * enable platform stubs, task layouts or a camera build.
 *
 * Do not add firmware entry points or copied historical addresses here.
 */

#define EOS2000D_110_MODEL_ID 0x432
#define EOS2000D_110_FIRMWARE "1.1.0"
#define EOS2000D_110_ROM1_SIZE 33554432
#define EOS2000D_110_ROM1_SHA256 "7c17f49c5521ffe2fa140371a1bcb6353874b94d5c2669982b86f35e639c1a12"

#endif
