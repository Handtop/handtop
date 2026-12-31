# Notifications

When Handtop shows a notification (a toast in the top right corner), what it says and who shows it. Read this before adding or changing one, and keep the table at the end up to date.

## Who speaks

1. **Each part speaks only for itself.** The part that looks after something announces it: Bluetooth says that a headset connected, Sound says where sound plays, Display says that a monitor went. None of them mentions another's subject.
2. **One event may show two notifications.** A Bluetooth headset that connects shows "QCY C1 connected" from Bluetooth and "Sound plays on QCY C1" from Sound. That is on purpose. A combined one would need one part to wait for the other and to know how it works, and would be wrong whenever only one of the two things happened.
3. **No waiting for each other.** A part shows its notification as soon as its own fact is certain.
4. **One rule per subject, without exceptions for the cause.** Sound says where it plays whenever that changes: headphones in the jack, a headset, a display or your own choice all look the same.
5. **No exception for the part's own window.** A notification comes whether or not its app is open. (Bluetooth's are left to Bluetooth Manager while that is open, because it shows its own.)

## When

- **Something changed that you may not have noticed, or that you did and want confirmed.** Not for what is on the screen anyway: volume and brightness have their bar ([services/osd.md](services/osd.md)), a new monitor opens the Display picker.
- **Only real changes.** What drops and comes straight back shows nothing. How long to wait for that is up to the part that knows the device: 1 s for USB, 1.5 s for Bluetooth, 4 s for a display after the charger or sleep, up to 5 s for a headset changing between music and call mode.
- **Nothing at login** for what was there already.
- **Once per event,** not again while it lasts ("Fully charged" once per charge, "Reduced sound quality" once per recording).
- **A newer one replaces the last about the same thing** (`notify-send -p`, then `-r`): the charger, where sound plays, a countdown.

## What it says

- **The title is the whole message,** short enough to read in passing: what it is about, then what happened. "QCY C1 connected", "Sound plays on headphones".
- **The second line only for something to know or do:** a name, "Battery 80%", "Unsaved changes on it may be lost."
- **Real names.** The device's or app's own name, not "a device" or "an app", as far as Handtop knows it, in any language. A website is named by its browser.
- **If something got worse, say why and when it ends:** "Chromium is using your headset's microphone. Full quality returns when it stops."
- **Say what to do** if there is something: "Vol+ turns it on.", "Plug in the charger."
- No icons, no sounds, no exclamation marks. The colours and the font come from the theme (`notify.*`, [theme-format.md](theme-format.md)).

## Questions and actions

- A notification can carry **one action, which happens when it is tapped.** The text says so: "Tap to open in Files". Start it with `notify-send -A "default=..." --wait`.
- **Ask only what Handtop can't find out itself,** and only once; keep the answer.
- **Not answering is an answer,** the harmless one: nothing changes. So a question never blocks anything and never comes back by itself.
- It says **where to change it later**.
- Anything with more than one choice, or that can't be undone, gets a window instead.

## How long and how loud

| Kind | Time | Urgency |
|---|---|---|
| Something changed | 4 to 5 s | normal |
| With a second line to read, or an action | 6 to 8 s | normal |
| A question | 12 s | normal |
| Work may be lost, the handheld will shut down | until tapped, or 6 s if there is nothing left to do | critical |

Only critical ones may vibrate, and only for the battery.

## What it costs

The handhelds have 1 GB of memory. Following something all the time is the job of a small shell script on a system tool's own event stream (`gdbus monitor`, `pw-metadata -m`, udev), never of a Python program that stays, and never by asking again and again. What takes more work runs for one event and ends.

Sound's follower as an example, measured on an RG35XX H: 1.4 MB of memory for both processes together, no processor time and one wake-up in 60 s without changes; 0.45 s on one core and 14 MB for each change it announces.

## All notifications

What happens in each case (what is said, when, and when not) is in the page of the part that shows it, and only there.

| From | Shows | Details |
|---|---|---|
| Bluetooth | `<name> connected` / `disconnected` | [services/device-notify.md](services/device-notify.md) |
| USB | `<type> connected` / `disconnected` | [services/device-notify.md](services/device-notify.md) |
| Files | SD card or USB drive inserted (tap: open in Files), removed, removed without ejecting | [apps/files.md](apps/files.md) |
| Sound | "Sound plays on …", "Reduced sound quality", "Play sound on …?" (tap: yes) | [apps/sound.md](apps/sound.md) |
| Display | "Monitor disconnected", the layout chosen, a mode the monitor didn't accept, a display that can't be identified | [apps/display.md](apps/display.md) |
| Battery | "Charging", "Charger unplugged", "Fully charged", battery low, the shutdown countdown, Battery saver on / off | [services/device-notify.md](services/device-notify.md), [apps/power-menu.md](apps/power-menu.md) |
| Input daemon | Re-center sticks, "Controls restarted" | [apps/recenter-sticks.md](apps/recenter-sticks.md), [services/input-daemon.md](services/input-daemon.md) |
| External Controller | A mode started or could not start | [apps/external-controller.md](apps/external-controller.md) |
| Reporter | What became of a report | [apps/reporter.md](apps/reporter.md) |
| Seasonal | A Christmas greeting | [apps/seasonal.md](apps/seasonal.md) |

Shown by mako. Its defaults are in `/etc/xdg/mako/config`, the current theme's settings in `~/.local/state/rg35xxh/theme/mako.conf`.
