# Display

External display over mini HDMI and the **Display** app (`rg35xxh-display`). Verified 2026-10-08 (hot-plug, 1080p60) and 2026-10-21 (mode list, 240 Hz).

## How it works

- Works with hot-plug: a 1080p monitor came up at 1920×1080 60 Hz, scale 1; taskbar, pointer and windows all fine. Sound over HDMI: a new display that takes sound is asked about once, after the picker has closed ([sound.md](sound.md)).
- kanshi profiles: `handheld` (DSI-1 only, runs `rg35xxh-display apply`), `docked` (HDMI-A-1 + DSI-1, runs `rg35xxh-display connected`).
- **Display app** (`rg35xxh-display`, one drawer entry "Display"; replaced the three "Display: …" entries in 2026-10). On connect it opens on the **handheld** as a layer-shell overlay; while it is open only the handheld screen is on (flag `$XDG_RUNTIME_DIR/rg35xxh-display-picker`), so the pointer cannot end up on the monitor. A 5 s countdown, restarted by any pointer movement or key, then keeps the saved layout. Clicking stops the countdown. A layout card, resolution, refresh rate and rotation only select: while anything differs from what's in use, the hint names it ("Not applied yet: …") and **Close** becomes **Cancel** and **Apply**. Apply uses the selection; a changed mode or rotation is tested first (below), and on **Keep** the layout follows and the app closes. Cancel, Escape or the countdown leave everything as it was. With the default controls the D-pad and the stick move the pointer, A is a left click, L1 is Escape (cancel) and R1 is Enter (apply); a keyboard's Left and Right keys move the selection between cards. B is a right click: on the picker it acts on what is under the pointer like A does, so B over **Apply** applies. Unplugging closes it. Drawn with cairo (pixel-art illustrations of each layout), takes its colours from the current theme (`display.*`, [theme.md](theme.md)); `--preview FILE` renders it to a PNG in the current theme. The picker fills the internal output named by the device's display profile. Wider screens give the cards and lists more room, and taller screens show more rows. Previews use the running panel size or the profile size when the panel is unavailable.
- Layouts (`~/.config/rg35xxh/display-mode`, also `rg35xxh-display set monitor|extend|mirror`):
  - **monitor** (default): handheld screen off (backlight off too). Pressing X turns it on as a full-screen keyboard panel — see [the on-screen keyboard](../services/on-screen-keyboard.md).
  - **extend**: the handheld sits below the monitor, centred at x = (monitor width − handheld width) / 2, at least 0, and y = monitor height. The pointer crosses the shared part of the monitor's bottom edge. Both sizes use layout coordinates, dividing mode dimensions by scale and swapping them at 90° or 270°. A 4K monitor at scale 2 occupies 1920×1080 in the layout. In that layout the RG35XX H goes at 640,1080 and a 720-pixel-wide panel at 600,1080. At 1080p60 and scale 1, a 90° monitor is 1080×1920 and the RG35XX H goes at 220,1920. A hardware check on 2026-11-02 with a 1080p monitor at `--scale 2` confirmed the pointer crossed a 960×540 layout with the handheld at 160,540.
  - **mirror**: both outputs share the same origin. The handheld uses its preferred mode, and the monitor uses the handheld's logical resolution when it offers a matching mode, at the rate closest to 60 Hz (a TV that also lists 75 Hz dropped out a second after each switch to it and connected again). On an RG35XX H this is 640×480. The external orientation is Normal and the Rotation row reads **Not used in Mirror**. Extend and Monitor only restore the saved orientation or, if the monitor has no saved rotation, the orientation it used before Mirror in this session.
