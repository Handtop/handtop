# Kernel layer: what Handtop changes compared with ROCKNIX

Handtop takes its whole hardware layer from ROCKNIX (release `ROCKNIX_VERSION`, set per platform in `build/platforms/h700.sh` and read through `build/config.sh`, currently **20261001**, H700, DDR4 or DDR3): U-Boot, the kernel image (`KERNEL`, Linux 7.2.0 with its built-in initramfs), the device trees, every kernel module and the firmware files. `build/02-extract-rocknix.sh` extracts them from ROCKNIX's release image (SHA-256 pinned) and `build/06-hardware.sh` copies the modules and firmware unchanged.

This page lists **every** place where Handtop differs at kernel level: the boot command line, the device tree, and fourteen kernel modules (eleven added, two new, one replaced). Anything not listed here is ROCKNIX's file, byte for byte. Keep this list complete: a change to the kernel, a module, the device tree or the boot command line goes here in the same PR.

`06b` rebuilds the Linux 7.2 tree with ROCKNIX's patches and configuration, enabling the decoder and its helpers. The module steps check `vermagic` and compare imports shared with ROCKNIX's modules. After installation, `09b` checks the load chains in `modules.dep` and compares every versioned import with the exports of the shipped `KERNEL` and installed providers. The original kernel image stays on the boot partition.

**Compiler, from ROCKNIX 20261101 on:** ROCKNIX now builds its kernel with its own GCC 16.2 toolchain, and Arm doesn't publish a 16.x build yet, so `06b` can't use the same compiler any more. 20261101 itself was waived (no H700 kernel source change, see `build/upstreams.conf`). **Rule: wait for Arm's GCC 16.** ROCKNIX releases built with GCC 16 are not taken until Arm publishes a 16.x toolchain; then `KTOOLCHAIN_VERSION` and its two checksums in `build/platforms/h700.sh` change, and the build and device test run as usual. Until then, waive each such ROCKNIX tag in `build/upstreams.conf` with a note that it waits for Arm's GCC 16, so the weekly issue says why. The weekly check watches Arm (`arm-gnu`, under `[kernel-modules]`) and shows it as behind once 16.x is out.

One exception: if a ROCKNIX release carries kernel security fixes before Arm's GCC 16 exists, look at it again; the fallback is keeping GCC 15 on purpose (the symbol-version and `vermagic` checks still apply) with a full device test (video decode matrix, rumble, controller modes, Bluetooth).

Rejected for now: building our own GCC 16 cross compiler (a toolchain to build, cache and keep current ourselves, for a gap that Arm's next release is expected to close), and keeping GCC 15 as the default (modules built by a different compiler than the kernel can differ in ways the checks don't see, and two of ours drive the video engine and the vibration motor).

## Summary

