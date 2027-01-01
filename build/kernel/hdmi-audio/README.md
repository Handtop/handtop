# Third-party kernel driver: HDMI audio for the H616 / H700

`build/06f-hdmi-audio.sh` builds the driver in this directory as three modules. What it does and why
Handtop needs it: [docs/kernel.md](../../../docs/kernel.md).

| File | What |
|---|---|
| `2411-sound-soc-add-sunxi_v2-for-h616-ahub.patch` | The driver, unchanged |
| `0001-rates-and-playback-only.patch` | Use ROCKNIX clock rates and expose only playback |
| `0002-ahub-provider-lifetime.patch` | Link AHUB to the bound DAM driver and release clocks on probe failure |
| `0003-ahub-pcm-order.patch` | Register DMA before the CPU interface and remove them in reverse order |
| `0004-ahub-sleep.patch` | Gate clocks during sleep and keep the playback format on wake |

**Origin of 2411:** MiniMyth2 (<https://github.com/warpme/minimyth2>),
`script/kernel/linux-7.3/files/`, master at `e2af88f4becaaf4152c9416b8b0febaf9a034d11`
(2026-12-27), fetched 2026-12-28. Allwinner's own audio hub driver (GPL-2.0-or-later, "Dby"
at Allwinner), ported and kept up to date by Piotr Oniszczuk, who signed the patch off. ROCKNIX used the
same driver until its 6.19 kernel. The pin the weekly upstream check uses is `HDMI_AUDIO_COMMIT`
(`build/platforms/h700.sh`).

MiniMyth2 pairs it with two patches to code that is built into the kernel. Handtop carries neither:

- `2415` (clock driver) halves a divider. `0001` asks for half the rate in the driver instead, with the
  values ROCKNIX's copy used.
- `2412` (sound core) works around a crash when a program lists the card's abilities. ROCKNIX shipped the
  driver without it, and listing them with `aplay`, `amixer` and PipeWire on an RG35XX H did not crash.

Only the driver's own directory is taken from the patch. `snd_sunxi_common.c` (amplifier pins) is in it but
not built.
