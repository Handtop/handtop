# Sound

Where sound plays, which microphone is used, and how loud each app is (`handtop-sound`, "Sound" in the drawer). Code: `src/sound/handtop_sound/`.

This page first describes what the user sees and hears in every situation, then how it works. Change both together: a behaviour that isn't in the tables is either missing here or a bug.

## The taskbar button

Left of the battery, always there. A click opens Sound. It changes together with the notification.

| Icon | Meaning |
|---|---|
| Loudspeaker | The handheld's speaker: no wave from 1 to 30 %, one from 31 to 70 %, two above |
| Headphones | Headphones in the jack, or a USB headset |
| Headphones with coloured ear cups (Pocket: with the Bluetooth sign) | A Bluetooth headset |
| Monitor with a loudspeaker | A display |
| Grey loudspeaker with an X | Muted, or at 0 %, whatever the output. That there is no sound matters more than where |

A theme can bring its own icons for all of these (`icons/taskbar/sound-*.png`, `icons/apps/sound.png`, [theme-format.md](../theme-format.md)); what it leaves out comes from Handtop dark or light, whichever it is based on.

Only the speaker shows the volume; the others show where sound plays, and the exact volume has its bar while you press Vol ([osd.md](../services/osd.md)).

## Principles

1. **Do the expected thing without asking.** Headphones go in, sound moves to them; they come out, it goes back.
2. **Ask only when Handtop can't know,** and only once: a display may accept sound and still have no speakers.
3. **Never make sound worse without saying so.** If a headset drops to phone quality, say why and when it ends. Never cause it just by opening a window.
4. **Don't offer what can't work.** A control that would do nothing is greyed out, and the text beside it says what to do first.
5. **A choice is kept** for the device or display it was made with.

## What moves sound

| What happens | Where sound goes | What you see |
|---|---|---|
| Headphones into the jack | Headphones | "Sound plays on headphones" |
| A Bluetooth or USB headset connects | The headset | Two: "QCY C1 connected" from Bluetooth or USB ([device-notify.md](../services/device-notify.md)), and "Sound plays on QCY C1" |
| It disconnects, or the headphones come out | The most recent output still available, unless you already switched elsewhere | "Sound plays on QCY C1" if the headset was in use before the jack. A headset that disconnects also says "QCY C1 disconnected" |
| A display that takes sound connects for the first time | Stays where it is | A toast: "Play sound on SAMSUNG?" |
| You click that toast | The display | "Sound plays on SAMSUNG" |
| You ignore it, or it times out (12 s) | Stays, and this display never asks again | |
| The same display connects again | What you chose last time | "Sound plays on SAMSUNG" if that was the display, once the Display picker has closed |
| A display that takes no sound connects | Stays | Nothing, and Sound doesn't list it |
| The display is unplugged | The most recent output still available | "Monitor disconnected" ([display.md](display.md)), and "Sound plays on the handheld speaker" if sound returns there |
| The display drops for up to 4 seconds (charger pulled, waking up) | Stays where it was: on the display, or on a headset you use meanwhile | Nothing |
| You choose an output in Sound | That output | "Switching…" on its line until it is in use |

**Notifications: each part of Handtop speaks for itself**

- Bluetooth, USB and Display say what connected. Sound says where sound plays. So one headset shows two, on purpose: they don't wait for each other, and neither has to know about the other ([notifications.md](../notifications.md)).
- Sound has one rule: **whenever the output in use changes, it says so once,** whatever the reason. A newer one takes the place of the last.
- If the new output is muted: "It is muted. Vol+ turns it on."
- **"Reduced sound quality"** when a headset drops to call mode, with the app's name: "Chromium is using your headset's microphone. Full quality returns when it stops." The notice names apps with an active link to that headset microphone. For a website it names the browser: PipeWire doesn't know the site.
- **The question about a display** is an ordinary notification that can be clicked, like the one for a USB drive ("Open in Files"). Letting a delivered question expire counts as No. A delivery error leaves the question open for the next connection. A reply only applies to the same connected display.
- Quiet for the first 8 seconds after login. With the Sound window open it speaks as always: a rule with exceptions is harder to learn than one more notification.

**Details that matter**