| What | ROCKNIX | Handtop | Why | Where |
|---|---|---|---|---|
| Boot: initramfs | `KERNEL`'s built-in initramfs starts ROCKNIX's SYSTEM squashfs | Skipped with `rdinit=/nonexistent`; `rootfix.cpio` adds the `/root` directory the kernel needs to mount `root=` | Boot a normal Debian root filesystem with ROCKNIX's unmodified kernel | [boot-method.md](boot-method.md), `build/10-image.sh` |
| Boot: command line | ROCKNIX's | `root=PARTUUID=… rootwait rootfstype=ext4 ro rdinit=/nonexistent console=ttyS0,115200 console=tty0 loglevel=4 cma=256M` | Debian root; `cma=256M` contiguous memory for the video decoder (no IOMMU) | `build/10-image.sh`, `CMA_SIZE` |
| Device tree | `sun50i-h700-anbernic-rg35xx-h.dtb` / `…-rev6-panel.dtb` | Same + a **video engine node** (overlay, no `iommus`); the matching panel's file is picked at every boot | Hardware video decoding; rev6 screens | `build/dts/rg35xxh-video-engine.dtso`, [video-decode.md](video-decode.md), [services/panel.md](services/panel.md) |
| `sunxi-cedrus.ko` | Not built | **Added**: upstream Cedrus driver + 2 local patches + the LibreELEC VP9 / 10-bit series | Hardware video decoding | `build/06b-cedrus.sh`, `build/kernel/000*.patch`, `build/kernel/libreelec/` ([video-decode.md](video-decode.md)) |
| `v4l2-vp9.ko` | Not built | **Added**: the kernel's VP9 helper library, which the VP9 support in Cedrus needs | VP9 decoding | `build/06b-cedrus.sh`, installed under `kernel/drivers/media/v4l2-core/` |
| `usb_f_fs_xinput.ko` | Doesn't exist | **New**: generated copy of FunctionFS that accepts vendor class descriptors | Wired Xbox 360 controller mode | `build/06c-ffs-xinput.sh` |
| `uhid.ko` | Not built (`# CONFIG_UHID is not set`) | **Added**: the kernel's own uhid driver, unchanged | Bluetooth LE keyboards, mice and gamepads (HID over GATT) | `build/06e-uhid.sh` |
| `rfcomm.ko` | Not built (`# CONFIG_BT_RFCOMM is not set`) | **Added**: the kernel's own RFCOMM socket layer, unchanged | Microphones of Bluetooth headsets (HFP/HSP) | `build/06g-rfcomm.sh` |
| `snd_soc_sunxi_ahub_dam.ko`, `snd_soc_sunxi_ahub.ko`, `snd_soc_sunxi_machine.ko` | Disabled since its 6.19 kernel (the device tree still has the hardware) | **Added**: Allwinner's audio hub driver as MiniMyth2 maintains it + 1 local patch | HDMI sound | `build/06f-hdmi-audio.sh`, `build/kernel/hdmi-audio/` |
| `handtop-hdmi-5v.ko` | Not there; the HDMI port has no 5 V on battery | **New**: Handtop's own module | Many TVs and monitors stay invisible without the 5 V | `build/06h-hdmi-5v.sh`, `build/kernel/hdmi-5v/` |
| `btusb.ko`, `btintel.ko`, `btbcm.ko`, `btmtk.ko` | Not built (`# CONFIG_BT_HCIBTUSB is not set`) | **Added**: Linux drivers with ROCKNIX's patches and Realtek's firmware from Debian | USB Bluetooth adapters | `build/06i-usb-bluetooth.sh`, `build/kernel/usb-bluetooth/` |
| `rocknix-singleadc-joypad.ko` | ROCKNIX's build of rocknix-joypad `d02ed13` | **Replaced**: same source + a locking fix in the rumble path + the sticks' whole travel | A change of vibration strength could freeze the whole handheld; the outer part of a stick's push was cut off | `build/06d-joypad.sh`, `build/kernel/rocknix-joypad/` |
| U-Boot, `KERNEL`, all other modules, firmware | ROCKNIX's | Unchanged | | `build/02-extract-rocknix.sh`, `build/06-hardware.sh` |

