# Rules for every app

What holds for each Handtop app and background service. How a single one works is in its own page beside this one ([list](../README.md)). How apps look and use the themes is in [AGENTS.md](../../AGENTS.md) ("Look and feel"); when they may show a notification is in [notifications.md](../notifications.md).

## Ask the profile what the handheld has

Handtop runs on several models. What a model has is in its profile ([ports/profiles/](../../ports/profiles/README.md)), and an app acts on that:

- **Ask for the part, never for the model.** "How many sticks?", not "is it an RG35XX SP?". A new model then works without a change in the app. No model name, port name, size or count in an app's texts or code.
- **What it needs isn't in the profile yet?** Add a value, with a source for every model that has a profile.
- **Never on this model: leave it out.** No greyed-out page for a part that doesn't exist (no Sticks page on an RG35XX SP).
- **There, but not now: grey it out and say why**, in a few words, where the control is.
- **Go by what is in use, not only by the model.** A handheld with one speaker still plays stereo through headphones, a display and Bluetooth, so Sound limits the speaker only.
- **No profile, or the value is missing:** behave like the RG35XX H and take nothing away.
- **Test it for every model.** `HANDTOP_MODEL_FILE` picks the model in tests and screenshots ([runtime helper](../../ports/profiles/README.md#runtime-helper)); the [virtual test](../virtual-test.md) shows the desktop as each of them.

Python code uses `handtop_profile.display` (`stick_count()`, `speaker_count()`, `otg_port()`, `internal_size()` ...) or `handtop_profile.load()`, shell scripts `handtop-profile get outputs.speakers`. An app that can't import the helper has a fallback of its own.

### Who asks for what

| Value | Used by |
|---|---|
| `name` | Bluetooth names, Reporter |
| `display.width`, `height` and the platform's `display.internal_output` | Every window's size, Display, Theme, Moonlight's preset, the drawer |
| `input.sticks`, `input.l3_r3` | Controls, Re-center sticks, Doom, External Controller's status screen, the input daemon |
| `input.lid` | Controls, the input daemon |
| `outputs.speakers` | Sound |
| `outputs.rgb_leds` | Controls (Stick lights), the hardware setup at boot (`rg35xxh-hwinit`) |
| `outputs.hdmi_5v` | The hardware setup at boot |
| `usb.ports` | External Controller (which port goes to the PC) |
| `input.volume_keys`, `outputs.hdmi`, `outputs.motor`, `radios.wifi`, `radios.bluetooth` | Nobody yet: every model so far has them. The first model without one needs Display, Controls' vibration page, the taskbar and others to ask |
| `display.rotation`, `outputs.leds` | No app: they describe the hardware |