- **Resolution / refresh rate** lists the available modes and marks the recommended combination: the display's own preferred mode or, on a 4K screen, 1920×1080 at 60 Hz, which is smoother on the H700 and easier to read. The preferred mode stays the default there and is marked "native". The app uses the listed refresh rate to three decimal places, such as `1920x1080@239.998Hz`. A 1080p 240 Hz hardware check on 2026-10-21 measured a 570 MHz TMDS / TCON clock, compared to 148.5 MHz at 60 Hz.
- **Rotation** offers Normal, 90°, 180° and 270°. The angles are counterclockwise. The row shows the current orientation for a monitor without a saved rotation. Keeping a resolution or refresh rate by itself preserves that orientation.
- **Test** is available after a change to the mode or rotation, and tries it without closing the app. The monitor turns on apart from the handheld at x = 4000. The app reads `wlr-randr --json` and offers **Keep** on the handheld only if the monitor's identity, mode and transform match. On a mismatch, the app shows “Couldn't apply this rotation” and restores the previous pair. Aim with the D-pad or the stick and keep the setting with A or a left click. B (a right click, even over **Keep**), L1 or Escape, or **Switch back** cancels. After the 15-second deadline, the handheld-only picker returns. Closing it brings back the previous mode and orientation. The deadline uses a monotonic clock, and compositor and notification commands have time limits. Unplugging, replacing the monitor or ending the session during confirmation discards the test.
- **Saved settings** are keyed by make, model and serial in `~/.config/rg35xxh/display-modes.json`. New entries have a `mode` field and an optional `transform` field, for example `{"mode": "1920x1080@60.000", "transform": "90"}`. A legacy string such as `"1920x1080@60.000"` still supplies a mode. Each field is validated independently. When the transform is absent, Handtop preserves the compositor's current orientation. Keeping a setting replaces the file atomically and preserves the other monitors' entries.
- **Pointer speed per screen**: after each layout change the tool writes the enabled outputs and a speed factor based on the monitor's layout diagonal divided by the handheld panel's diagonal (1080p ≈ 2.75 on the RG35XX H) to `$XDG_RUNTIME_DIR/rg35xxh-pointer-layout`. The input daemon follows the pointer over that layout (its own relative motion, clamped like wlroots) and scales the stick / D-pad speed by the factor of the screen it is on (`display_speed_scale` in `input.conf`, 0 = off). It moves the pointer to the layout's top-left corner when a two-screen layout starts, so the estimate starts exact; its virtual mouse has no libinput acceleration (labwc `rc.xml`), so the estimate stays exact. Motion from other mice is not seen.

## Wallpaper on each screen

[Theme](theme.md) chooses a wallpaper separately for every enabled output. A 1080p display
turned 90° gets a 1080×1920 composition. A 4K display at scale 2 uses the same layout as
1920×1080, with the PNG drawn at the Wayland buffer scale so it reaches all four edges.
Extend keeps the handheld composition on the panel. Mirror uses the actual shared size
and Normal rotation. Pixel-art themes use whole-number zoom and nearest-neighbour sampling.

The session helper reads the active modes from `wlr-randr --json` after layout changes,
including hot-plug, opening and closing the picker, testing or reverting a mode, and showing
or hiding the keyboard panel. Rendering runs in the background, so the 15-second test timer
and pointer setup can proceed. Screens whose image and size stay the same keep their client.

## Default mode, the layout check, notifications (v0.3.9)

Found 2026-11-06 on a 1920×1200 monitor: the Display app listed nothing above about 1600 wide, Monitor only left the monitor at 1920×1200 with **no taskbar and a slow pointer**, and the input daemon's log showed an empty pointer layout (`[] -> x1.00`). The monitor's preferred mode was most likely beyond what the H700's HDMI accepts (1920×1200 at 60 Hz needs a slightly higher pixel clock than 1080p), so it was missing from the mode list; v0.3.8 still asked for it with `wlr-randr --preferred`, and the monitor ended up in a mode outside the list, which none of the code that reads the list could handle. Not reproduced on that monitor yet; the fixes below are made to hold whatever the exact cause.