- **The last thing you did wins.** Connect a headset while a display plays, and the headset takes over. Choose the speaker while the headset is connected, and the speaker stays until something new connects.
- **Going back means going back in order:** speaker, then display, then headset; when the headset goes, the display plays again.
- **What is already connected at login doesn't take over.** Your last choice stays, for example with a USB sound card that is always plugged in. The first 6 seconds of a session count as login.
- **A headset that changes between music and call mode** isn't "connecting": it doesn't take sound back from an output you chose meanwhile.
- **Choosing another output while a display is connected** is remembered for that display: next time it stays silent. Choosing the display is remembered the same way.
- **The question about a display waits** until the Display picker has closed, because the picker covers it. If the display is gone by then, nothing is asked.
- **Pulled headphones don't pause anything.** If a headset was playing before you plugged in the wired headphones, sound returns to it if it's still there. If you were using the speaker, it plays at its own volume. A newer choice or connection takes precedence.

## Volume and mute

| What you do | What happens |
|---|---|
| Vol+ / Vol−, or a keyboard's volume keys | Change the output in use, 5 % a step |
| Vol+ while muted | Unmutes and goes up |
| Vol− while muted | Goes down, stays muted |
| Move the slider while muted | Unmutes |
| **Mute** | Silent at once; apps go on playing. The number changes to "Muted", the button to "Unmute" |
| **Unmute** | The volume from before |
| Change to another output | Its own volume and mute: each output keeps both, also over a restart |
| Headphones in or out | Silence for a moment (0.2 s in, about 1 s out), then the new output's own volume and mute. Nothing of what played before is heard on the new one |
| A headset goes to call mode and back | The volume and mute stay as they are: a headset has one volume, whatever its mode |
| An output is used for the first time | 40 %, because it may be in your ears. The handheld's speaker and displays start at 100 % |
| Change an app's volume | Only that app, relative to the output's volume |
| **Mono sound** on | Left and right are mixed and play the same on both sides, at once and without a gap, on every output, also ones connected later. It stays on over a restart |

Scroll as in Controls without changing a volume on the way. By default use the right stick, Y with the stick on the RG40XX V, or Y with the D-pad on the RG35XX SP. A slider you are moving doesn't jump: changes made elsewhere show a moment after you let go.

## The window

Three tabs, like Controls. It always opens on **Output**, the reason most people come here. Everything updates by itself while it is open: devices come and go, apps start and stop. Escape (L1) closes it. Opening it a second time does nothing while it is open.

### Output

