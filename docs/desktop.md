# Desktop

## Decision: labwc (Wayland)

A stacking window manager with a traditional taskbar look, plus small separate tools for panel, launcher and power menu, styled to behave like a classic desktop.

### Why labwc over XFCE (X11)

- **Per-output scaling** — the 640×480 handheld screen and a 1080p HDMI display can each have their own scale. X11 has one global scale. Key for the HDMI use case.
- **Lighter** — estimated ~120–200 MB idle vs ~250–350 MB for XFCE on 1 GB RAM.
- **Fuller GPU use** — every frame composited on the GPU (Panfrost); no tearing; video frames can go to the screen without CPU copies.
- Wayland is the current standard; XFCE's Wayland support is incomplete.

Trade-off accepted: more setup work (panel, launcher, power menu, settings assembled from separate tools). Old X11-only apps run through XWayland.

### Why not Sway

Sway (ROCKNIX's default) is a keyboard-driven tiling WM — unsuitable for gamepad/mouse-only use.

## Hardware acceleration

- OpenGL/GLES via Panfrost (Mesa) for the compositor and GL apps (browser rendering, Moonlight).
- **Hardware video decode for Moonlight** (H.264/HEVC, up to 1080p60) via the Cedrus V4L2 stateless decoder — see [video-decode.md](video-decode.md). Handtop’s Videos app uses mpv with hardware decoding for H.264, HEVC and VP9.

## Bluetooth without blueman's tray: trade-offs

Since 2026-10-26 blueman's applet and tray no longer run all the time (they took ~55 MB of the
~1 GB; Handtop's own icon + watcher take ~1 MB). What that changes:

- **Pairing is started from the handheld.** blueman's pairing agent (PIN / passkey prompts) runs
  only while Bluetooth Manager is open. Pairing from the handheld's Bluetooth Manager works as
  before; a phone or PC that starts pairing *to* the handheld while the window is closed gets no
  prompt (and may fail). External Controller mode is not affected (it has its own agent).
- **No tray menu.** blueman's right-click menu (quick connect to recent devices, turn Bluetooth
  off, send files) is gone; the same things are in Bluetooth Manager (tap the icon). Already paired
  devices still reconnect by themselves (that is BlueZ / the device, not the applet).
- **Headphones and speakers** need trust to play sound when they reconnect by themselves
  with Bluetooth Manager closed. Handtop grants it when you pair them in Bluetooth Manager,
  and once to headphones and speakers you paired before v0.6.6 (not to blocked ones). Other devices
  keep their trust settings. You can take trust back in Bluetooth Manager.
  External Controller handles its own pairings.
- **No connection pop-ups** ("connected to …") from blueman's applet while the window is closed.
- **No receiving files over Bluetooth (OBEX)** while the window is closed (blueman's transfer
  service lives in the applet). Rarely used on a handheld.
- **Remembering "Bluetooth off" is now Handtop's job.** blueman's applet used to remember the
  on / off choice; bluetoothd alone switches the adapter on at every start (`AutoEnable`, its
  default). `rg35xxh-bluetooth --watch` saves the adapters that are off
  (`~/.local/state/rg35xxh-bluetooth-power`) and switches them off again at log-in, or when a USB
  adapter is plugged in, so they are briefly on. One counts as switched off when it stays off for
  4 seconds and Bluetooth hasn't just restarted, because every adapter is off for a moment then.
  External Controller modes don't count. Handtop checks the saved choices again when a mode ends.
- **It also names the adapters** after the handheld's model ("RG40XX V", from its profile), and a
  USB one "RG40XX V (USB)": that is what phones, PCs and Bluetooth Manager show. Only instead of the
  host name, never of a name you gave. The host name stays `rg35xxh` on every model.
- **The icon is a Waybar module, not a tray item**: it sits right after the input-mode icon,
  before Wi-Fi and Tailscale, and has no right-click menu.