Not kernel changes, for completeness: runtime settings written by `rg35xxh-hwinit` at boot (CPU and GPU governors, rfkill unblock, `rumble_enable`, LEDs, audio mixer; ported from ROCKNIX's quirk scripts, [rocknix-quirks.md](rocknix-quirks.md)), udev permission rules (`overlay/etc/udev/rules.d/`: uinput and LED for the input daemon, backlight, dma-buf heaps for video decoding), and the panel check that copies one of the two device trees ([services/panel.md](services/panel.md)).

## Details

### Boot and command line

ROCKNIX's `KERNEL` carries a built-in initramfs whose `/init` only knows ROCKNIX's own system image. `rdinit=/nonexistent` makes the kernel skip it and mount `root=` itself; ROCKNIX's initramfs has no `/root` directory to mount it on, so a 512-byte `rootfix.cpio` containing only that directory is loaded on top. Everything needed to mount the root is built into ROCKNIX's kernel, so no rebuild is needed. Cost: the unused initramfs stays in RAM (~7 MB). Full story: [boot-method.md](boot-method.md).

### Device tree: video engine overlay

`build/dts/rg35xxh-video-engine.dtso` adds the H616 video engine node (from Chen-Yu Tsai's upstream series) to ROCKNIX's DTB with `fdtoverlay` at image build time, for each panel variant the model's profile lists (`dtb-<variant>.img`, e.g. `dtb-regular.img` and `dtb-rev6.img` on the RG35XX H, `dtb-v2.img` on the SP and RG40XX V; `dtb-rocknix.img` keeps ROCKNIX's original tree of the default variant as a fallback, see [services/panel.md](services/panel.md)). One deliberate difference from upstream: **no `iommus` property**: with the IOMMU on for the video engine, the display engine faulted and the screen stayed black; the decoder uses contiguous CMA memory instead (`cma=256M`). [video-decode.md](video-decode.md).

### `sunxi-cedrus.ko` (added)

ROCKNIX's kernel has everything Cedrus needs built in but not the driver itself. `06b-cedrus.sh` enables `VIDEO_SUNXI_CEDRUS=m` on ROCKNIX's `.config` and builds it with:
- `0001-cedrus-add-h616-variant.patch`: the H616 compatible string (backported unchanged from the upstream series);
- `0002-cedrus-64-byte-stride.patch`: 64-byte aligned output stride, so the GPU (panfrost) imports decoded frames instead of rejecting them ("the blue video");
- then the LibreELEC series in `build/kernel/libreelec/` (VP9, 10-bit), described in [video-decode.md](video-decode.md).

Installed as `/usr/lib/modules/7.2.0/extra/sunxi-cedrus.ko`.

### `usb_f_fs_xinput.ko` (new)

The wired Xbox 360 controller interface needs a 17-byte class descriptor (type 0x21) that the kernel's FunctionFS rejects (it only knows 0x21 as the 9-byte HID descriptor). `06c-ffs-xinput.sh` generates a renamed copy of the kernel's own `f_fs.c` (filesystem `functionfs_xinput`, USB function `ffsxi`, exports dropped so it sits next to the built-in FunctionFS) that also accepts class descriptors on vendor-specific interfaces. The generator stops if `f_fs.c` changes upstream. Installed as `extra/usb_f_fs_xinput.ko`; used only by Wired Controller mode and Switch Controller mode over USB. [apps/external-controller.md](apps/external-controller.md).

The compiler maps the kernel source directory to `.` with `-ffile-prefix-map`. This keeps the header names in kernel warning messages readable without embedding the build host's absolute paths.

### `uhid.ko` (added)

BlueZ hands Bluetooth LE input devices (HID over GATT, "HoG": most current Bluetooth mice and keyboards, many gamepads) to the kernel through `/dev/uhid`. ROCKNIX's kernel is built without it (`# CONFIG_UHID is not set`), so such a device paired and connected but no input device ever appeared; bluetoothd logged `input-hog profile accept failed` on every connection. Classic Bluetooth HID goes through `hidp` (a module ROCKNIX does build), which is why classic mice, keyboards and the Xbox controller worked.

`06e-uhid.sh` builds the kernel's own `drivers/hid/uhid.c`, unchanged, out of tree against the ROCKNIX tree (ROCKNIX's `.config` stays untouched; the HID core it needs is built into ROCKNIX's kernel). It stops if ROCKNIX's config changes for UHID. Installed as `extra/uhid.ko`; loaded on demand: depmod lists its `devname:uhid` alias, systemd creates `/dev/uhid` at boot and bluetoothd's first open loads it. Three of the symbols it imports (`stream_open`, `hid_safe_input_report`, `__task_pid_nr_ns`) are used by no ROCKNIX module, so the build can't compare their versions; the kernel checks them when loading (it accepted the module on the device).

Tested 2026-10-28 (DDR4): a Bluetooth LE mouse works, as a mouse and its keyboard part; before, it connected but did nothing. After a restart, `/dev/uhid` existed, the module was loaded on demand and the paired mouse reconnected by itself.

### `rfcomm.ko` (added)

A Bluetooth headset's microphone only works in its call mode (HFP/HSP), and that mode is negotiated over RFCOMM. ROCKNIX's kernel is built without it, so headsets offered only music mode (A2DP) and bluetoothd logged `Unable to connect Hands-Free Voice gateway: socket(STREAM, RFCOMM): Protocol not supported (93)`.

`06g-rfcomm.sh` builds the kernel's own `core.c` and `sock.c` from `net/bluetooth/rfcomm/`, unchanged, out of tree. The serial port layer (`CONFIG_BT_RFCOMM_TTY`) is left out: BlueZ and PipeWire use sockets. It stops if ROCKNIX's RFCOMM setting changes. Installed as `extra/rfcomm.ko`; the first RFCOMM socket loads it (`bt-proto-3`). The sound itself goes over SCO, which ROCKNIX's kernel already has. How the microphone is used: [desktop.md](desktop.md#bluetooth-headset-microphones).

### `snd_soc_sunxi_ahub_dam.ko`, `snd_soc_sunxi_ahub.ko`, `snd_soc_sunxi_machine.ko` (added, HDMI sound)

On the H616 and H700, HDMI sound goes through the audio hub, for which the mainline kernel has no driver. ROCKNIX carried a port of Allwinner's (`sunxi_v2`) and disabled it when it moved to Linux 6.19, but its device trees still describe the hardware, the HDMI driver's sound side is built in, and the driver works as a module. So `06f-hdmi-audio.sh` builds MiniMyth2's current port out of tree and nothing on the boot partition changes. Origin and licence: [build/kernel/hdmi-audio/README.md](../build/kernel/hdmi-audio/README.md).

`0001-rates-and-playback-only.patch` changes two things:
- **Clock rates.** MiniMyth2 pairs the driver with a patch to the kernel's clock driver, which a module can't change. ROCKNIX's copy asked for half the rates inside the driver instead; so does ours.
- **No capture side.** The card listed a microphone that could not be opened.

The modules are installed as `extra/snd_soc_sunxi_*.ko` and udev loads them at every boot through their device tree aliases, with or without a display. To start once without them, add `module_blacklist=snd_soc_sunxi_machine,snd_soc_sunxi_ahub,snd_soc_sunxi_ahub_dam` to the `APPEND` line in `extlinux/extlinux.conf` on the boot partition.

The other patches make the audio interface wait for a working hub and DMA, then release them in reverse order. The hub gates its clocks after the sound card suspends and restores them before it resumes. It leaves reset deasserted to keep the open stream's settings.

The cards are called `HDMI` and `Codec` (the handheld speaker). Their numbers depend on probe order. At boot `rg35xxh-hwinit` sets the mixer on `Codec` by name before the desktop restores the user's volume and mute. Only this step has to finish before login. It retries briefly if the codec is late and logs failures in the service journal. The HDMI driver doesn't report whether a display is connected, so WirePlumber keeps the card's profile off (`51-handtop-hdmi.conf`) until Sound turns it on for a display that takes sound ([apps/sound.md](apps/sound.md#how-it-works)).

Tested 2026-12-28 on an RG35XX H (DDR4) with the modules loaded by hand, on a monitor and a Samsung TV: right speed and pitch at 48 and 44.1 kHz, through ALSA and PipeWire, with the speaker playing at the same time, and after unplugging and plugging in again. On 2026-12-29 also after a sleep.

### `handtop-hdmi-5v.ko` (new, HDMI 5 V on battery)

An HDMI source has to feed 5 V into the cable. Many displays report themselves only when they get it. On these handhelds it comes from the charger or from the power chip's 5 V booster, and the device tree switches the booster on only for USB host mode. So on battery a TV could stay invisible, whatever the cable ([evidence](../ports/evidence/rg35xx-h.md#hdmi-5-v)).

The module asks for the booster through the kernel's regulator framework, the way USB host mode does. The framework counts its users, so HDMI and USB can both want it. The device tree could do the same, but it is on the boot partition, where only a new image reaches it, and it would keep the booster on with a charger connected.

**When HDMI requests 5 V** (`logic.h`, tested by `tests/test_hdmi_5v.py`). USB can independently keep the booster on.

| Situation | 5 V |
|---|---|
| Charger detected | Release the request and stay off while connected and for 3 s from detection. A brief overlap is possible while the charger connects |
| Sleep or shutdown | Release the request before sleep or shutdown, with retries on error |
| No display | On for 0.1 s every 3 s, and for 1 s every 30 s |
| A display answers, or reports itself without the 5 V | Stays on |
| The display is gone for 3 s | Off, looking again. A TV that wakes up drops out for less |
| The first minute after the start, after waking up, after the charger is pulled, and after opening the Display app | On without a break |
| Battery at 6–14 % | Keep an uninterrupted connection only. After sleep or a charger change, reconnect the charger to recover a missing display |
| Battery at 5 % (Handtop shuts down) | Off |

**Why short looks.** Always on costs roughly as much as 27 points of brightness with nothing plugged in. A TV answers about 30 ms after the 5 V comes on, so 0.1 s is enough, and the 5 V is on for about 6 % of the time. The price: on battery a display appears up to 3 s after plugging it in, a slow one or an adapter up to 30 s. A TV in standby reports itself as plugged in, so the 5 V stays on, and so does the handheld ([no auto-sleep with HDMI connected](apps/power-menu.md)).

**Charger changes.** The worker remembers charger notifications even while paused. A notification between two offline readings can mean a brief insertion, so it starts the same 3 s settling period. A known removal after a steady charge switches back immediately. The AXP717 can report that removal twice, so one repeat within 200 ms with the charger still offline counts as the same removal. The module checks the charger again just before and after enabling and releases its request if the charger appears. Detection and switching take time. On the RG35XX H, even with this module absent, the stock USB driver enabled the booster and USB switch for 1.2 to 1.6 s during two of three charger insertions. Those readings cannot establish the direction of current.

**Safety.** This is Handtop's one exception to the [power chip rule](hardware-safety.md#6-power-states-and-radios). An unreadable charger or battery stops the request. A failed enable stops further attempts until the module reloads. The plug signal is read only while the HDMI driver's built-in I2S child is bound and locked. The HDMI sound modules are optional.

If release fails, the module tries three times, 20 ms apart. During normal operation it retries on the next check. If all three attempts fail before sleep, that suspend attempt is cancelled and retries continue while awake. Shutdown logs a persistent failure and proceeds. The module stays pinned while it owns a request. Switch it off and wait for `off` before unloading it.

- **Per model:** `rg35xxh-hwinit` loads it only when the model's profile has `outputs.hdmi_5v = true`. All models Handtop builds have it. It was tested on the RG35XX H; the others have the same booster and switch in their device trees, and testers check a TV on battery ([evidence](../ports/evidence/h700.md#hdmi-5-v)).
- **Look at it:** `cat /sys/devices/platform/handtop-hdmi-5v/state` (group video may write to `search` there: look for a minute). The kernel log has one line when a display is found and one when it goes.
- **Switch it off:** until the next start `echo 0 | sudo tee /sys/module/handtop_hdmi_5v/parameters/enabled`. For good, or when the handheld doesn't start: put the card in a PC and add `module_blacklist=handtop_hdmi_5v` to the `APPEND` line in `extlinux/extlinux.conf` on the boot partition.

Tested 2026-12-31 on an RG35XX H (DDR4), loaded by hand, on battery with a Samsung TV and a Hansung monitor: both found, also after replugging; the TV back about a second after waking up; off and on with its remote without losing the 5 V. Charger in and out three times: off within one or two samples of a log taken every 40 ms. No kernel errors.

### `btusb.ko` (added)

ROCKNIX's kernel has the driver of the built-in Bluetooth chip and none for USB adapters. `06i-usb-bluetooth.sh` builds ROCKNIX's patched `btusb` with its helpers for Intel's, Broadcom's and MediaTek's chips out of tree, unchanged; Realtek's helper (`btrtl`) is ROCKNIX's. The options (`build/kernel/usb-bluetooth/config.txt`) reach the C code through a generated header, so ROCKNIX's `.config` stays as it is. The step stops if ROCKNIX turns one of them on, or if a module or firmware file is missing. Installed under `extra/usb-bluetooth/`. Which adapters: [usb-bluetooth.md](usb-bluetooth.md).

### `rocknix-singleadc-joypad.ko` (replaced, rumble fix and stick travel)

The gamepad and vibration motor driver comes from ROCKNIX's separate [rocknix-joypad](https://github.com/ROCKNIX/rocknix-joypad) package; `06d-joypad.sh` downloads the exact commit ROCKNIX 20261001 builds (`JOYPAD_COMMIT`, checksum from ROCKNIX's `package.mk`), applies the patches in `build/kernel/rocknix-joypad/`, builds it for H700 and installs it **over ROCKNIX's file** (same path, `rocknix-joypad/rocknix-singleadc-joypad.ko`). Its imports are identical to ROCKNIX's build of the same source.

