import unittest
from unittest.mock import patch

from handtop_report import redact


class RedactionTests(unittest.TestCase):
    def setUp(self):
        redact._local_names.cache_clear()
        self.addCleanup(redact._local_names.cache_clear)
        host = patch.object(redact.socket, "gethostname", return_value="pocket-test.home")
        user = patch.object(redact.getpass, "getuser", return_value="river")
        host.start()
        user.start()
        self.addCleanup(host.stop)
        self.addCleanup(user.stop)

    def test_diagnostic_forms(self):
        cases = (
            ("wlan0:connected:Cafe\\: guest", "wlan0:connected:<network>"),
            ("eth0:disconnected:--", "eth0:disconnected:--"),
            ("wlx001122334455:connected:Library", "wlx<mac>:connected:<network>"),
            ("<warn>  [1765012000.23] device (wlan0): state change: activated -> failed "
             "(reason 'supplicant-disconnect', sys-iface-state: 'managed')",
             "device (wlan0): state change: activated -> failed "
             "(reason 'supplicant-disconnect', sys-iface-state: 'managed')"),
            ("device (wlan0): Activation: starting connection 'Lee\\'s Café' "
             "(12345678-1234-4abc-9234-123456789abc)",
             "device (wlan0): Activation: starting connection <network> (<serial>)"),
            ("NetworkManager[305]: device (wlan0): state change: config -> ip-config",
             "device (wlan0): state change: config -> ip-config"),
            ("device (wlan0): Activation: failed for connection 'Office Wi-Fi'",
             "device (wlan0): Activation: failed for connection <network>"),
            ("wlan0: Trying to associate with SSID 'Home Network'",
             "wlan0: Trying to associate with SSID <network>"),
            ('wlan0: CTRL-EVENT-SSID-TEMP-DISABLED id=0 ssid="Guest \\"Kids\\"" '
             'auth_failures=2 duration=10 reason=WRONG_KEY',
             "wlan0: CTRL-EVENT-SSID-TEMP-DISABLED id=0 ssid=<network> "
             "auth_failures=2 duration=10 reason=WRONG_KEY"),
            ("wlan0: CTRL-EVENT-CONNECTED - Connection to 24:6F:28:AA:BB:CC completed [id=1 id_str=]",
             "wlan0: CTRL-EVENT-CONNECTED - Connection to <mac> completed [id=1 id_str=]"),
            ("wlan0: CTRL-EVENT-DISCONNECTED bssid=24-6f-28-aa-bb-cc reason=3 locally_generated=1",
             "wlan0: CTRL-EVENT-DISCONNECTED bssid=<mac> reason=3 locally_generated=1"),
            ("wlan0: Associated with 246f.28aa.bbcc", "wlan0: Associated with <mac>"),
            ("wlan0: CTRL-EVENT-SCAN-FAILED ret=-22", "wlan0: CTRL-EVENT-SCAN-FAILED ret=-22"),
            ("event: connect-info, ssid: Cafe, back room, bss: 24:6f:28:aa:bb:cc",
             "event: connect-info, ssid: <network>, bss: <mac>"),
            ("event: state, old: disconnected, new: autoconnect_quick",
             "event: state, old: disconnected, new: autoconnect_quick"),
            ("wlan0: IPv4 address 192.0.2.32/24 expired", "wlan0: IPv4 address <ip> expired"),
            ("wlan0: IPv6 address fe80::1ff:fe23:4567:890a%wlan0/64 added", "wlan0: IPv6 address <ip> added"),
            ("wlan0: address ::ffff:192.0.2.41 removed", "wlan0: address <ip> removed"),
            ("eth0: address 2001:db8:1234:5678:1:2:3:4", "eth0: address <ip>"),
            ("eth0: link is down", "eth0: link is down"),
            ("Bluetooth: hci0: command 0x0c03 tx timeout", "Bluetooth: hci0: command 0x0c03 tx timeout"),
            ("Device AA:00:B1:62:FE:21 disconnected", "Device <mac> disconnected"),
            ("rg35xxh-switchbt: pairing accepted: /org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF",
             "rg35xxh-switchbt: pairing accepted: <mac>"),
            ("rg35xxh-btpad: input daemon connected (BT Controller mode)",
             "rg35xxh-btpad: input daemon connected (BT Controller mode)"),
            ("rg35xxh-usbpad: connected to a Switch or PC", "rg35xxh-usbpad: connected to a Switch or PC"),
            ("Temporary failure in name resolution for Pocket-Test.home",
             "Temporary failure in name resolution for <host>"),
            ("host pocket-test.local unreachable", "host <host> unreachable"),
            ("New session 3 of user river.", "New session 3 of user <user>."),
            ("delivery failed to river.smith+dev@example.org", "delivery failed to <email>"),
            ("failed to open '/home/river/My Photos/school.png': Permission denied",
             "failed to open <path>: Permission denied"),
            ("failed to read /home/someone/other.txt", "failed to read <path>"),
            ("could not write /home/river/.local/state/session/waybar.log: No space left on device",
             "could not write waybar.log: No space left on device"),
            ("cannot read /var/lib/rg35xxh/panel-switched: No such file or directory",
             "cannot read panel-switched: No such file or directory"),
            ("could not open /dev/disk/by-uuid/F3F8-AA9B: No such device",
             "could not open <serial>: No such device"),
            ("usb 1-1.2: SerialNumber: Z9 BC/0011", "usb 1-1.2: SerialNumber: <serial>"),
            ("mmcblk0p2: PARTUUID=5d0a867e-02", "mmcblk0p2: PARTUUID= <serial>"),
            ("EXT4-fs (mmcblk0p2): mounted filesystem 12345678-1234-4abc-9234-123456789abc "
             "r/w with ordered data mode. Quota mode: none.",
             "EXT4-fs (mmcblk0p2): mounted filesystem <serial> r/w with ordered data mode. Quota mode: none."),
            ("I/O error, dev mmcblk0p2, sector 37799 op 0x0(READ) flags 0x80700 phys_seg 1 prio class 2",
             "I/O error, dev mmcblk0p2, sector 37799 op 0x0(READ) flags 0x80700 phys_seg 1 prio class 2"),
            ("handtop-update: failed to fetch https://pocket-test.home/private.img?token=one#part: HTTP 404",
             "handtop-update: failed to fetch https://<host>/<path>: HTTP 404"),
            ("attempt 1 of 2", "attempt 1 of 2"),
            ("download failed for http://[2001:db8::1]:9090/images/x?ticket=two",
             "download failed for http://<ip>/<path>"),
            ("rg35xxh-panel: dtb.img matches the screen panel (rev6; board pin PE6 = 0 (rev6 panel))",
             "rg35xxh-panel: dtb.img matches the screen panel (rev6; board pin PE6 = 0 (rev6 panel))"),
            ("2026-12-03 11:03:45,800 WARNING cannot grab gamepad (/dev/input/event2), try 1/3: "
             "[Errno 16] Device or resource busy",
             "cannot grab gamepad (<path>), try 1/3: [Errno 16] Device or resource busy"),
            ("2026-12-03 11:04:45,100 INFO on-screen keyboard shown", "on-screen keyboard shown"),
            ("rg35xxh-display: wlr-randr --output HDMI-A-1 --off: Invalid argument",
             "rg35xxh-display: wlr-randr --output HDMI-A-1 --off: Invalid argument"),
            ("00:00:03.104 [../src/output.c:274] HDMI-A-1 failed to commit", "HDMI-A-1 failed to commit"),
            ("[2026-12-03 12:57:31.791] [info] Bar configured (width: 640, height: 24) for output: DSI-1",
             "Bar configured (width: 640, height: 24) for output: DSI-1"),
            ("rg35xxh-waybar: 2026-12-03 12:59:31 waybar exited (status 1 after 8 s), restarting in 2 s",
             "rg35xxh-waybar: waybar exited (status 1 after 8 s), restarting in 2 s"),
            ("PM: suspend entry (s2idle)", "PM: suspend entry (s2idle)"),
            ("System returned from sleep operation 'suspend'.", "System returned from sleep operation 'suspend'."),
            ("rg35xxh-panel.service: Failed with result 'timeout'.",
             "rg35xxh-panel.service: Failed with result 'timeout'."),
        )
        for before, after in cases:
            with self.subTest(line=before):
                self.assertEqual(redact.redact_line(before), after)

    def test_diagnostic_mode_keeps_redacted_lines(self):
        # Real kernel, service and sound lines from an RG35XX H, plus lines that carry chosen names.
        cases = (
            ("KASLR disabled due to lack of seed", "KASLR disabled due to lack of seed"),
            ("panel-mipi spi0.0: supply io not found, using dummy regulator",
             "panel-mipi spi0.0: supply io not found, using dummy regulator"),
            ("sunxi-mmc 4021000.mmc: card claims to support voltages below defined range",
             "sunxi-mmc 4021000.mmc: card claims to support voltages below defined range"),
            ("WARNING: drivers/gpu/drm/drm_mode_object.c:46 at drm_mode_object_add+0x84/0x8c, "
             "CPU#0: kworker/u16:2/47",
             "WARNING: drivers/gpu/drm/drm_mode_object.c:46 at drm_mode_object_add+0x84/0x8c, "
             "CPU#0: kworker/u16:2/47"),
            ("x29: ffff8000822c3510 x28: 0000000000000033 x27: ffff00000497b080", None),
            (" drm_mode_object_add+0x84/0x8c (P)", None),
            ("Call trace:", None),
            ("pstate: 60000005 (nZCv daif -PAN -UAO -TCO -DIT -SSBS BTYPE=--)", None),
            ("wp-node: failed to create node from factory 'spa-node-factory'",
             "wp-node: failed to create node from factory 'spa-node-factory'"),
            ("/usr/lib/udev/rules.d/90-alsa-restore.rules:18 GOTO=\"alsa_restore_std\" has no matching label, ignoring.",
             "<path>:18 GOTO=\"alsa_restore_std\" has no matching label, ignoring."),
            ("usb 1-1: Product: River's Phone", "usb 1-1: Product: <name>"),
            ("usb 1-1.2: Manufacturer: Acme", "usb 1-1.2: Manufacturer: <name>"),
            ("usb 1-1: SerialNumber: 0123456789", "usb 1-1: SerialNumber: <serial>"),
            ("input: River's Keyboard as /devices/platform/soc/usb1/1-1/input/input9",
             "input: <name> as <path>"),
            ("hid-generic 0005:045E:02E0.0001: input,hidraw0: BLUETOOTH HID v0.01 Gamepad "
             "[Sam's Controller] on 24:6f:28:aa:bb:cc",
             "hid-generic 0005:045E:02E0.0001: input,hidraw0: BLUETOOTH HID v0.01 Gamepad [<name>] on <mac>"),
            ("rfcomm: device name=Living room speaker", "rfcomm: device name=<name>"),
            ("bt: connected, name: Kitchen speaker; rssi -40", "bt: connected, name: <name>; rssi -40"),
            ("Failed to mount 'Holiday photos 2026'", "Failed to mount '<text>'"),
            ("pocket-test: river logged in", "<host>: <user> logged in"),
        )
        for before, after in cases:
            with self.subTest(line=before):
                self.assertEqual(redact.redact_line(before, strict=False), after)
        # Strict mode (network daemons, session logs) is unchanged.
        self.assertIsNone(redact.redact_line("KASLR disabled due to lack of seed"))

    def test_ambiguous_lines_are_dropped(self):
        lines = (
            "wlan0: Associated with The Cafe Guest Network",
            "wlan0: Trying to associate with SSID Library private network",
            "device (garage-camera): state change: config -> activated",
            "wlan0: IPv4 address 192.0.2.32 obtained from Office Gateway",
            "wlan0: IPv6 address fe80::this-isnt-an-address added",
            "bluetoothd: Registered endpoint for Peter's speaker",
            "rg35xxh-switchbt: disconnected: Mall Gamepad",
            "Failed to start session for user another-person",
            "Failed to start Backup for Sam's documents",
            "chromium[1780]: last page was https://example.org/health?q=appointment",
            "waybar: failed to read Photos from this weekend.webp",
            "could not open /home/river/My Photos/school.png",
            "Traceback (most recent call last):",
            "2026-12-03 11:04:45,100 DEBUG key 0x2d gamepad -> down",
            "clipboard owner changed: some text",
            "macro 'private-name': 4 steps",
            "[2026-12-03 11:04:45.100] [error] window title: private document",
            'rg35xxh-panel: panel.txt: unknown value "my name", using auto',
            "PM: suspend exit\nuser typed a password",
            "PM: suspend exit\x1b[31m",
            "PM: suspend exit\u202e",
            "PM: suspend exit \ufffd",
            "PM: suspend exit " + "x" * 4096,
            "",
            None,
        )
        for line in lines:
            with self.subTest(line=repr(line)[:100]):
                self.assertIsNone(redact.redact_line(line))

    def test_what_only_looks_private_stays_and_pointers_are_all_alike(self):
        for line, expected in (
                ("HDMI-A-1 on cur=1920x1080@60.000 pref=3840x2160@30.000",) * 2,
                ("handtop-mpris-proxy@hci0.service: Failed with result 'exit-code'.",) * 2,
                ("wireplumber.service: Failed with result 'signal'.",) * 2,
                ("GLib: g_variant_unref: assertion 'value != NULL' failed",) * 2,
                ("river@home.service: Failed with result 'signal'.", "<email>: Failed with result 'signal'."),
                ("mail from 1920x1080@home.example", "mail from <email>"),
                ("pw.core: 0xaaaab994daf0: leaked proxy", "pw.core: <address>: leaked proxy")):
            self.assertEqual(redact.redact_line(line, strict=False), expected)

    def test_controller_modes_say_what_they_did_but_no_name(self):
        for line, expected in (
                ("Bluetooth adapter: hci0 (usb)",) * 2,
                ("advertising as 'Pro Controller'",) * 2,
                ("the Bluetooth adapter is gone: stopping",) * 2,
                ("reconnect to C4:14:11:6A:58:63 failed: [Errno 112] Host is down",
                 "reconnect to <mac> failed: [Errno 112] Host is down")):
            self.assertEqual(redact.redact_line("rg35xxh-switchbt: " + line), "rg35xxh-switchbt: " + expected)
        for line in ("subcommand 0x01 01 58 6a 11 14 c4 00 08", "advertising as 'Anna's console'", "trusted Anna's phone",
                     "Bluetooth adapter: Anna",
                     "HID record registered; 'Anna', C4:14:11:6A:58:63"):
            self.assertIsNone(redact.redact_line("rg35xxh-switchbt: " + line), line)

    def test_display_name_can_include_words_from_a_retry_message(self):
        reading = "cpu: min=300 cur=600 max=1200"
        self.assertEqual(redact.redact_line(reading, strict=False), reading)
        name = "Screen did not apply transform Private"
        retry = "did not apply transform 90; trying normal"
        head = "off cur=- transform=- modes=0 pref=-"
        self.assertEqual(redact.redact_line(f"{name} {retry} | {name} {head}", strict=False),
                         f"<output> {retry} | <output> {head}")
        self.assertEqual(redact.redact_line(f"eDP-1 {retry} | DP-2 {head}", strict=False),
                         f"eDP-1 {retry} | DP-2 {head}")
        command = ("wlr-randr --output Private --off: Command '['wlr-randr', '--output', 'Private', '--off']' "
                   "timed out after 5 seconds")
        self.assertEqual(redact.redact_line(command, strict=False),
                         "wlr-randr --output <output> --off: timed out after 5 seconds")

    def test_only_the_assertion_is_exempt_from_quote_cleaning(self):
        line = "object '거실 TV': assertion 'value != NULL' failed on 'my speaker'"
        self.assertEqual(redact.redact_line(line, strict=False),
                         "object '<text>': assertion 'value != NULL' failed on '<text>'")

    def test_old_controller_logs_do_not_expose_unknown_arguments(self):
        command = "rg35xxh-switchbt: subcommand 0x77"
        for strict in (False, True):
            self.assertEqual(redact.redact_line(command + " 01 58 6a 11 14 c4 00 08", strict), command)
            self.assertEqual(redact.redact_line(command, strict), command)
            for code in ("01", "11"):
                self.assertIsNone(redact.redact_line(f"rg35xxh-switchbt: subcommand 0x{code} 01 02", strict))
        known = "rg35xxh-switchbt: subcommand 0x03 30"
        self.assertEqual(redact.redact_line(known), known)

    def test_only_complete_secrets_are_replaced(self):
        for value in ("'first middle last'", '"first \\"middle\\" last"', "single"):
            suffix = " failed" if value != "single" else ""
            cleaned, found = redact.private_text("password: " + value + suffix)
            self.assertEqual(cleaned, "password: <password>" + suffix)
            self.assertEqual(found, ["a password or key"])
            self.assertEqual(redact.private_text(cleaned), (cleaned, []))
        for kind in ("OPENSSH PRIVATE KEY", "PRIVATE KEY", "EC PRIVATE KEY"):
            block = f"-----BEGIN {kind}-----\ndummy\nlast\n-----END {kind}-----"
            self.assertEqual(redact.private_text(f"start {block}\n{block} end"),
                             ("start <key>\n<key> end", ["a password or key"]))

    def test_uncertain_secret_boundaries_keep_the_warning(self):
        start = "-----BEGIN OPENSSH PRIVATE KEY-----\ndummy\nlast"
        for text in ("passphrase: ghp_" + "a1" * 18 + " more words",
                     start + "\n" + start + "\n-----END OPENSSH PRIVATE KEY-----",
                     "dummy\n-----END PRIVATE KEY-----"):
            with self.subTest(text=text):
                cleaned, _ = redact.private_text(text)
                self.assertIn("a password or key", redact.private_text(cleaned)[1])
        for value in ("passphrase: first middle last", "password='first last", start,
                      start + "\n-----END PRIVATE KEY-----"):
            with self.subTest(value=value):
                cleaned, found = redact.private_text(value + "\nmail test@example.org")
                self.assertEqual(cleaned, value + "\nmail <email>")
                self.assertIn("a password or key", found)
                self.assertEqual(redact.private_text(cleaned), (cleaned, ["a password or key"]))

    def test_ipv6_candidates_are_bounded(self):
        # Reject an impossible candidate before trying to split it into fields.
        self.assertIsNone(redact._IPV6.search(":" * 4096))
        for value in ("2001:db8::1", "fe80::1%wlan0/64", "ffff:ffff:ffff:ffff:ffff:ffff:192.0.2.1"):
            self.assertEqual(redact.private_text(value), ("<ip>", ["a network address"]))
            self.assertEqual(redact.redact_line(value, strict=False), "<ip>")

    def test_private_text_in_what_people_type(self):
        for text, cleaned, found in (
                ("My Wi-Fi password: hunter2 fails", "My Wi-Fi password: hunter2 fails", ["a password or key"]),
                ("token ghp_" + "a1" * 18, "token <key>", ["a password or key"]),
                ("write to river@example.com, or +82 10-1234-5678", "write to <email>, or <phone>",
                 ["an e-mail address", "a phone number"]),
                ("call 010-1234-5678", "call <phone>", ["a phone number"]),
                ("pads C4:14:11:6A:58:63 at 192.168.0.12", "pads <mac> at <ip>",
                 ["a device address", "a network address"])):
            self.assertEqual(redact.private_text(text), (cleaned, found))
        for text in ("Sound stops after 10-15 minutes", "v0.6.6 on 2026-12-27 at 10:00:05", "1920x1080@60.000 flickers",
                     "0bda:a729 isn't found", "Wi-Fi password is refused", "http://127.0.0.1:8080 works", "준수: 안 돼요",
                     "issue 640-480-60", "It froze 3 times, 100 % battery"):
            self.assertEqual(redact.private_text(text), (text, []))