- blueman's own tray icon is switched off in the gsettings defaults (`org.blueman.general
  plugin-list`: `!StatusIcon`, plus `!ShowConnected` and `!StatusNotifierItem`, which would load
  it again), so opening Bluetooth Manager does not add a second Bluetooth icon.

## Media keys and headphone buttons

Play / pause, next, previous and stop reach **Music, Videos and Chromium**, whichever window is in front. They come from three places:

- **Bluetooth headphones** (a tap on AirPods, the buttons of others): BlueZ's `mpris-proxy`, a user service, passes them to the player. Volume on the headphones works through PipeWire.
- **Media keys of a keyboard:** labwc runs `handtop-media` (`rc.xml`), which picks the player that is playing, else the first paused one, with `playerctl`.
- **The handheld's buttons:** Controls offers Play / pause, Next song and Previous song. They are those same keys.

**One proxy for each Bluetooth adapter.** AirPods send "next" and "previous" only over an adapter that has a player registered with BlueZ; without one, every press arrives as "play". Debian's `mpris-proxy` (5.82) registers players with the adapter it sees first, so on a [USB adapter](usb-bluetooth.md) a double press did nothing. BlueZ 5.86 added `--index`: `build/04f-mpris-proxy.sh` builds that newer version, `rg35xxh-bluetooth --watch` starts one for each adapter it sees (`handtop-mpris-proxy@hci0.service` in the user's session, under 1 MB each), and Debian's `mpris-proxy.service` stays off while ours is installed. Tried and dropped: udev starting them (`SYSTEMD_USER_WANTS`), which misses the adapters that are there before you log in. Two presses while the music is paused only start it again; the AirPods send "play" for that themselves.

The players offer themselves over MPRIS, the desktop's standard for this. Chromium does it on its own. Videos gets it from Debian's `mpv-mpris`, which mpv loads by itself. Music has its own (`src/media/handtop_media/mpris.py`): `mpv-mpris` runs GLib's main loop on its own thread, which in an app with a window is the window's loop, and closing Music then hung.

Not covered: AirPods don't report a bud taken out this way, and Moonlight has no MPRIS (the PC's player is what you want there).

## Headphones after a sleep

A sleep switches the Bluetooth adapters off and on, and headphones on your ears don't come back by themselves after that; AirPods do only when they come out of their case. So the headphones and speakers connected before the sleep are connected again: `system-sleep/handtop-resumed` has `handtop-bluetooth-wake` note them, and after waking starts `handtop-bluetooth-wake.service`, which waits for their adapter and tries up to twice. It skips forgotten or blocked devices, stops retrying a cancelled connection and uses only the latest sleep’s list. It does nothing for other devices (keyboards and controllers connect when you press a key) or while an External Controller mode is on. If you used the headphones with your phone meanwhile, they connect to the handheld as well.

## Bluetooth headset microphones

A Bluetooth headset has two modes and uses one at a time: music (A2DP, stereo, no microphone) and call (HFP, one channel, phone quality, with the microphone). An app only has to start recording: WirePlumber switches the headset to call mode, and back about 2 s after the app stops. This is WirePlumber's default (`bluetooth.autoswitch-to-headset-profile`), the way other desktops do it. The cost: whatever plays meanwhile sounds like a phone call.

Two things were missing (0.6.5 and earlier):
- **RFCOMM** in the kernel, over which call mode is negotiated ([kernel.md](kernel.md#rfcommko-added)).
- **Something to send.** On the RG35XX H the microphone delivers nothing usable unless the handheld is sending sound to the headset too, and an app that only records sends none. `52-handtop-headset.conf` keeps the headset's output running while it is in call mode, so silence goes out when nothing plays. In music mode nothing changes.

Tested 2026-12-29 on an RG35XX H (DDR4) with a QCY C1 and AirPods Pro, module loaded by hand:

| Recording | QCY C1 | AirPods Pro |
|---|---|---|
| Nothing sent, CVSD or mSBC | silence, noise or short bursts | silence |
| Silence sent, CVSD or mSBC | voice | voice |
| With the rule, an app that only records | voice (mSBC, chosen by itself), then back to music mode | the same |

Beeps after going back to music mode were heard four times out of four in the QCY. A tester got the same module working on an RG CubeXX with a JBL headset ([#78](https://github.com/Handtop/handtop/issues/78)).

## Session start and log out

Auto-login on tty1 starts labwc (`/etc/profile.d/zz-rg35xxh-session.sh`); **Log out** ends labwc, getty logs in again and a fresh session starts. labwc runs `/etc/xdg/labwc/autostart` in its own process group. Wayland clients (Waybar, applets, …) end with labwc, but the helpers that are not (input daemon loop, battery icon animation, Tailscale tray) would outlive it: so each autostart first stops the previous session's process group (its id is kept in `$XDG_RUNTIME_DIR/rg35xxh-autostart.pgid`; `SIGTERM`, then it **waits until the group is gone**, up to 5 s, then `SIGKILL`) and only then starts the new helpers, and resets the failed-start counter that `zz-rg35xxh-session.sh` uses (3 failed starts in a row leave a shell on tty1). It also leaves Screen off if the previous session ended in it ([apps/power-menu.md](apps/power-menu.md)). Found 2026-10-26: after a log-out the taskbar showed two Tailscale icons and two input daemons were running. The first fix stopped the old group without waiting, and the next log-out froze the whole handheld: the old input daemon died while the new one was taking over the gamepad and vibration motor. The wait, and the input daemon's clean exit and single-instance lock, are what prevent this; see [services/input-daemon.md](services/input-daemon.md#stopping-restarting-one-instance) before changing either. As labwc exits, `/etc/xdg/labwc/shutdown` stops Debian's `thunar.service` (Thunar's D-Bus daemon), which would otherwise fail when the display goes away.

If labwc exits during a handover, the next autostart waits up to 10 s for the lock on `$XDG_RUNTIME_DIR/rg35xxh-autostart.lock`. Each script checks that its own labwc is still running before stopping the old group and again before recording its own. This keeps a late script from stopping a newer session or starting a second set of watchers. If the lock times out or the old group stays alive for another second after `SIGKILL`, getty retries under the same failed-start limit.

## Home folders and samples

**Downloads**, **Pictures**, **Videos** and **Music** use English names in every language.
A new image already has the folders. After an update the systemd user service
`handtop-user-dirs.service` runs Debian's `xdg-user-dirs-update` when the user manager starts.
It uses `LC_ALL=C` and puts `/etc/xdg/handtop` first in its own `XDG_CONFIG_DIRS` to select
just these four defaults. Debian's original configuration stays in place. This also works with
a personal labwc autostart script. Handtop's labwc session runs its shell script and doesn't
start the XDG autostart target, so Debian's autostart entry doesn't run a second copy.

To change a location, edit `~/.config/user-dirs.dirs`. If you delete one of the folders, the
next run points its entry at your home directory and leaves the folder deleted. A regular file
with the same name is left alone. Videos and Music always use `~/Videos` and `~/Music` and create
them again when they start, so those two come back once you open the app.

New images include **Fractal** and **Game of Life** clips in H.264, HEVC and VP9, Mozart's
**Piano Sonata K. 545, I. Allegro**, a photo of the RG35XX H and the Pocket and Signal wallpapers.
Edit, move or delete them like any other files. Updates leave them alone. The build copies
them after it resets the image home in `10-image.sh`. The six 30-second clips are stored in
`assets/samples/Videos`. Run `bash tools/sample-videos.sh` on a build host with FFmpeg,
libx264, libx265 and libvpx to regenerate them.

## Shell components: Waybar + nwg-drawer + wlogout

| Role | Tool | Notes |
|---|---|---|
| Panel | **Waybar** | Bottom taskbar, classic-desktop styling: open windows, clock, battery, tray |
| Launcher | **nwg-drawer** | Full-screen app icon grid — usable with mouse/D-pad (type-to-search launchers rejected: no keyboard) |
| Power menu | **wlogout** | Full-screen large buttons: Sleep, Restart, Shut down / Battery saver, Log out. Opened by Power (tap) |
| Notifications | **mako** | |

Chosen over LXQt-on-labwc (heavier) and sfwbar (smaller community) for low RAM and gamepad-friendly large targets.

### Session details (implemented)

- Boot → getty auto-login on tty1 → labwc. Logging out restarts the session; after 3 failed starts a shell is left on tty1.
- System-wide defaults in `/etc/xdg/` (labwc, waybar, mako, foot, kanshi); per-user overrides go in `~/.config/`.
- Normal windows open **maximized** (640×480 screen); dialogs keep their size.
- Panel: **Apps** (launcher; blue block with a pixel-art 3×3 app grid) · open windows · input-mode icon · Bluetooth icon · tray (Wi-Fi, Tailscale; pixel-art icons from `tools/icons`) · battery · clock · power (red pixel-art power symbol on the bar, opens the power menu). Even gaps: 8 px between status icons, 12 px around the battery / clock text. Volume and brightness show in the pop-up bar ([services/osd.md](services/osd.md)).
- Launcher: `rg35xxh-drawer` (4 columns at 640 px wide, wider grids sized from the rendered theme; 56 px icons, no categories/file search). Power menu: `rg35xxh-power-menu` ([apps/power-menu.md](apps/power-menu.md)). Theme: [apps/theme.md](apps/theme.md).
  At 720 px, Glass, Pocket and High contrast use four columns with reduced vertical tile spacing, and the other built-in themes use five. The column count comes from a cell width budget in the rendered CSS, so opening Apps takes no GTK sizing probe and installing apps cannot change the count. A missing budget uses the wide-screen fallback and logs the reason to stderr.
- Physical keyboard: Super+D apps, Super+Enter terminal, Super+E files, Super+X power menu, Alt+F4 close, Print screenshot.
- **Waybar is kept running** by `rg35xxh-waybar` (labwc autostart): when Waybar exits, it is started again in the current theme after 1 s (the wait doubles up to 60 s while it keeps exiting within 10 s, so a Waybar that cannot start does not spin), and the loop ends with the session. Each exit is logged with its status in `waybar.log`. Added in v0.3.9 after the taskbar was gone on every screen once (2026-11-06, an HDMI layout change; Waybar 0.12 can crash when the screen its bar is on goes away, though the log from that boot was lost). `rg35xxh-theme` then only stops Waybar and lets the loop start the new one, so there are never two taskbars.
- **No xdg-desktop-portal**: it delayed Waybar startup (portal activation timeouts) and is only needed for screen sharing/Flatpak; GTK apps use their own file dialogs.
- Audio: on a fresh system the handheld's speaker and displays start at 100 %, everything else (headphones, headsets) at 40 % (`50-rg35xxh.conf` and `handtop-volume.lua`, [apps/sound.md](apps/sound.md#how-it-works)); the codec DAC and Line Out volumes are set to 100 % by `rg35xxh-hwinit`.
- Muting the handheld's own output uses the codec's **Line Out** switch (`/etc/alsa-card-profile/mixer/paths/analog-output-speaker.conf` and `-headphones.conf`, Debian's files with small additions). PipeWire muted with the **Speaker** switch, and switching off the last output also powers down the DAC (kernel power management), which stops the sound transfer: Music and mpv stood still at 0:00 and a 3 s file never ended. Line Out isn't part of that power management: playback goes on (measured 2026-12-31 on an RG35XX H, DDR4: 97,072 frames in 2 s while muted). The Speaker switch is still used to turn the speaker off while headphones are plugged in. Rejected: muting in software, which reaches the sound 50 to 80 ms late, so a muted speaker could be heard for a moment after pulling the headphones; and PipeWire's `api.alsa.soft-mixer`, which by its source would leave the speaker off after unplugging headphones.
- Memory: zram swap (50 % of RAM, zstd, priority 100; at shutdown only the swap is turned off and the module stays loaded, `zramswap.service.d/10-handtop.conf`) plus a 2 GB swap file `/swapfile` on the SD card (priority 10, created on first boot by `rg35xxh-swapfile`). Chromium flags in `/etc/chromium.d/50-rg35xxh`; uBlock Origin Lite and enhanced-h264ify (YouTube in H.264, so the VPU decodes it: [video-decode.md](video-decode.md)) force-installed by policy (`/etc/chromium/policies/managed/extensions.json`, downloaded on first launch). Both go in one file: Chromium does not merge a list policy that is set in two files of the same directory, so a second file would drop one of the two.
- Component logs are in `~/.local/state/session/*.log` and labwc logs to
  `~/.local/state/labwc.log`. At login, labwc and the helpers that start with a fresh log
  move their prior log to `.log.old`, keeping one copy. A failed labwc start retried
  by getty keeps that copy. Input, theme, low-power, low-battery and auto-sleep logs
  continue to append across sessions.

## Core use

| Need | Decision |
|---|---|
| Remote desktop to PC | **Moonlight** (PC runs Sunshine). Hardware decoding: 1080p60 HEVC smooth on 5 GHz Wi-Fi. [Moonlight player order](services/input-daemon.md#moonlight-player-order) |
| Parsec | **Not possible** — no Linux ARM64 client |
| External display | mini HDMI, per-output scaling, Display app ([apps/display.md](apps/display.md)) |
| Keyboard/mouse | USB (host port, hub OK) or Bluetooth, alongside the gamepad controls |
| On-screen keyboard | Custom, D-pad navigable, English only (see [services/on-screen-keyboard.md](services/on-screen-keyboard.md)) |
| CJK text | **Display only** (Noto CJK fonts). No input method |

Moonlight starts at your handheld's screen resolution and 60 FPS when you have no saved stream preset.
That's 640×480 on the RG35XX H, RG35XX SP and RG40XX V, and 720×720 on the RG CubeXX.
Moonlight picks the bitrate for that resolution and frame rate and defaults to Auto for the video codec and decoder.
For an external monitor, open Moonlight's **Settings** and choose a larger **Resolution**.
Moonlight keeps your saved settings when you reopen it.

## App list

Selection rule: light apps for 1 GB RAM; Qt apps preferred where equal, since moonlight-qt already loads Qt.

| Purpose | Package(s) | Why |
|---|---|---|
| Remote desktop | `moonlight-qt` (official Moonlight Cloudsmith repo, debian/trixie arm64), started by `handtop-moonlight` so the built-in gamepad doesn't take a silent player slot ([details](services/input-daemon.md#moonlight-player-order)) | Core use case |
| Browser | `chromium` + uBlock Origin Lite + enhanced-h264ify | Smoothest browser tested on this device (see below). Heavy browsing → use the PC via Moonlight |
| File manager | `thunar`, `udisks2`, `gvfs`, `exfatprogs`, `dosfstools`, `eject` | Light, Wayland-capable, familiar. Other drives (TF2 card, USB sticks) mount with a tap — see [apps/files.md](apps/files.md) |
| Terminal | `foot` | Lightest Wayland terminal; stable app_id `foot` for copy/paste detection |
| C and C++ toolchain | `build-essential` | Compile programs in Terminal with GCC, G++ and Make. Includes C and C++ development libraries and Debian build tools. |
| Text editor | `mousepad` (GUI), `micro` + `nano` (terminal) | Simple; micro supports mouse and Ctrl+C/V |
| Python | `python3`, `python3-venv`, `pipx` | System pip is blocked by Debian; use venvs |
| SSH | `openssh-client`, `openssh-server`, `tmux`, `mosh` | SSH server off by default; Apps → **Enable SSH** ([apps/enable-ssh.md](apps/enable-ssh.md)) sets your own password and turns it on. tmux/mosh survive dropped connections |
| Networking | `network-manager`, `network-manager-gnome` (nm-applet) | Wi-Fi from tray; `nmtui` fallback |
| VPN | `tailscale` (official repo pkgs.tailscale.com, debian/trixie) | Reach the device / PC from anywhere; see [apps/tailscale-login.md](apps/tailscale-login.md) |
| Sound | [Sound](apps/sound.md), `pavucontrol` behind its Advanced button | Outputs, microphone, volume per app. Taskbar button: `handtop-sound-status` (Waybar `image#sound`; `--watch`, 1.4 MB, also shows where sound plays now) |
| Bluetooth | `bluez`, `blueman` | Taskbar icon: `rg35xxh-bluetooth` (Waybar `image#bluetooth`, Handtop pixel icons: off / on / connected; `--watch` follows BlueZ over D-Bus, ~1 MB, and shows a toast when a device connects or disconnects). Click: Bluetooth Manager (blueman), with blueman's applet (pairing agent) running only while it is open. Replaced blueman's always-running applet + tray (~55 MB) on 2026-10-26; trade-offs below |
| Audio | `pipewire`, `wireplumber`, `pipewire-pulse`, `pavucontrol` | |
| Clipboard | `wl-clipboard` | Required by L3/R3 copy/paste |
| Brightness / volume | `brightnessctl`, `wireplumber` (`wpctl`) | Used by F + Vol and Vol keys; the pop-up bar is Handtop's own `rg35xxh-osd`, see [services/osd.md](services/osd.md) |
| Screenshots | `grim`, `slurp` | |
| Viewers | `ristretto` (images, "Image Viewer"), `qpdfview` (PDF), `mpv` (video, VPU decode — see [video-decode.md](video-decode.md); Handtop controls and buttons in [apps/videos.md](apps/videos.md)), `imv` (hidden second choice for images) | Ristretto since 2026-11-17: GTK3, so it follows the theme, has a thumbnail strip and big toolbar buttons; imv has no interface to browse with. The strip needs `tumbler` (only a recommendation of Ristretto, so listed itself since v0.4.1); it also gives the File Manager picture thumbnails |
| Games | [Doom](apps/doom.md) | One hub for Freedoom, controller setup and three games that need your own data files. Updated cards can install the games from Debian. |
| Media apps | Handtop's **Videos** and **Music** (`src/media`, libmpv through `python3-mpv`) | [apps/videos.md](apps/videos.md), [apps/music.md](apps/music.md) |
| Archives | `xarchiver` | |
| System | `htop`, `git`, `zram-tools`, `systemd-timesyncd` | zram = compressed RAM swap |
| Fonts | `fonts-noto-core`, `fonts-noto-cjk`, `fonts-noto-color-emoji` | CJK and emoji rendering |

Locale `en_US.UTF-8`. The timezone starts at UTC. Choose yours in [Apps → Date & time](apps/datetime.md).

Heavy web browsing is the expected weak point (1 GB RAM).

### File associations

Images open in Ristretto: `/etc/xdg/mimeapps.list` makes it the default for the image types, with
imv second (both are installed and both list the types, and without the list GIO picked imv).

`/usr/local/share/applications/mpv.desktop` is a full entry — `Exec=mpv -- %U`,
an icon, and the video and audio types it handles — with `NoDisplay=true`: it
is the handler for those types and stays out of the drawer.

Two caches decide whether GIO knows that:

- `/usr/share/mime/mime.cache` (shared-mime-info) holds the content types,
- `/usr/local/share/applications/mimeinfo.cache` (desktop-file-utils) holds
  which application handles which type.

Without them GIO can still guess the type of a file but cannot map it to an
application, so Thunar has no handler and falls back to running a literal `%U`
("missing exec"). The image build refreshes both (`build/05-configure-base.sh`);
an in-place update of the overlay has to do the same.

## Browser choice (v0.1.3)

Tested 2026-10-17 on the device: fresh profile per browser, 20 s of scrolling on Wikipedia and on naver.com (ad-heavy), scored 1–5 by hand, CPU and free memory measured during the scroll.

| Browser | Score (wiki / naver) | CPU | Free RAM |
|---|---|---|---|
| Firefox ESR 153 + uBlock Origin (until v0.1.2) | 2 / 1 | 88 % / 90 % | ~210 MB |
| Firefox + uBlock Origin Lite | 2.5 / 1.5 | 83 % / 77 % | 196–308 MB |
| Firefox, no ad blocker | 2.9 / 2 | 64 % / 69 % | 232–300 MB |
| Epiphany (WebKitGTK) | 2.7 / 2.7 | 39 % / 60 % | 324–456 MB |
| Chromium 155, no ad blocker | 3.5 / 3 | 43 % / 37 % | 374–463 MB |
| **Chromium 155 + uBlock Origin Lite** | **4 / 3** | **38 % / 40 %** | **379–434 MB** |

Earlier rounds showed Firefox's rendering path (GPU/CPU WebRender, Wayland/X11), CPU governor, smooth scrolling and frame rate made no noticeable difference; full uBlock Origin alone took 110–270 MB in Firefox's extension process.