**The bug.** The kernel's memoryless force-feedback layer (`ff-memless`) calls the driver's play callback in atomic context: with the input device's event lock held and interrupts off, both when a program starts or stops an effect and from its own effect timer. The callback took the driver's mutex, which the driver's work item holds while it programs the PWM (`pwm_apply_might_sleep`). Usually nobody waits and nothing happens; but when the two meet, the callback sleeps in atomic context and the CPU deadlocks with the PWM still on: the motor keeps buzzing, input, Wi-Fi and SSH are dead, only a 10 s power cut helps, and the power chip can stay latched afterwards. A change of vibration strength is a "stop" and a "play" back to back, the most likely moment for the two to meet, so games whose vibration changes all the time hit it within minutes.

History: two freezes on 2026-10-28 (Mario Kart in Switch Controller mode over Bluetooth, then the stress test that pinned it down). It very likely also caused the earlier "infinite vibration" freezes in Wired Controller mode, which led to the input daemon's motor gate (fixed-length effects, ≤10 updates/s): the gate made it rarer but could not prevent it. The log-out freeze (2026-10-26) happened while the motor changed owners and may be the same bug; its cause was only inferred ([services/input-daemon.md](services/input-daemon.md)).

**The fix.** The callback only stores the new strength (`WRITE_ONCE`) and schedules the work item; the work item applies it under the mutex, as before. Also fixed: writing 0 to `rumble_enable` waited for the work item (`cancel_work_sync`) while holding the mutex that the work item takes.

