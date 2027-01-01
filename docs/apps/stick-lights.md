# Stick lights

The coloured lights around the sticks, on models whose profile has `outputs.rgb_leds` (RG40XX V and RG CubeXX). **Controls → Advanced → This handheld → Stick lights** sets them; other models don't show the page. They are off until you switch them on.

**Not tried on a handheld yet.** The messages are the ones three other systems send to the same models ([below](#what-other-systems-do)). What a tester can find out: [To check](#to-check-on-a-handheld).

## Settings

| Setting | What |
|---|---|
| Lights | on or off |
| Effect | **Steady**; **Breathing** slow, medium or fast; **Colour change** (the whole ring goes through the colours); **Rainbow** (the colours run around the ring) |
| Colour | one for each stick, for Steady and Breathing: nine to pick from, or **…** for any other |
| Speed | 1 to 100, for Colour change and Rainbow, which bring their own colours |
| Brightness | 5 to 100 % |
| Red on low battery | below |

A change is on at once, without a trial. It belongs to the handheld: every profile has it, and it is back after a restart. Screen off cuts power to the lights. The kernel should do the same during sleep, which still needs checking on both models. The drawing on the page imitates the effect; its timing is not the lights' own.

The lights use battery while they are on. The effects cost the handheld's processor nothing: the lights have a small controller that runs them.

### Red on low battery

The lights breathe red slowly at the level of the low-battery warning and go back once you charge. It is the same value, not a copy: `LOW_BATTERY_WARN_PCT` in `/etc/rg35xxh/power.conf`, 10 % unless you change it. 0 turns the warning and the red off ([power-menu.md](power-menu.md)). If the lights are off, they stay off. The battery watcher sends changes in the background and retries a failed request on its next check. Warnings and shutdown never wait for the lights.

## How it works

`handtop-stick-lights` (root, `/usr/local/sbin`) is the only program that talks to the lights:

- **Power:** the LED `rgb:kbd_backlight`, really the GPIO PI7. Without it the lights are dark and their controller forgets what to show.
- **What to show:** one message over the serial port `5001400.serial` (115200 baud, 8N1). The controller then runs the effect by itself. The port is found by its address: it is `ttyS2` in ROCKNIX, but the number depends on the order the kernel finds the ports in.
- **Nothing is read back,** so nobody can tell whether the lights understood.

| Byte | Modes 1 to 4 | Modes 5 and 6 |
|---|---|---|
| 1 | mode: 1 steady, 2 / 3 / 4 breathing fast / medium / slow | 5 colour change, 6 rainbow |
| 2 | brightness, 1 to 255 | brightness |
| then | 16 colours (red, green, blue): 8 for the right stick, 8 for the left | 1, 1, speed (1 to 255) |
| last | the sum of all bytes before it, modulo 256 | the same |

- **One stick** (RG40XX V): all 16 colours are the same.
- **After power comes on** the message goes out after 0.15 s and once more a second later: how long the controller takes to start isn't known.
- **Saved** in `/var/lib/handtop/stick-lights`, one line: on or off, effect, speed, brightness, left and right colour, `red` or `plain`.
  Controls sends edits in order, including the last one when you close the window. The helper replaces the saved choice after applying it. If the serial write fails, it switches the lights off and keeps the previous choice.
- **Who may what:** the desktop user may run `set` with a complete choice, `low` and `normal` without a password (`/etc/sudoers.d/rg35xxh-sticklights`), nothing else.
- **When:** `handtop-stick-lights.service` puts the saved choice into effect at boot, after each sleep and when Screen off begins or ends. Wake and Screen off request a fresh run even if the last one is still finishing. `rg35xxh-lowbattery` runs `low` and `normal`.
- **In a report:** the Reporter's "Right now" lines have the choice and whether the power is on.
- **Off by hand:** `sudo sh -c 'echo 0 > /sys/class/leds/rgb:kbd_backlight/brightness'`.

Code: the page is `src/controls/handtop_controls/sticklights.py`. Tests: `tests/test_stick_lights.py`, with a pretend serial port.

## What other systems do

Read in their sources, for the RG40XX H, RG40XX V and RG CubeXX:

| System | What it shows |
|---|---|
| [ROCKNIX](https://github.com/ROCKNIX/distribution/tree/HEAD/projects/ROCKNIX/packages/hardware/quirks) | mode 1 only; one colour for all 16 lights on the RG40XX V |
| [Knulli, 2024 to 2025](https://github.com/knulli-cfw/distribution/blob/HEAD/board/batocera/allwinner/h700/fsoverlay/usr/bin/knulli-rgb-led) | modes 1 to 6 as above; breathing with a colour per stick; speed 5 of 100 unless changed; the lights' brightness follows the screen's |
| [Knulli today (silky-rgb)](https://github.com/chrizzo-hb/silky-rgb) | draws every effect itself and sends mode 1 thirty times a second |
| [muOS](https://github.com/MustardOS/frontend/blob/HEAD/module/murgb.c) | mode 1 from the newest version on (1 to 6 in [the script before it](https://github.com/MustardOS/internal/blob/HEAD/script/device/rgb.sh)); waits a whole second after switching the power on |

What follows from that:

- **Each of the 8 lights of a stick can have its own colour,** and where each one sits is known. Places in the message, going clockwise from the top: left stick 8, 15, 14, 13, 12, 11, 10, 9; right stick 2, 1, 0, 7, 6, 5, 4, 3 (silky-rgb gives the angles 5, 75, 117, 160, 200, 260, 295 and 330°). On the RG40XX V it counts only 8: 0, 7, 6, 5, 4, 3, 2, 1.
- **Messages in quick succession are fine:** thirty a second in Knulli, twenty in muOS's random mode.
- **The controller doesn't see the buttons or sticks.** Lights that follow them (Knulli, muOS) are drawn by the main processor.

## To check on a handheld

1. Switch the lights on. Do they come on, in the colour you chose?
2. RG CubeXX: give the sticks different colours. Is each on the right side?
3. Try every effect. Does each do what its name says?
4. Colour change and Rainbow: is **Speed** 100 faster than 1? No source says which way it goes.
5. Restart, then let it sleep and wake it. Are the lights back both times?
