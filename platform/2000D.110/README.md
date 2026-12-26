# EOS 2000D / Rebel T7 — firmware 1.1.0 platform status

This directory is a **safe identity skeleton**, not a working camera port.

A normal camera build is refused for any other model, firmware or ROM. The
gate accepts only:

- model ID `0x432` (EOS 2000D / Rebel T7);
- firmware `1.1.0`;
- the exact 32 MiB ROM1 image with SHA-256
  `7c17f49c5521ffe2fa140371a1bcb6353874b94d5c2669982b86f35e639c1a12`.

The canonical manifest is
[docs/2000D-110/rom-manifest.json](../../docs/2000D-110/rom-manifest.json).

Even after the identity gate passes, the normal build stays blocked because
this skeleton contains no platform stubs, task layout selection or active
feature. The emulator loader evidence in
[docs/2000D-110/loader.md](../../docs/2000D-110/loader.md) does not enable a
camera binary.

## Safe checks

From this directory:

```bash
make preflight
make identity-gate PORT_IDENTITY_ROM="/path/to/ROM1.BIN"
```

A normal `make` calls the gate first and refuses a missing or wrong image.
With the exact image it still exits with an error that the camera build is
blocked. Use `PYTHON=python` on systems where that is the Python 3 name.

## Do not

- pass another model, firmware or ROM image through the gate;
- copy addresses or stubs from another camera into this directory;
- create an installer FIR or put any build output on a physical camera.
