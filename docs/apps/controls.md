# Controls

**Apps → Controls** (`rg35xxh-controls`): every setting of the input daemon in one app (buttons, pointer, scrolling, sticks, vibration, timing), plus button combinations, macros and profiles. Changes apply within a second, no re-login. Code: `src/controls/handtop_controls` (installed to `/usr/local/lib/rg35xxh-controls`); the settings themselves are the input daemon's ([../services/input-daemon.md](../services/input-daemon.md), "Settings layers and live reload").

## Main page

The window fills the available desktop space. Both tabs work with the pointer and A. L1 (Esc) or ‹ Back goes back from a sub-page. The tab row also holds the **Profile** picker and **Advanced ›**.

- **Buttons** shows the model's pixel-art handheld at 2× in the current theme's handheld colours. The RG35XX H drawing spreads out on wider windows while keeping the buttons the same size. The drawing is shared with the External Controller status screen (`handtop_controls/art.py`). Buttons you can change have a slow breathing highlight. The editable button under the pointer is drawn as pressed, and locked buttons stay still. The breathing highlight blends two cached drawings and repaints the editable button areas so it can stay at its usual animation rate. With GTK animations disabled, editable buttons keep a steady highlight. Click an editable button to choose its action from the following options.
  - Left / right / middle click, Back / Forward (mouse), Copy, Paste, Hold to scroll, On-screen keyboard, Play / pause, Next song, Previous song ([media keys](../desktop.md#media-keys-and-headphone-buttons)), Gamepad mode, Power menu, Nothing
  - **A key…** (Esc, Enter, arrows, F1–F12, letters, digits …), **Key combination…** (tick Ctrl / Alt / Shift / Super, pick the key), **Open an app…** (the app drawer's apps), **Run a macro…**, **Record macro (start / pause)**
- **Pointer & more:** pointer speed, acceleration (Off / Normal / Precise), scroll speed (**Try…** opens the scroll test page), natural scrolling, gamepad buttons (by position: bottom = Xbox A, as before / by label: A = A, local gamepad mode only), vibration (buzzes at each value as you set it, also while dragging), Re-center sticks.
- **Every slider** has a number box with − / + beside it: drag, step, or type a value (X opens the on-screen keyboard). Sliders, number boxes and lists ignore stick scrolling, so scrolling a page can't change a value by accident.
- **Scroll test page:** scroll speed and natural scrolling at the top; below, left an article that scrolls up and down only (headings, paragraphs, drawn pictures, a list), right a 2200×2200 px plan (lettered / numbered blocks and pins) that scrolls every way (`scrolltest.py`). Scroll speed applies while its slider is dragged.

The virtual Xbox pad is present while the input daemon runs and stays idle outside local gamepad mode. [Moonlight player order](../services/input-daemon.md#moonlight-player-order)

The **M** button on the RG35XX SP and RG CubeXX and the round function button below the RG40XX V screen open **F (tap)**. The same warning and trial apply as in **Advanced → More buttons**. Click the tabs beside the shell to edit the back buttons. On the SP and V, the tabs sit halfway down each side with **L2** above **L1** and **R2** above **R1**. On the CubeXX, the **L2/R2** tabs sit beside the **L1/R1** bumpers at the top corners.

On models without sticks, the drawing, combination pickers and settings show the available controls. Hold Y by default and use the D-pad to scroll. Pick **Hold to scroll** to move that action to another button. Copy and Paste are still available to bind.

On the RG40XX V the single stick starts on Pointer. Hold Y to scroll with it or the D-pad. If you give the stick another job, Y leaves that job alone. The Buttons drawing offers stick clicks only when the model profile declares them. The RG40XX V has L3 (Copy by default). Advanced → Sticks shows the one stick, without **Swap sticks** and the right-stick axes.

On every model you can give a button **Hold to scroll**. Hold it and move a Pointer stick or use D-pad directions set to Move the pointer. Choose a button you can hold down. For example, if Y starts a combination, its own action waits until release. **Try…** shows how to scroll with your current controls.

On models with a lid, **Pointer & more** has a **Closing the lid** choice. **Sleep** is the default. **Screen off** leaves music, SSH and downloads running. Opening the lid wakes the handheld or turns the screen back on. The lid action is suspended while an External Controller mode is active. Controls saves the choice as `lid_action = sleep` or `lid_action = screen_off` under `[settings]`, using the same profiles and boot-file overrides as other settings.

## Button test

**Buttons → Test** shows on the same drawing which buttons work, for a worn or repaired handheld. A button is lit while it is pressed and stays marked once it has worked, so a dead one stands out. The sticks move, and the line below names what is pressed, including Volume, Power and F where the drawing has no button for them.

- Wait for **Press a button** before trying the controls. Until then, buttons can still act on the desktop. Starting the test stops any running macro.
- **Presses do nothing else** while the test runs. Holding Power still shuts down.
- **Stop:** hold Start or Select for a second, or press nothing for 30 s (the last 10 are counted down), for a handheld where those two are broken. Moving a stick doesn't count as a press, so a drifting stick can't keep it going. A connected mouse can click **Stop**. If the app goes away, the buttons are back after 2 s.
- The test needs desktop mode. It ends on sleep, when the screen goes off or when an External Controller mode starts.
- A lit button always means "pressed" here; the breathing highlight, "can be changed", is off meanwhile. How it works: [input daemon](../services/input-daemon.md#button-test).

## Advanced

The header names the profile these settings belong to. Sections on the left:

| Section | What |
|---|---|
| More buttons | D-pad up / down / left / right (default "Move the pointer"), Volume + / −, a tap of F, a tap of Power. Desktop mode only; each change warns first. **Fixed:** holding Power to shut down, F + Volume = brightness, the D-pad moving between keys while the on-screen keyboard is open, and gamepad / External Controller modes. |
| Combinations | first + second button → an action (below) |
| Macros | step lists, built here or recorded (below) |
| Pointer | D-pad speed (share of the stick's top speed), acceleration curve in detail (Off / Normal / Precise = 1 / 2 / 3), speed on a monitor (100 % = as far across a big screen as across the handheld's), a test area with ten dots to click |
| Sticks | the sticks live (the input daemon's stick feed, only while this section is shown): the dead zone drawn hatched with its size, the dot grey while inside it; [what each stick does](#what-each-stick-does) and its dead zone, **Swap sticks** (two sticks only), invert each axis |
| Scrolling | scroll curve (higher: a small push already scrolls quickly; 0: even), the scroll test page |
| Timing | hold Start to leave gamepad mode; Power: hold to shut down and the longest tap (a tap is kept at least 0.5 s shorter than the hold, so the power menu stays reachable); Volume repeat delay and speed |
| Profiles | Use (on trial, below), **Apps…** (auto-switch, below), New, Duplicate, Rename (the on-screen keyboard comes up for names; links follow), Delete (not the profile in use; its links go too), Export / Import as a `.conf` file. Profiles with linked apps show "· N apps" |
| Reset | this profile, or everything (the other profiles are deleted once the reset is kept) |

Below them, under **This handheld**: **[Calibration](#calibration)**, on models with sticks. It isn't part of any profile, and Reset leaves it alone. The same goes for the **[Stick lights](stick-lights.md)**, on models that have them: a colour for each stick, effects, brightness, and red on low battery.

## Calibration

Measures how far each stick really goes, in every direction, and makes that its edge. The whole push counts then, and the edge is a circle. Uncalibrated, a stick reaches its full effect well before its edge, and further on the diagonals than straight. It belongs to the handheld: every profile has it, and so do games and External Controller modes.

1. Choose **Calibrate…**. Leave the sticks at rest through the 3-second countdown and re-centering. Wait for **Roll**.
2. Roll each stick slowly around its edge, at least twice. Pale segments turn bright as the stick reaches the edge again. If a gap remains, push all the way out there. **Only the finished stick** goes on with one. With the default bindings the D-pad and A still work the pointer. Hold Select for 1 second to cancel. Measurement also stops if Controls loses focus, you leave desktop mode or two minutes pass.
3. Choose **Keep** or **Undo** within 30 seconds. Without Keep the calibration is undone. The dashed outline is the shape games got before. Roll each stick once more. Its measured travel should follow the circle. If it goes well beyond the new edge in several directions, Controls undoes the short roll so you can try again.

The page shows the sticks live on a grid. **Re-center** is here too (for a pointer that drifts, [recenter-sticks.md](recenter-sticks.md)), and **Reset** goes back to uncalibrated sticks, with the same 30 seconds. Restart after the driver update to enable calibration. If you chose the previous driver for recovery, you can keep using it without calibration. To switch back, put `joypad=current` in `recovery.txt` on the boot partition and restart. See [input daemon](../services/input-daemon.md#stick-calibration).

## What each stick does

Advanced → Sticks gives each stick one job for desktop mode, saved in the profile. Gamepad and External Controller modes always get plain sticks.

| Job | The stick |
|---|---|
| Pointer | moves the pointer (the left stick's job unless changed) |
| Scroll | scrolls in any direction (the right stick's) |
| Arrow keys, W A S D | holds the key while it is pushed that way, two keys on a diagonal |
| Own actions | does something for each direction, from the same list as the buttons |
| Nothing | is ignored |

- Both sticks can have the same job. **Swap sticks** trades the two jobs, own actions included. If the boot file sets either job or any direction, Swap is greyed out. Click it to see which line to comment out.
- Keys and own actions start at 40 % of the travel, or just outside a larger dead zone. After a mode switch or a dark screen a stick has to be let go once before it acts again.
- Each stick has its own dead zone. It stays with the stick when the jobs are swapped.
- On two-stick models, `swap_sticks = yes` in an older profile, export or boot file gives the left stick Scroll and the right stick Pointer. Saving on a model with fewer sticks keeps an existing swap for the other handheld. A single dead zone in an older file applies to both sticks.
- **Going back to v0.6.5** keeps a two-stick swap. That version ignores custom jobs and the separate right dead zone. If only a stick direction gives a left click, Controls also saves a physical click in `[desktop]` for the older version. It uses A if available, then another face or shoulder button, Select, Start, a stick press, F, Vol−, Vol+ or a tap of Power. It skips missing buttons and boot-file bindings. If the boot file sets all of these, give one of them a left click there before going back. The current version reads that button's chosen action from `[stick_actions]`.

## Safety: trial, warnings, rescue

- **"Keep these controls?"** with a 15 s countdown after any change to buttons, combinations, how the pointer moves (speed, acceleration, D-pad speed, dead zones, what a stick does, axis inversion), a profile switch or a reset. The change runs as a trial file holding the whole new profile, which replaces the profile while it runs (a combination taken out is gone during the countdown too); without **Keep** it is undone, by the input daemon itself, so it is undone even if the app is gone or the button needed to press Keep was the one mapped away. The countdown runs on the time since boot: setting the clock can't stretch it, and if the handheld sleeps during it the change is undone. If the change can't be written (disk full), the app says so and nothing goes on trial. Tested: A → Nothing, left to run out; Keep saved Y → Ctrl + C.
- **Basic controls.** Before the trial, Controls checks what works on this handheld with the boot file applied. It warns if no button, combination or active stick direction gives a left click, or if neither a stick nor all four D-pad directions can move the pointer at a usable speed. A separate warning in the same dialog tells you when the change would take away scrolling. Cancel is selected first.
- **Boot partition file** (`rg35xxh-input.conf`, editable from Windows): shipped all commented out. A line you uncomment wins over the app; the app shows that setting greyed out and never copies it into the profile (comment the line again and the profile's own value is back). Clicking a greyed-out setting flashes a banner at the top that names it and the line to comment (8 s). **Controls broken?** Uncomment `use_app_settings = no` at the top: everything the app saved is ignored (not deleted) until the `#` is back; the app then shows a rescue-mode banner and edits nothing; clicking anything in it flashes the banner, and the main page scrolls to make room for it.
- **Vibration preview:** the input daemon re-uploads the mode-change buzz at the new strength (motor idle, desktop mode, at most every 0.3 s) and plays it. Low values are below what the motor can spin up (felt from about 40 %), which the preview makes obvious (deliberately no rescaling).

## Combinations

Hold the first button, press the second: the combination's action runs instead of the second button's ("hold-modifier style"). The first button's own action then runs only when it is **tapped alone, on release**, so it can no longer be held down (a drag with A, a held key); the app warns the first time a button with a click or key becomes a first button.

- First: A B X Y, L1 R1 L2 R2, L3 (on models with sticks), R3 (on models with two), Select, Start, F. Second: the same without F, plus the D-pad directions. Power and Volume can't be part of one; F + Volume stays brightness.
- Desktop mode only; off while the on-screen keyboard is open.
- Stored as `first+second = action` lines in the profile's `[desktop]` section (e.g. `select+start = macro_record`).

## Macros

A macro is a text file, `~/.config/rg35xxh/controls/macros/<name>.macro`, shared by every profile. A button or combination set to **Run a macro** plays it; pressing it again stops it. **Rename** updates the buttons and combinations of every profile; **Delete** refuses while any profile uses the macro (it lists where); both refuse while the boot partition's file runs it. While it runs, a notification says "Running macro <name>" (it stays until the end) and turns into "Macro <name> finished" or "… stopped".

Steps (one per line, `#` starts a comment; the editor writes them, friendly key names such as "Enter" or "Ctrl+C" are accepted there):

| Step | Meaning |
|---|---|
| `key KEY_ENTER` / `combo KEY_LEFTCTRL+KEY_C` | tap a key / keys together (2–4) |
| `down KEY_LEFTSHIFT` / `up KEY_LEFTSHIFT` | hold / let go of a key |
| `click left` / `press left` / `release left` | tap / hold / let go of a mouse button (left, right, middle, back, forward) |
| `text hello` | type it (US layout; characters without a US key are skipped) |
| `wait 0.25` | pause, 0.01–10 s |
| `move 40 -12` | move the pointer by x, y |
| `scroll -120 0` | wheel: vertical, horizontal (120 = one notch, + = up / right) |
| `launch chromium` | open an app (its `.desktop` file name) |
| `do copy` | copy, paste, osk_toggle, power_menu, volume_up / _down, brightness_up / _down |

Limits keep a bad file harmless: at most 1000 steps, 300 s of waiting in all and 64 KB; the editor won't save a macro over them and a recording pauses itself at them; a bad line is skipped (and logged by the input daemon); anything the macro holds down is let go at the end, when stopped, on a switch to gamepad mode and when the daemon exits. A macro can't switch to gamepad mode or start another macro. A key a macro taps that a button is holding (Ctrl on L2, say) stays down for the button.

**Recording**:
1. Give a button or combination the action **Record macro (start / pause)** (Select + Start works well).
2. Advanced → Macros → **Record…**: a name, **Include pointer movement** (saved as relative "move by x, y" steps: playback repeats them from wherever the pointer is, so it matches only from the same starting point; off by default) and **Keep the timing between steps** (on by default; off: the steps play back to back).
3. In any app, tap the record button to start, again to pause, again to go on (a notification shows each state).
4. Back in Controls → Macros: **Stop and save** (or Cancel). Then Edit it like any macro.

Captured: keys and key combinations (including what is typed on the on-screen keyboard), mouse buttons, scrolling, opened apps, copy / paste and the other actions above, and the waits between them (paused time is not a wait). A key or button let go within 0.3 s, with nothing else between, becomes one tap (held longer, it stays a hold of that length); a hold of Power (shut down) is never recorded, a tap of Power (the power menu) is; pointer motion and scrolling are merged per 0.1 s. How it works: the app writes `$XDG_RUNTIME_DIR/rg35xxh-macro-rec.json` (arm / stop / cancel), the input daemon records what it sends while recording and reports in `rg35xxh-macro-rec.status`.

## Auto-switch per app

A profile can be linked to apps (Advanced → Profiles → **Apps…** → **Add an app…**). While a linked app is in front, the input daemon uses its profile instead of the one picked by hand; anything else in front (an app without a link, the bare desktop, Controls itself) uses the picked one. A 2 s notification says "Profile: <name>" when the profile in use changes.

- The picker lists the windows **open now** first (the exact app id the window reports, from the input daemon) and then the **installed apps** (their `StartupWMClass`, else the desktop id). Matching ignores letter case, so File Manager (`thunar`) matches its window (`Thunar`). An app already linked elsewhere shows "now: <profile>"; linking it again moves it (one profile per app). Controls itself can't be linked: it edits the picked profile.
- Controls checks the pointer and left click before linking. If either is missing, the picker explains why and keeps any existing link. The input daemon checks again when switching and when a file changes. If the linked profile fails the check, it uses the profile you picked by hand. You can still try a profile yourself with **Use** and the countdown.
- The switch **waits** while a button is held or a macro runs (a drag, Alt held through Alt+Tab), and during the whole **External Controller** session (the PC must not see the handheld change mid-game); it happens right after.
- An overlay that takes the keyboard (app drawer, power menu, on-screen keyboard, the External Controller status screen) doesn't count as a switch: the app behind it stays the app in front.
- The boot file's rescue switch and locked lines win over a linked profile as over any profile. During a trial ("Keep these controls?") the trial is used, whatever is in front.

## Files

| Path | What |
|---|---|
| `~/.config/rg35xxh/controls/<profile>.conf` | a profile: only what differs from `/etc/rg35xxh/input.conf` (INI, same keys) |
| `~/.config/rg35xxh/controls/active` | the profile in use (one line; `default` if missing) |
| `~/.config/rg35xxh/controls/sticks.json` | the sticks' calibration, for this handheld only |
| `~/.config/rg35xxh/controls/apps.json` | auto-switch links, `{"<app id>": "<profile>"}` |
| `$XDG_RUNTIME_DIR/rg35xxh-controls-windows.json` | open windows, the app in front and the linked profile in use (written by the input daemon, for the picker) |
| `~/.config/rg35xxh/controls/macros/<name>.macro` | macros |
| `$XDG_RUNTIME_DIR/rg35xxh-controls-trial.conf` | a change on trial (deleted by the daemon when its time is up) |
| `$XDG_RUNTIME_DIR/rg35xxh-controls-sticks(.want)` | the live stick feed (Sticks section) |
| `$XDG_RUNTIME_DIR/rg35xxh-controls-calibration(.want)`, `-trial.json` | the Calibration page and a calibration on trial |
| `$XDG_RUNTIME_DIR/rg35xxh-controls-test(.want)` | the button test |
| `$XDG_RUNTIME_DIR/rg35xxh-haptic-preview` | vibration preview request |
| `$XDG_RUNTIME_DIR/rg35xxh-macro-rec.json`, `.status` | macro recording |

One window at a time (`$XDG_RUNTIME_DIR/rg35xxh-controls.lock`). Re-center sticks stays its own app too ([recenter-sticks.md](recenter-sticks.md)).

## Themes

Follows the current theme like every Handtop app (GTK widgets; the handheld drawing in the theme's `status.*` colours; highlights in `status.lit`). Checked on the device in the nine built-in themes of v0.4.1 (main tabs; Christmas Eve came later, in v0.6.0), and the Advanced sections in Handtop dark, High contrast, Retro, Pocket and Signal; High contrast's larger text fits. App icon `rg35xxh-controls` in every built-in theme's own style: Handtop dark / light (`tools/icons/gen_app_icons.py`), Retro, Glass, Pocket, Signal (`tools/themes/gen_*.py`), Grayscale (`gen_grayscale.py`); Debian and High contrast use their base theme's, as for the other Handtop apps. A v0.4.0 theme file without it still imports (the slot falls back to the base theme).

## Tests

`src/controls/tests` (profiles, trials, export / import, action names, app links, the drawing, the button test, calibration) and the input daemon's `src/inputd/tests` (layers, live reload, trial expiry, the new bindings, combinations, macros, recording, auto-switch, the focus watcher's protocol handling), both run by CI and the image build.
