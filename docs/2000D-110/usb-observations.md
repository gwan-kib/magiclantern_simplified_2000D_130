# Physical USB observations for the 2000D.110 project

## Windows collection on 21 December 2026

A physical EOS Rebel T7 identified itself over USB as `04A9:32E1`. T7 Diagnostics 2.0 copied four approved JPEGs using a read-only Windows stream and decoded their metadata. The two version 2 exports are snapshots of a single session. A prior collector run had no photo samples. All three archives passed their individual 18-member SHA-256 checks.

- Windows WPD and WIA reported `3-1.1.0`. Both may use the same driver. The meaning of the prefix remains unresolved. Preserve the full value and leave the live firmware check unconfirmed.
- The four JPEGs reported Rebel T7 and Canon firmware `1.1.0`. These tags describe past captures. They cannot identify the currently attached body or authorize a platform build.
- All four recorded sensor fields of 6096 × 4051 and bounds (88, 47) to (6087, 4046). Inclusive endpoints imply 6000 × 4000. This is a candidate for comparison against CR2 decoding. It does not establish physical memory layout, sensor stride, buffer lifetime or Live View geometry.
- Seven of 136 property entries had readings. None supplied current shooting settings. Selected file transfers took 121.85–133.44 ms each. The host saw no internal controller messages, startup trace, flash identity or RAM ownership information. There was no licensed SDK, preview or CR2 test.

See the [stills project report](https://github.com/gwan-kib/rebel-t7-stills/blob/9c8ef0ed04bf027160a40411e153c2e0f0e8b047/docs/2000D-110/usb-observations.md) for measurement details and limitations. Only the summary is shared. No photographs, device serials, raw logs, firmware bytes or user paths accompany it.

## Implications for the port

The private 32 MiB ROM1 was rehashed separately and matched the [existing manifest](rom-manifest.json). The invalid ROM0 remains excluded. No USB measurement changes the following requirements.

| Open question | What still needs independent evidence |
| --- | --- |
| KI-019 and [#41](https://github.com/gwan-kib/magiclantern_simplified_2000D_130/issues/41) | Physical flash ID and target-specific Intercom behavior. USB storage describes the SD card. |
| [#44](https://github.com/gwan-kib/magiclantern_simplified_2000D_130/issues/44) | Verify a RAM reservation across startup and buffer allocation, plus the loader, cache handoff and minimum interfaces. The historical candidate overlaps the Canon heap. |
| [#45](https://github.com/gwan-kib/magiclantern_simplified_2000D_130/issues/45) | Demonstrate an autonomous diagnostic and return through the verified loader with repeatable positive and negative controls. |

[Draft #43](https://github.com/gwan-kib/magiclantern_simplified_2000D_130/pull/43) describes the separate debugger-assisted QEMU results. Those runs used synthetic memory. No Magic Lantern payload ran on the physical T7 during USB collection. No installation, boot flag, recovery, firmware update or hardware control procedure is qualified by these results.
