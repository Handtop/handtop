# Reporter

Open **Reporter** from the app drawer. Use the D-pad to move the pointer and A to select.
**Back** or B returns to the previous screen. The arrow buttons at the bottom of a long
page scroll it.

The start screen has two cards side by side: **Report a problem** (a red warning
triangle) and **Suggest a feature** (a light bulb). Under them, a line says how many
reports were sent or are waiting, next to **Sent reports**.

## Details

Type the **title** and the optional **description** straight into their fields; press X
for the system keyboard. If that keyboard isn't working, the small keyboard button next
to a field opens Handtop's own on-screen keys for it. A problem starts with a suggested
title. A **category** (Display, Controls, Sound, Wi-Fi, …) is optional: it is your guess at
the area and only helps sort the issue. A report without one is marked for triage.

For a problem, the reporter collects the device details and recent logs in the
background while you type.

## System logs (problems)

**Right now** comes first and always fits: a few lines on what the handheld is doing.
Time since the start and sleeps, free memory and card space, battery and charger, the
screens and their modes, where sound plays, the Bluetooth adapters and the kind of
device connected ("audio-headphones"), the USB IDs and drivers of what is plugged in
("0bda:a729"), External Controller, the stick lights, the theme, and Handtop's kernel modules. No device,
display, network or profile has its name in there. A theme you made is "own".

The logs come from **this boot and the previous one**, so a problem that froze the
handheld and needed a restart still shows what happened before it. They are grouped by
boot; each line has its time (UTC), the service that logged it, and its text, coloured
red for errors and amber for warnings. A line from the same service as the line above is
indented under it. Failed services, if any, are shown at the top.

A report holds up to 200 lines (and 32 KB). When more were found, errors are kept first,
then warnings, then the rest, and this boot before the previous one; the page says how
many lines fit out of how many were found. A message repeated within a boot is shown
once, with how often it came.

Untick a line to leave it out; it is sent as `[REDACTED]`. **Leave all out** and
**Include all** apply to the whole list.

The sources are kernel warnings, warnings from system services and the sound services
(PipeWire, WirePlumber), Handtop's own services, and the desktop session's logs.
Reporter also reads the previous session's `labwc.log.old`, `session/waybar.log.old`
and `session/kanshi.log.old`, and Handtop's logs of displays, automatic sleep and the
low-battery warning (`session/display.log`, `autosleep.log`, `lowbattery.log`). When the
journal gives the start of the previous boot, Reporter uses the dates in the logs that
span several boots. A shutdown or sleep can still appear even if the log hasn't changed
since then. After logging out and back in, lines from the earlier session appear with the
current boot. They share the same redaction, preview and size limits as the other logs.
The desktop user reads the system journal as a member of `systemd-journal` (set by the
image; an update adds it on older cards, from the next log-in).

Every line is cleaned before you see it. Addresses (IP, MAC, Bluetooth), disk serial
numbers and IDs, paths, links, e-mail addresses, the device's host name and your user
name are replaced by placeholders such as `<ip>` or `<path>`; so are names people choose
that the kernel prints (USB product and maker strings, input and controller names) and
quoted free text. Even in older logs, USB audio names that can include a serial become
`USB`, and virtual display names become `<output>`. For generated mount and device units
Reporter keeps the kind and a known result, since the unit name can include a card label.
Kernel warning dumps keep only their `WARNING:` line. Lines from the
network and Bluetooth services, the controller modes and the session logs are kept only
when they are one of the messages the reporter knows, because those logs name networks
and devices in free text. Messages every handheld logs at every start (RTKit, UPower's battery
percentage) are left out. Reporter skips the arguments of unknown controller commands
and removes file names from recognised filesystem errors. It doesn't read the clipboard
or monitor what you type in other apps.

## Preview and Submit

**Continue** shows the issue preview under the notice that everything in the box is posted
as a public issue anyone can read: the issue laid out roughly as GitHub shows it, with
the system logs folded. **Show the exact text** switches to the exact title and text
that will be posted, report ID included. **Submit as public issue** saves and sends that
copy. Going back and changing a selection or editing the text gives you a new preview.
Nothing is saved or sent before you submit.

Your title and description are sent as you wrote them. When they seem to contain a
password or key, an e-mail address, a phone number, or a device or network address, a
card above the preview says so. **Take it out** replaces what Reporter can identify
with a placeholder such as `<email>`, including a whole quoted password or a complete
private key. If it can't tell where a passphrase ends or a key is incomplete, the
warning stays. Go back to edit the text. You can still submit it as it is. Read the
preview carefully, including the logs. Reporter can't recognise everything.

After Submit the report is saved first, then sent:

- **Posted as issue #N** with its link and **Open in Chromium**.
- **Saved. It will be sent when you're online.** The report goes out by itself, with the
  same report ID, so a retry never makes a second issue: as soon as the handheld is
  online again, and otherwise after a growing wait (1, 5, 15, then 60 minutes; the
  [report queue](../services/report-queue.md) checks every 5 minutes whether one is due). A notice appears when it is posted; for
  several at once it gives the count.
- If the relay refuses the report for good, the app goes straight to posting it by hand,
  or to keeping it for later (below).

## Sent reports

**Sent reports** lists reports waiting to be sent (with **Send now**), reports that need
posting by hand, and sent issues; select a sent issue to open it in Chromium.

Select a report that needs posting by hand (the app also opens this page itself when the
report service refuses a report). It apologises, offers **Try again later** as the
alternative (below), copies the full report to the
clipboard, saves it in Documents, and walks through the steps: **Open in Chromium** or
the QR code opens the repository's *Problem report* or *Feature suggestion* form with the
title, category, model, RAM type, panel, Handtop version, image date and your description
filled in; sign in to GitHub, paste the full report into *Report from the handheld*,
read it once more and create the issue. If the clipboard or QR code is unavailable, use
the URL and the saved file shown there.

Or select **Try again later** to keep the report on the handheld instead: it goes back in
the queue with the same report ID and is sent by itself once the service accepts it
again (it waits its turn in the queue like an offline report, and goes at once with **Send now**).

For problems before the desktop opens, see `REPORTING.txt` on the SD card's boot
partition. The Reporter's icon (a light bulb with a "!") is the themes' `apps/reporter`
slot; Handtop dark and light's comes from `tools/icons/gen_reporter_icon.py`.

## With every release

Consider what the Reporter should cover for each new feature and each problem that took
long to find: **could a report from somebody else's handheld have shown the cause?**

- **State:** a line, or a part of one, in `src/report/handtop_report/state.py`. Kinds,
  numbers, on or off, and USB IDs, never a name.
- **Logs:** a new service or log file in `collect.py`. Messages of a service that handles
  names people choose (devices, networks) go one by one in `_SAFE_MESSAGES` in `redact.py`;
  anything else of it is dropped.
- **Room:** look at a report from a real handheld. A message that comes at every start and
  helps nobody goes in `_NOISE`.
- **Tests:** `src/report/tests/`, with a name and an address in the pretend data that must
  not come out.