- **Play sound on:** one line per output, the one in use marked. The whole line is the target. The built-in output is "Handheld speaker" or "Headphones" after what is plugged in; a display has its own name from its EDID, or "Display"; Bluetooth and USB devices have theirs.
- **Volume** of the output in use.
- **Test sound**, two buttons. **Left, right:** a voice says "front left", then "front right", which also shows swapped sides or a side that is missing. **Around you:** footsteps on gravel that circle you twice in 12 seconds, clockwise from the front. The button becomes "Stop", and the text beside it says "Turn Mono sound on and off to hear the difference.": in stereo the sound moves, in mono it stays in the middle. It needs headphones to work fully; from the handheld's speakers it mostly moves from side to side.
- **Mono sound:** for one earbud, hearing in one ear, or a display that plays one side only. Off by default. One switch for all outputs. On a handheld with [one speaker](#one-speaker) the switch locks on while that speaker plays and WirePlumber confirms its one-speaker setting.

| Situation | What it shows |
|---|---|
| An app uses a Bluetooth headset's microphone | **Reduced sound quality.** Chromium is using your headset's microphone. Full quality returns when it stops. |
| An output doesn't switch on within 4 seconds | "Couldn't switch to SAMSUNG. Try again, or reconnect it." The old one goes on playing. The message goes when it does work, or at the next try |
| Muted, or at 0 % | Both tests are greyed out: "Turn the sound on above first." |
| No output at all | "No sound output found. Restart the handheld if this stays." No volume |

### Microphone

The handhelds have no microphone of their own.

- **Record with:** one line per microphone. A single one is always the one used.
- **Volume** and **Test** let you set the level, record four seconds and hear them back. The prompts are “Speak now…” and “Playing it back…”. The recording goes straight from memory to the player through a pipe. Closing Sound stops the test and discards the recording.
- **Level bars** under the test.
- **Bluetooth headset** controls whether apps may use the headset microphone. The switch stays available while off, even if the microphone disappears. If turning it on doesn't bring the microphone back, reconnect the headset.

| Situation | What it shows |
|---|---|
| None connected | "No microphone connected", and what adds one |
| USB microphone | The bars move as soon as the tab is in front |
| Bluetooth headset | The bars move during the test, or while an app records anyway. The test says "Getting ready…" for 3 seconds first, while the headset changes to call mode, and plays the recording 3.5 seconds later, in music mode again |
| The Bluetooth switch is off | Test greyed out: "Turn on the headset's microphone below first." |
| The microphone is muted, or at 0 % | Test greyed out: "Turn the microphone on above first." |
| The output is muted, or at 0 % | Test greyed out: "Turn the sound on in Output first, to hear the recording." |
| Another window comes to the front | The bars stop listening |

**Why Bluetooth is different.** A Bluetooth headset has two modes: music (good sound, no microphone) and call (microphone, everything in phone quality). Whatever listens to the microphone switches it, our level bars too. So opening the tab must not listen, or it would turn your music into a phone call. With the switch on, an app that records changes the mode by itself, and it changes back about 2 seconds after the app stops. With the switch off, music quality always stays and apps record silence ([desktop.md](../desktop.md#bluetooth-headset-microphones)).

### Apps

- One line per app that is playing, with its volume and mute. An app appears when it starts to play and leaves when it stops.
- Nothing playing: "No app is playing sound. Apps appear here while they play."
- **Advanced** opens PulseAudio Volume Control (`pavucontrol`), which can also give each app its own output. It is hidden in the drawer.

## Decisions

- **Tabs, not one page.** The first version had everything on one scrolling page: three unrelated jobs mixed together. A start page leading to three sub-pages was tried too; it mostly repeated Output and cost a click more for the most common job.
- **Not clicking the question about a display counts as no.** The other way round, a monitor without speakers would ask at every connection. Cost: a missed toast has to be made up for in Sound.
- **No level meter all the time,** for the reason above. A label such as "Input detected" was left out: moving bars say it.
- **The mute button says what it does,** not what the state is; the state stands where the percentage was.
- **Displays don't take over even after a yes for another one.** Each display has its own answer. When a different TV connects without a saved Yes, Sound checks for an HDMI output left on by the last TV and switches it off before waiting for the picker or a reply.
- **One mono switch for all outputs,** not one per device: it belongs to the listener, not to the headphones.
- **A test sound made here** instead of a recording: the free recordings found were long, needed an account or excluded commercial use.
- **No large extra process.** The handhelds have 1 GB of memory, and a Python program with a window costs about 45 MB. What follows the sound all the time is a shell script.

### One speaker

Some models have one speaker (`outputs.speakers = 1` in the profile). While it plays:

- **Left and right are mixed on it**, always. Whether such a speaker gets both sides or only the left one isn't known; mixed, nothing is missing either way.
- **Mono sound** is on and greyed out while WirePlumber reports the one-speaker setting as active. If the setting is missing after a restart, the switch shows your own setting and remains usable.
- **Both tests stay.** While the mix is on, the warning reads “One speaker, so left and right sound the same. Try it with headphones.”

Headphones, displays, Bluetooth and USB devices are stereo as on every model.

## How it works

The window follows PipeWire through one `pw-dump --monitor` while open. If PipeWire restarts, the window follows the new one. Output switching has its own worker so Mute stays available. The four-second switch timeout starts at the click.

- **Sliders** send the level and any unmute together. Sound rechecks the node serial and route before each write and only unmutes after the volume command succeeds.
- **Test sounds and recording** use PipeWire object serials. A node number can belong to another device by the time a test starts. Tests stop when the selected route disappears, including a change between the jack and the speaker. When a headset switches modes during its microphone test, Sound can replay on the new output of that same headset.
- **The Bluetooth level meter** only joins an active recording linked to that microphone. Its stream is marked as a monitor so it cannot ask for call mode itself.
- **Headphones taking over** is a WirePlumber script, `/usr/local/share/wireplumber/scripts/handtop-take-over.lua`, loaded by `53-handtop-take-over.conf`. A connection counts as choosing the output. A new profile on the same device keeps your choice. WirePlumber weighs device priority when going back, and the jack and speaker share one output. The script keeps the order of use and remembers when the jack took over in `handtop-outputs`, so pulling the plug also works after a WirePlumber restart. The script is only "wanted". If it fails to load, WirePlumber runs without it.
- **Mono** is the WirePlumber setting `handtop.mono` (`54-handtop-mono.conf`), applied to each output by `handtop-mono.lua`. It gives PipeWire a small mixer to run inside the output (`audioconvert.filter-graph.0`, left and right at half level each), so nothing reconnects and full-volume sound can't distort. A sound on one side only gets quieter, one on both sides stays as loud. WirePlumber has its own setting for this from 0.5.12; Debian 13 has 0.5.8. When Debian catches up, use that and drop the script.
- **One speaker** is a second setting, `handtop.one-speaker`, set from the model profile at login. The taskbar starts the watcher on desktops with an older autostart. A marker in `$XDG_RUNTIME_DIR` lets WirePlumber restore the flag on restart. Each start of WirePlumber also runs `handtop-sound-status --wireplumber-started` (a user unit drop-in), which ties the watcher to the new process. The next boot reads the profile again. `handtop-mono.lua` then mixes only the handheld's own output, and only while its speaker is in use: the headphones are another route of the same output, so it looks again when the route changes. The runtime setting `handtop.speaker-mixed` becomes true when the output reports both mixer gains at half level.
- **Settings are changed and saved in two commands** (`state.set_setting`). With `wpctl settings --save KEY VALUE`, WirePlumber 0.5.8 saves the value from before and goes back to it.
- **"Around you"** is `/usr/local/share/handtop/sounds/around.ogg`, made by `tools/sound/make_around.py` from generated footsteps and MIT's measurements of a dummy head ([THIRD-PARTY.md](../../THIRD-PARTY.md)). To remake it: `python3 tools/sound/make_around.py steps around.wav`, then `ffmpeg -i around.wav -c:a libvorbis -q:a 4 around.ogg`.
- **Notifications** start with `handtop-status.lua`: it writes the output in use, its mute, its volume as a step (0 to 3) and the apps actively recording through a Bluetooth headset microphone to the metadata `handtop-sound`. `handtop-sound-status --watch` (labwc autostart) follows that with one `pw-metadata`, 1.4 MB together and idle until something changes, redraws the taskbar button (Waybar `image#sound`, signal 12) and passes each route or recording change to `handtop-sound changed` with the identity and time captured by WirePlumber. Delivery retries once if the notification service fails. A notice says that the output is muted only if it still is a moment later: every change between speaker and jack is silent for a moment. A headset that only changes its mode takes its output away for a moment; the script waits up to 5 seconds then, so that isn't announced as a move.
- **Volume and mute of the handheld's output** are read from its card's route. While nothing plays, PipeWire changes them there and not at the output itself.
- **Changes come in pieces:** `pw-dump --monitor` prints only those metadata entries that changed. `state.Graph` keeps the others.
- **Bluetooth LE MIDI** discovery and advertising are disabled in the main WirePlumber profile because the MIDI monitor shipped with PipeWire 1.4.2 can interrupt sound when Bluetooth restarts. Bluetooth headsets, controllers and USB MIDI remain available. To opt in to LE MIDI, put `wireplumber.profiles = { main = { monitor.bluez-midi = optional } }` in `~/.config/wireplumber/wireplumber.conf.d/90-bluetooth-midi.conf` and run `systemctl --user restart wireplumber` when audio is idle.
- **HDMI sound** ([kernel.md](../kernel.md)) has one card for all displays, and its driver can't tell whether one is connected. The card stays off (`51-handtop-hdmi.conf`) until a display is there that takes sound and is wanted. `rg35xxh-display` runs `handtop-sound display-connected` and `display-gone`, which decide and exit; `display-gone` also runs at every login, because WirePlumber remembers the card as on after a power cut. Whether a display takes sound comes from its EDID ("basic audio"). Without an EDID there is no sound and no question.
- **Switching to HDMI** has one five-second limit for the card, the output and the change of default. Sound checks that the same display is still connected before switching. If WirePlumber restarts while a TV is playing, the sound watcher can restore it when it reports the new output. This requires the same display, a saved Yes and no newer output selection.
- **Choices per display:** `~/.config/rg35xxh/sound.json`, `{"displays": {"SAM-7503-01000e00": true}}`, keyed by maker, product and serial number. A broken file counts as empty. Delete it to be asked again.
- **Volume per app** is remembered by WirePlumber for each kind of sound: everything that calls itself "music" (Music, mpv, `pw-play`) shares one. Our own test sounds are kept out of that (`state.restore-props=false`), or a test could change how loud your music starts.
- **An app recording is told apart from our own listening** by the stream's name (`handtop-sound-test`), else the bars would hold a headset in call mode after the app stopped.
- **Muting the handheld's own output** is done with the codec's Line Out switch ([desktop.md](../desktop.md)): it works at once and playback goes on, while the Speaker switch stops playback.
- **Volume when the output changes** is `handtop-volume.lua` (`56-handtop-volume.conf`), which steps in before WirePlumber sets a new route. Two things made a muted or quiet speaker heard after pulling the headphones (measured on an RG35XX H): the kernel's codec driver waits 0.7 s each time it turns the speaker's amplifier on, and PipeWire sets the mute only after that; and a new volume reaches sound that is already queued 50 to 80 ms late. So the script mutes the old route in hardware first, changes to the new one muted, and waits for 150 ms of continuous confirmation before restoring its volume and mute. A reversal starts the wait again. If the change is still unconfirmed after three seconds, the output stays muted. Check the output in Sound before unmuting. Setting the mute and the route in one step isn't enough. `amixer -c 0 events` shows the order. WirePlumber asks for routes twice at every change (`tests/volume_rules.lua` plays that through). Both rounds use the same headset volume and mute. The script saves them together in `handtop-headsets`, including the stereo balance for the return from a mono call. An ALSA output without routes gets the same 40 % starting level from `50-rg35xxh.conf` when it has no saved volume.
- **Vol+ unmutes** in the input daemon (`_volume_worker`) and for keyboards in labwc's `rc.xml`.
- **On a card without the HDMI modules** no display is offered; everything else works.

## Testing

Without a handheld: `src/sound/tests` (PipeWire's state, EDIDs, the display rules, the level; `test_app.py` for the messages and greyed-out controls, under Xvfb) and `tests/test_display.py` (when Sound is told about displays). `src/sound/tests/host_shots.py` renders every tab with made-up states in every theme; `handtop-sound --preview NAME` shows one on the handheld.

On a handheld, after a change to any of the tables above:

1. Play music on the speaker. Plug headphones in and pull them out. Sound moves and comes back at the speaker's volume. Repeat with a Bluetooth headset playing first. Sound returns to the headset. One notification each time.
2. Bluetooth headset: connects and takes over, with two notifications; choose the speaker; record in an app: the speaker stays in use.
3. Output: "Left, right" on each output, on the correct side. "Around you" with headphones; switch Mono on and off meanwhile, then connect a Bluetooth headset with Mono on: it is mono too.
4. Mute, then Vol+: sound is back. Music on, speaker muted: headphones in (they play), out: not a sound from the speaker. Unmute: it plays. The same with the speaker at 10 % and the headphones at 80 %: no loud moment.
5. Bluetooth headset at a low volume: record in an app. It must stay low in call mode and afterwards; change it during the call: it stays so.
6. A display never connected before: the question comes after the picker has closed. Ignore it, replug: no question. Choose it in Sound, replug: it plays there.
7. Pull the charger, and sleep and wake, while the display plays: it goes on there.
8. Microphone tab with a Bluetooth headset while music plays: quality doesn't change. Then Test.
9. Log out and in, and restart, with each output in use.
10. A model with one speaker: "Left, right" says both words, also right after a restart. Headphones in: one word on each side. Mono sound changes with it.

Tested 2026-12-31 on an RG35XX H (DDR4), installed over v0.6.5: the taskbar button, headphones in and out with the speaker muted and at 10 %, AirPods Pro (taking over, call mode and back at the same volume), the question about a new monitor and its answer remembered, mono while playing. Not yet: a USB headset, an app in place of `pw-record` for call mode, and a finished image.