**Tested** (2026-10-28, DDR4 RG35XX H, `tools/motor-stress.py` through the input daemon's normal path, with a 1 s heartbeat on the boot partition): with ROCKNIX's module the "randomslow" pattern (a new random strength every 0.5 s) froze the handheld after about 60 s. With the fixed module it ran all four patterns back to back without a problem: randomslow 5 min (599 changes), random 5 min (a new strength every 50 ms, 5953 requests; the daemon's gate turns that into ~10 changes/s), flip 3 min (two strengths alternating every 0.1 s) and on/off 3 min (motor on and off every 0.1 s): about 16 minutes, system idle throughout, no kernel warnings.

Worth reporting upstream to ROCKNIX (the same driver is used on their other devices with a motor).

**The sticks' whole travel** (`0002-report-the-whole-stick-travel.patch`). The driver scales each axis to 70 % and cut it at ±1800. Rolled around their edge, both sticks of an RG35XX H reported an exact square: 1800 straight, 1800 / 1800 on every diagonal. A round stick can only do that if its edge lies beyond the corners, so full output came well before the end of the push. The patched driver reports up to ±3000 (the ADC can't give more than about 2990) and says so as the axes' range; values below 1800 are unchanged. The input daemon recognises the range and still takes 1800 as full until the stick is calibrated ([services/input-daemon.md](services/input-daemon.md#stick-calibration)). A daemon from v0.6.5 with this driver takes 3000 as full: the sticks work, with less speed for the same push.

Measured with it on an RG35XX H (DDR4, 2026-12-31): the edge is at 2870–3000 straight and 3400–3950 on the diagonals for the left stick, 2830–2990 and 2600–3280 for the right one. So full output used to come at about 60 % of the push. The left stick reaches the end of the ADC's range straight on.

## Packaging (updates without reflashing)

The modules Handtop builds and the USB Bluetooth adapters' firmware (`build/pkg/modules.txt`) ship as one package, `handtop-modules-h700-<kernel>` (`build/pkg/build-platform-debs.py`, run by `09b`), pulled in by `handtop-platform-h700`. They only fit the exact `KERNEL` on the boot partition, which changes only by reflashing, so:

- `06-hardware.sh` writes `/etc/handtop/boot-abi` (platform, ROCKNIX release, kernel release, SHA-256 of `KERNEL`); ROCKNIX's DDR3 and DDR4 images carry the same `KERNEL` (checked 2026-11-18).
- The package's `preinst` refuses to unpack unless `boot-abi` names the `KERNEL` it was built for. The Update app doesn't get that far: on a card with another kernel it holds Handtop's packages and offers only Debian's updates, saying a new image is needed ([services/update.md](services/update.md)).
- On an upgrade it keeps the patched joypad driver being replaced as `/var/lib/handtop/modules/rocknix-singleadc-joypad.ko.previous`, for the recovery path (never ROCKNIX's original, which has the vibration deadlock).
- `postinst` only runs `depmod`; nothing is loaded. The new modules take effect at the next restart (`/run/reboot-required`).

Tested 2026-11-18 on a copy of the rootfs: installed and owned; an upgrade kept the previous joypad driver and asked for a restart; a package for another kernel was refused with nothing changed.

## Updating to a new ROCKNIX release

1. Set `ROCKNIX_VERSION` in `build/platforms/h700.sh` (the image checksums come from ROCKNIX's own `.sha256` files, `build/01-fetch-rocknix.sh`), and `JOYPAD_COMMIT` / `JOYPAD_SHA256` there from that release's `projects/ROCKNIX/packages/linux-drivers/rocknix-joypad/package.mk`.
   For a different `KERNEL`, verify the arm64 export table layout and update its digest and the `__ksymtab` and `__kcrctab` file offsets in `build/pkg/check-modules.py`. Check the stock joypad module digest in `build/pkg/build-platform-debs.py` too.
2. Check whether that release's rocknix-joypad has the rumble locking fix (merged upstream in November 2026) and reports the sticks' whole travel (not offered upstream yet). Drop each patch that is no longer needed. If both are there, retire Handtop's own build of the driver: remove `06d-joypad.sh` **and its call in `build/build-rootfs.sh`** and the patch, take `rocknix-singleadc-joypad.ko` out of `build/pkg/modules.txt` (the modules package then no longer replaces ROCKNIX's file, and `joypad=previous` has nothing to switch to: update [services/update.md](services/update.md) and the recovery tests), and re-test vibration.
3. `06b`–`06i` stop if a patch no longer applies, `f_fs.c` changed, ROCKNIX's UHID or RFCOMM setting changed, ROCKNIX enabled its own audio hub driver again or dropped it from the device tree, the device tree feeds the HDMI port itself or has no `boost` any more, ROCKNIX turned on the USB Bluetooth driver, or a symbol version differs; fix those before building an image.
4. Re-test on a device: video decoding, Wired Controller mode, vibration (`tools/motor-stress.py random 300`) a Bluetooth LE mouse or keyboard, HDMI sound, a TV on battery, a recording from a Bluetooth headset, and a USB Bluetooth adapter.