- **Default mode**: the monitor's preferred mode if it is listed; otherwise the largest listed mode, at the refresh rate closest to 60 Hz, among the modes with the screen's own shape (from its physical size in the EDID; a 16:10 screen gets 1680×1050, not a stretched 1600×1200). The default mode is set explicitly from the list (`--mode WxH@RHz`), never with `--preferred`.
- **Check after every layout change** (`check()`) verifies the resolution, any requested refresh rate and the rotation. If the rotation fails, Handtop tries Normal once. It checks the fallback mode against its own size and rate. If the monitor cannot mirror the panel size, Handtop returns to the handheld screen and shows a notification.
- **Monitor only** switches off the panel in the same request that sets the verified monitor mode. A failed request or missing monitor brings the panel back on. Layout changes run one at a time through the final check and pointer update so an older change cannot overwrite a newer one.
- **Pointer layout**: retried for up to 3 s when no output is on with a known mode, and never written empty; the input daemon also ignores an empty layout and keeps its speed (`daemon.py`, tests in `test_daemon.py`).
- **Notifications** (`makoctl reload` after each layout change): mako 1.10 keeps a toast on the screen it opened on. When that screen went away (the resolution "Keep" toast opens while only the handheld is on, then the picker closes and the handheld goes off), the toast stayed frozen on the monitor at the handheld's top-right corner (x = 632, so it looked like the left side), long after it expired, and new notifications never showed. Reproduced 2026-11-06 on the Hansung; `makoctl reload` cleared it and new toasts showed top-right on the monitor.
- **One toast after the picker closes** shows the applied layout and mode when you chose a layout or kept a setting. A rotated monitor also shows the applied angle, for example “Extend · 1920x1080 @ 60 Hz · rotated 90°”. The toast waits 2.5 s for HDMI to sync and stays visible for 5 s.
- **Log** entries in `~/.local/state/session/display.log` include each layout change, whether the picker is open and each output's state, current mode, transform and mode list summary. Test and fallback read-backs are logged too. Only standard connector names appear in the log. Other output names are shown as `other`. The log is kept across sessions and trimmed past 256 KB.
- **A display that drops with the power** (the charger pulled or plugged in, or the handheld waking up) comes back without the picker and without a toast. See below.
- **Monitor unplugged**: a toast says the picture is back on the handheld screen ([../services/device-notify.md](../services/device-notify.md#monitor-unplugged)).
- **Taskbar**: Waybar runs under `rg35xxh-waybar`, which restarts it if it exits ([desktop.md](../desktop.md#shell-components-waybar--nwg-drawer--wlogout)).

## On battery

Many TVs and some monitors only report themselves when the handheld feeds them 5 V. Without a charger the HDMI port has none of its own, so Handtop looks for a display with short pulses ([kernel.md](../kernel.md#handtop-hdmi-5vko-new-hdmi-5-v-on-battery)):

- A display you plug in appears within about 3 seconds, most adapters and slow displays within 30.
- In the first minute after the start, after waking up, after pulling the charger and after opening the Display app it appears at once.
- At 6–14 % battery Handtop keeps an uninterrupted connection but stops looking for displays. If the picture disappears after sleep or a charger change, plug the charger back in. At 5 % Handtop switches off HDMI power from the battery and shuts down.
- **Unplug the cable when you're done.** A TV in standby still counts as connected: the 5 V stays on and the handheld doesn't go to sleep by itself.
- Tested on the RG35XX H. If a TV doesn't show up on battery on another model, connect the charger, and please send a report (Apps → Reporter).

## A display that can't be identified

A display sends its name and resolutions through separate wires in the cable. If the name is missing, Display still offers the modes the monitor reports. It mentions basic resolutions only when the list stops at 1024×768 or below. Try another HDMI cable. Without a readable EDID, HDMI sound is unavailable.

When the make and model are both missing or unknown, Display always opens the picker on connection. You can test and keep a mode and rotation for this use. Display leaves saved settings alone because another monitor can use the same connector.

In every case seen since the HDMI port has its 5 V on battery it was the cable: another one identified the same monitor at once. The ID is read when the display is plugged in, so after changing the cable there is nothing else to do. Handtop doesn't try again by itself; if displays stay unidentified with a good cable, please send a report.

## A display that drops for a moment

HDMI loses its 5 V for a moment when the charger is pulled, and the whole port while the handheld sleeps. Some TVs then drop off and come back within a second or two. Opening the picker each time took the picture away for five more seconds. A quick replug by hand must still open it: it is a shortcut to the Display app. So the cause decides, not the length of the gap.

`rg35xxh-display connected` sets the saved layout up again at once, with no picker, when all of this is true:
- it is the display that was in use in this session (make, model and serial);
- the charger was plugged in or out, or the handheld woke up, less than 5 s before the display left, or less than 10 s before it connected again if kanshi never saw it leave;
- it was back within 10 s.

"Monitor disconnected" then waits up to 4 s and only shows if the display stays away. Everything else opens the picker as before: a replug, another display, docking with charger and display together, a display that takes longer.

The times come from two files in `/run`, in seconds since boot with sleep included: `rg35xxh-charger-changed`, written by `rg35xxh-device-notify` at every change of the charger, and `handtop-resumed`, written by `/usr/lib/systemd/system-sleep/handtop-resumed` before the session runs again. The display in use is noted in `$XDG_RUNTIME_DIR/rg35xxh-last-display.json`. A missing or unreadable file means "no such event", so the picker opens. The log says `same display back after the charger` (or `sleep`).

**Exception:** replugging the same display by hand within a few seconds of pulling the charger or waking the handheld doesn't open the picker; the app does.

Tested 2026-12-29 on an RG35XX H (DDR4) with a Samsung 4K TV that drops both ways: back in about a second after pulling the charger and after a sleep, with no picker; replugging opened the picker. On a Changhong 4K TV, which doesn't drop, nothing changes.

**Plugging in while Display is open.** The picker refreshes its modes for the connected display, keeps the picture on the handheld and tells Sound. A connection that arrives while the window closes is handled after it closes.

**Unplugging while Display is open.** The picker closes. If the display returns within 5 s and kanshi misses it, Display handles the connection itself. If it stays away and kanshi missed the unplug, Display reapplies the handheld layout and tells Sound once. This gives kanshi a chance to see the handheld layout before the next plug.
