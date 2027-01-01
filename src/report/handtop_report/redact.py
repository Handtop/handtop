"""Redact local identifiers and keep only recognizable diagnostic messages."""

import getpass
import ipaddress
import re
import socket
import unicodedata
from functools import lru_cache
from urllib.parse import urlsplit

HANDTOP_UNITS = (
    "handtop-update-apply.service", "handtop-update-boot-check.service",
    "rg35xxh-panel.service", "rg35xxh-btpad.service", "rg35xxh-btclassic.service",
    "rg35xxh-switchbt.service", "rg35xxh-usbpad.service", "rg35xxh-switchpad.service",
    "handtop-bluetooth-wake.service", "handtop-stick-lights.service", "systemd-suspend.service",
    "sleep.target", "suspend.target",
)
SYSTEM_UNITS = (
    "systemd-journald.service", "systemd-udevd.service", "systemd-logind.service",
    "systemd-resolved.service", "systemd-timesyncd.service", "NetworkManager.service",
    "wpa_supplicant.service", "iwd.service", "bluetooth.service", "dbus.service",
    "boot-firmware.mount", "rg35xxh-hwinit.service", "rg35xxh-wifi-import.service",
    "rg35xxh-resize-root.service", "rg35xxh-swapfile.service", "rg35xxh-ssh-keygen.service",
)
FAILED_UNITS = frozenset(HANDTOP_UNITS + SYSTEM_UNITS)

# Device and state values in the log grammars are finite or structured.
_WIFI = r"(?:wlan[0-9]+|wlp[0-9]+s[0-9]+(?:f[0-9]+)?|wlx<mac>)"
_INTERFACE = rf"(?:{_WIFI}|lo|eth[0-9]+|enp[0-9]+s[0-9]+|p2p-dev-{_WIFI}|hci[0-9]+)"
_NETWORK_STATE = (r"(?:unknown|unmanaged|unavailable|disconnected|prepare|config|need-auth|ip-config|"
                  r"ip-check|secondaries|activated|deactivating|failed|connecting|connected|"
                  r"disconnecting|autoconnect_quick|autoconnect_full|roaming)")
_NM_REASON = (r"(?:none|now-managed|connection-assumed|carrier-changed|supplicant-disconnect|"
              r"supplicant-timeout|config-failed|user-requested|no-secrets|ip-config-unavailable)")
_RADIO_ERROR = r"(?:WRONG_KEY|CONN_FAILED|AUTH_FAILED|NO_SSID_FOUND)"
_UNIT = "(?:" + "|".join(re.escape(unit) for unit in sorted(FAILED_UNITS)) + ")"
_UNIT_RESULT = (r"failed with result '(?:exit-code|signal|timeout|resources|start-limit-hit|core-dump|dependency|"
                r"watchdog|oom-kill|protocol)'|(?:main|control) process exited, code=(?:exited|killed|dumped), "
                r"status=[0-9]{1,3}(?:/(?:FAILURE|TERM|KILL|SEGV))?")
_STATE_FILES = (
    "labwc.log", "session/waybar.log", "session/inputd.log", "session/kanshi.log",
    "rg35xxh/theme/theme.env",
)
_PATH_VALUE = r"(?:<path>|<serial>|panel-switched|" + "|".join(
    re.escape(path.rsplit("/", 1)[-1]) for path in _STATE_FILES) + r")"
_ERROR = (r"(?:Permission denied|No such file or directory|Input/output error|Device or resource busy|"
          r"Resource temporarily unavailable|Connection refused|Operation not permitted|"
          r"Connection reset by peer|Connection timed out|Invalid argument|No space left on device|"
          r"No such device|Broken pipe|Network is unreachable|Read-only file system)")
_VARIANT = r"(?:regular|rev[0-9]{1,2}|v[0-9]{1,2})"
_PANEL_REASON = rf"(?:panel\.txt says {_VARIANT}|board pin P[A-Z][0-9]{{1,2}} = [01] \({_VARIANT} panel\))"
_OUTPUT = r"(?:DSI|HDMI-A|eDP|DP)-[0-9]{1,2}"
_DISK = r"(?:mmcblk[0-9]+(?:p[0-9]+)?|sd[a-z](?:[0-9]+)?|nvme[0-9]+n[0-9]+(?:p[0-9]+)?)"
_PAD = r"(?:BT Controller|BT Xbox LE|BT Xbox Classic|BT Switch|USB Xbox|USB Switch|External controller)"
_CONTROLLER_NAME = r"(?:Pro Controller|Handtop \(Xbox\)|Handtop Gamepad)"
_ERRNO = r"(?:\[Errno [0-9]{1,3}\] )?"

# A log can contain private text without any recognizable identifier. Full matches let us
# retain known status messages and error codes without treating arbitrary log text as safe.
_SAFE_MESSAGES = re.compile("|".join((
    rf"(?:{_INTERFACE}:)?{_NETWORK_STATE}:(?:<network>|--)",
    rf"(?:device \({_INTERFACE}\): |{_INTERFACE}: )?state change: {_NETWORK_STATE} -> {_NETWORK_STATE}"
    rf"(?: \(reason '{_NM_REASON}', sys-iface-state: '(?:managed|external|assume)'\))?",
    rf"event: state, old: {_NETWORK_STATE}, new: {_NETWORK_STATE}",
    r"event: connect-info, ssid: <network>, bss: <mac>",
    r"Activation: starting connection <network> \(<serial>\)",
    rf"device \({_INTERFACE}\): Activation: (?:starting connection <network> \(<serial>\)|failed for connection <network>)",
    rf"(?:{_WIFI}: )?(?:Trying to associate with SSID <network>|Associated with <mac>)",
    rf"(?:{_WIFI}: )?CTRL-EVENT-CONNECTED - Connection to <mac> completed \[id=[0-9]{{1,4}} id_str=(?:<network>)?\]",
    rf"(?:{_WIFI}: )?CTRL-EVENT-DISCONNECTED bssid=<mac> reason=[0-9]{{1,3}} locally_generated=[01]",
    rf"(?:{_WIFI}: )?CTRL-EVENT-SSID-TEMP-DISABLED id=[0-9]{{1,4}} ssid=<network> "
    rf"auth_failures=[0-9]{{1,4}} duration=[0-9]{{1,5}} reason={_RADIO_ERROR}",
    rf"(?:{_WIFI}: )?CTRL-EVENT-SCAN-FAILED ret=-?[0-9]{{1,4}}",
    rf"{_INTERFACE}: (?:link is (?:up|down)|lost carrier|gained carrier|authentication timed out)",
    rf"{_INTERFACE}: (?:IPv[46] address|address) <ip>(?: (?:added|removed|expired))?",
    r"Bluetooth: hci[0-9]+: (?:command 0x[0-9a-f]{4} tx timeout|"
    r"unexpected event for opcode 0x[0-9a-f]{4}|failed to reset device(?: \(-[0-9]{1,4}\))?)",
    r"(?:Bluetooth: )?(?:Device )?<mac> (?:connected|disconnected|connection failed)",
    r"profiles/input/device\.c:[a-z_]+\(\) (?:Failed to connect|Connection refused)(?:: <mac>)?",
    rf"(?:(?:systemd|systemd-logind): )?(?:{_UNIT}: )?(?:{_UNIT_RESULT})\.?",
    r"(?:New|Removed) session [0-9]{1,6}(?: of user <user>)?\.?",
    r"Failed to start session for user <user>(?:: Permission denied)?\.?",
    r"Temporary failure in name resolution for <host>",
    r"host <host> (?:unreachable|timed out)",
    r"(?:notification (?:sent|failed)|delivery failed) (?:to|for) <email>",
    r"(?:Reached target|Stopped target) (?:sleep\.target - Sleep|suspend\.target - Suspend)\.?",
    r"(?:Starting|Finished) systemd-suspend\.service - System Suspend\.?",
    r"(?:Performing sleep operation '(?:suspend|suspend-then-hibernate|hibernate)'|"
    r"System returned from sleep operation '(?:suspend|suspend-then-hibernate|hibernate)'|"
    r"The system (?:will suspend now|has resumed from sleep))\.?",
    r"PM: suspend (?:entry \((?:s2idle|deep|shallow)\)|exit)",
    r"(?:mmc[0-9]+|usb [0-9]+-[0-9]+(?:\.[0-9]+)*): (?:error -[0-9]{1,4} (?:whilst "
    r"initialising SD card|setting bus speed)|device descriptor read/[0-9]{1,4}, error -[0-9]{1,4}|"
    r"SerialNumber: <serial>)",
    rf"(?:I/O error, dev {_DISK}, sector [0-9]{{1,15}}(?: op 0x[0-9a-f]{{1,8}}\((?:READ|WRITE)\))?"
    r"(?: flags 0x[0-9a-f]{1,8}(?: phys_seg [0-9]{1,6})?(?: prio class [0-9])?)?|"
    rf"Buffer I/O error on dev {_DISK}, logical block [0-9]{{1,15}}, (?:async|lost sync) page (?:read|write))",
    rf"(?:EXT4-fs|FAT-fs) \({_DISK}\): (?:mounted filesystem <serial> r/[ow] with "
    r"(?:ordered|writeback|journalled) data mode\.?(?: Quota mode: (?:none|journalled)\.)?|"
    r"Volume was not properly unmounted\. Some data may be corrupt\. Please run fsck\.)",
    rf"{_DISK}: (?:serial(?: number)?|uuid|partuuid|ID_SERIAL(?:_SHORT)?|ID_FS_UUID)[:=] <serial>",
    rf"(?:can't|cannot|could not|failed to) (?:open|read|write|load) ['\"]?{_PATH_VALUE}['\"]?"
    rf"(?:: {_ERRNO}{_ERROR})?\.?",
    rf"rg35xxh-panel: (?:dtb\.img matches the screen panel \({_VARIANT}; {_PANEL_REASON}\)|"
    rf"{_PANEL_REASON}, but dtb\.img is for the {_VARIANT} panel: switching to dtb-{_VARIANT}\.img and restarting|"
    r"could not open or lock the boot partition|dry run: not restarting)"
    rf"(?:: {_ERRNO}{_ERROR}(?:: ['\"]?{_PATH_VALUE}['\"]?)?)?",
    r"(?:rg35xxh-inputd watchdog: )?(?:another rg35xxh-inputd still runs; not starting a second one|"
    r"rumble not available|on-screen keyboard process ready \(pid [0-9]{1,8}\)|"
    r"gamepad mode: virtual Xbox pad created|desktop mode: virtual pad removed|"
    r"on-screen keyboard (?:shown|hidden)|clean exit: gamepad, vibration and virtual devices released|"
    r"lid: (?:opened|closed|rg35xxh-sleep exited with status [0-9]{1,3}))"
    rf"(?:: {_ERRNO}{_ERROR})?",
    rf"(?:gamepad|lid|touch|power|volume|joystick): {_PATH_VALUE}(?: \({_PATH_VALUE}\))?",
    rf"cannot grab (?:gamepad|lid|touch|power|volume) \({_PATH_VALUE}\), try [0-9]+/[0-9]+:"
    rf" {_ERRNO}{_ERROR}",
    rf"(?:read error on|device lost:) {_PATH_VALUE}(?:: {_ERRNO}{_ERROR}| \({_ERRNO}{_ERROR}\), restarting)",
    rf"{_PAD}: (?:connected to {_PATH_VALUE}|disconnected|service ended, back to desktop mode|"
    rf"cannot connect to {_PATH_VALUE}: {_ERRNO}{_ERROR}|send failed: {_ERRNO}{_ERROR})",
    r"rg35xxh-(?:btpad|switchbt|usbpad): (?:connected|disconnected|"
    r"waiting for host|Bluetooth adapter unavailable|No UDC found|Bluetooth peer <mac> (?:connected|disconnected)|"
    r"(?:pairing accepted:|connected to|reconnected to) <mac>|connected to (?:a Switch or PC|a PC)|"
    r"input daemon connected \((?:Switch controller mode|wired controller mode|BT Controller mode|"
    r"BT Controller mode, better compatibility|Switch Controller mode, Bluetooth)\)|"
    r"input daemon disconnected: stopping(?: (?:wired controller mode|BT Controller mode))?|"
    # Reject pairing and flash writes. Older logs can include the peer address in their bytes.
    r"input daemon did not connect within 60 s: stopping|stopped(?: \((?:xbox|generic) profile\))?|"
    r"Bluetooth adapter: (?:none|hci[0-9]+ \((?:built-in|usb)\))|(?:the Bluetooth adapter is gone|no Bluetooth adapter): stopping|"
    rf"bluetoothd: (?:original|Xbox controller|{_CONTROLLER_NAME}) identity(?: usb:[0-9a-f:]{{1,20}}(?: 0x[0-9a-f]{{1,8}})?)?|"
    r"classic Bluetooth (?:on|off \(BLE only while BT Controller mode is on\))|Bluetooth was blocked \(rfkill\): unblocked|"
    rf"GATT gamepad service registered|HID record registered; '{_CONTROLLER_NAME}', <mac>|"
    rf"advertising as '{_CONTROLLER_NAME}'|advertisement released|"
    r"advertising not ready \(org\.bluez\.Error\.[A-Za-z]{1,40}(?:: Failed to register advertisement)?\), retrying|"
    r"incoming channel [0-9]{1,3} from <mac>|trusted <mac>|pairing cancelled|"
    r"(?:host trusted \(subscribed to the gamepad\)|unpaired \(paired during the mode, never used it\)): <mac>|"
    rf"reconnect to <mac> failed: {_ERRNO}(?:{_ERROR}|Host is down|No route to host|timed out)|"
    rf"disconnected: (?:channel [0-9]{{1,3}} closed|virtual cable unplug|mode ended|a different host connected|"
    rf"send failed: {_ERRNO}{_ERROR})|input report mode 0x[0-9a-f]{{2}}|"
    r"subcommand 0x(?P<command>[0-9a-f]{2})(?: [0-9a-f]{2}){0,8}|"
    r"player lights [01]{4}|vibration (?:on|off)|gadget removed|USB gadget on [a-z0-9.-]{1,40} \([^()]{1,40}\))",
    rf"(?:rg35xxh-display: |kanshi: )?(?:output )?{_OUTPUT} (?:connected|disconnected|enabled|disabled)"
    rf"(?: at [0-9]{{2,5}}x[0-9]{{2,5}})?",
    r"applying configuration '(?:handheld|docked|fallback)'",
    rf"(?:rg35xxh-display: )?wlr-randr (?:--output {_OUTPUT} )?(?:--on|--off): {_ERRNO}{_ERROR}",
    r"(?:rg35xxh-waybar: )?waybar exited \(status [0-9]{1,3} after [0-9]{1,9} s\), restarting in [0-9]{1,3} s",
    rf"(?:output )?{_OUTPUT} (?:was removed|failed to configure|failed to commit)",
    r"(?:Unable|Failed) to (?:open Wayland display|create renderer|create backend|connect to the Wayland display)\.?",
    r"Bar configured \(width: [0-9]{1,5}, height: [0-9]{1,5}\) for output: " + _OUTPUT,
    rf"(?:handtop-update: )?(?:failed to (?:download|fetch)|download failed for) "
    r"(?:https?://<(?:host|ip)>(?:/<path>)?|<path>)(?:: (?:HTTP [0-9]{3}|Connection timed out))?",
    r"(?:handtop-update: )?(?:attempt [0-9]{1,2} of [0-9]{1,2}|finished the cleanup a cut interrupted|"
    r"the result was recorded before a cut: finishing)",
    r"(?:handtop-update: )?(?:update|boot check|package install) (?:failed|timed out|completed)"
    r"(?:: exit (?:status|code) [0-9]{1,3})?\.?",
)), re.IGNORECASE)

_STAMP = r"[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}:[0-9]{2}(?:[.,][0-9]{1,6})?"
_DAEMON_PREFIX = re.compile(r"^(?:NetworkManager|wpa_supplicant|iwd|bluetoothd|systemd(?:-logind)?)"
                            r"(?:\[[0-9]{1,8}\])?: ", re.IGNORECASE)
_FRAMING = re.compile(
    rf"^(?:\[{_STAMP}\] \[(?:debug|info|warning|error|critical)\] |"
    rf"{_STAMP} (?:(?:DEBUG|INFO|WARNING|ERROR|CRITICAL) )?|"
    r"[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3} \[[^\[\]]+\] |"
    r"<(?:warn|warning|err|error|info)> +\[[0-9]+(?:\.[0-9]+)?\] +)",
    re.IGNORECASE,
)
_WAYBAR_STAMP = re.compile(rf"^(rg35xxh-waybar: ){_STAMP} ")
_DEBUG_LOG = re.compile(r"\bDEBUG\b|clipboard|key events?:|^key 0x|^macro\b", re.IGNORECASE)
_NMCLI = re.compile(rf"^({_INTERFACE}):({_NETWORK_STATE}):(.+)$", re.IGNORECASE)
_QUOTED = r"""(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')"""
_NETWORK_FIELD = re.compile(rf"(\b(?:e?ssid|network(?: name)?|connection(?: name)?|id_str)"
                            rf"(?: *[=:] *| +)){_QUOTED}", re.IGNORECASE)
_IWD_FIELD = re.compile(r"^(event: connect-info, ssid: ).+(, bss: )", re.IGNORECASE)
_URL = re.compile(r"""\b[a-z][a-z0-9+.-]*://[^\s<>'"`]+""", re.IGNORECASE)
_EMAIL = re.compile(r"(?<![\w.@+-])[\w.!#$%&'*+/=?^_`{|}~-]+@[\w-]+(?:\.[\w-]+)+")
# These have the shape of an e-mail address: a screen mode, "1920x1080@60.000", and a service of one
# adapter or terminal, "handtop-mpris-proxy@hci0.service".
_NOT_EMAIL = re.compile(r"(?:[a-z]+=)?[0-9]{2,5}x[0-9]{2,5}@[0-9.]+(?:Hz)?|"
                        r"[a-z][a-z0-9-]*@(?:hci[0-9]{1,2}|tty[A-Z]{0,3}[0-9]{1,2}|[0-9]{1,5})\.service")
# A kernel or library pointer differs each time; without it, repeats are one line.
_POINTER = re.compile(r"\b0x[0-9a-f]{8,16}\b")
# WirePlumber builds USB card and node names from the bus ID, including the hardware serial.
_USB_ALSA = re.compile(r"alsa_(?:card|input|output)\.usb-[\w.-]+", re.IGNORECASE)
_MAC = re.compile(r"(?<![\w:])(?:[0-9a-f]{2}([:_-])(?:[0-9a-f]{2}\1){4}[0-9a-f]{2}|"
                  r"[0-9a-f]{4}(?:\.[0-9a-f]{4}){2})(?![\w:])", re.IGNORECASE)
_BLUEZ_DEVICE = re.compile(r"/org/bluez/hci[0-9]+/dev_(?:[0-9a-f]{2}_){5}[0-9a-f]{2}(?![\w_])",
                           re.IGNORECASE)
_COMPACT_MAC = re.compile(r"(\b(?:bssid|mac(?: address)?|bdaddr)[:=] *|(?<=\bwlx))"
                          r"[0-9a-f]{12}(?![0-9a-f])", re.IGNORECASE)
# Bound both sides of the split so a long run of colons cannot trigger quadratic backtracking.
_IPV6 = re.compile(r"(?<![\w:])(?:[0-9a-f]{0,4}:){2,8}[0-9a-f:.]{0,39}"
                   r"(?:%[\w.-]+)?(?:/[0-9]{1,3})?(?![\w:])", re.IGNORECASE)
_IPV4 = re.compile(r"(?<![\w.])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?:/[0-9]{1,3})?(?![\w]|\.[0-9])")
_UUID = re.compile(r"(?<![0-9a-f])[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}(?![0-9a-f])",
                   re.IGNORECASE)
_SERIAL = re.compile(r"(\b(?:serial(?: *number)?|uuid|partuuid|id_(?:serial(?:_short)?|fs_uuid)|wwn)"
                     r" *[:=] *).+$", re.IGNORECASE)
_PATH = re.compile(r"""(?<![\w<:/])(?:"(?:~?/|[.]{1,2}/)[^"]*"|'(?:~?/|[.]{1,2}/)[^']*'|"""
                   r"""(?:~?/|[.]{1,2}/)(?!<)(?:\\ |[^\s'"`<>,:;()\[\]])+)""")


# Diagnostic mode (kernel, system services, sound, Handtop's own units): a line is kept once the
# identifiers above are replaced, except for the parts below. Network daemons and session logs stay in
# strict mode, where only the known messages above survive.
# A generated unit ID can be the escaped mount path or disk label. systemd can repeat
# it and its free-form description in the same message, or put the ID only in UNIT.
_STORAGE_UNIT = re.compile(r"(?<![\w.\\:@-])[\w.\\:@-]+\.(mount|automount|device)(?![\w.-])")
_STORAGE_RESULT = re.compile(
    rf"\b(?:{_UNIT_RESULT}\.?|(?:mounting|remounting|unmounting|mount process) timed out\.(?: (?:Terminating|Killing)\.)?|"
    r"timed out waiting for device|failed unmounting|failed to mount|dependency failed|timed out|failed)(?!\w)\.?",
    re.IGNORECASE)
# Kernel warning dumps: the "WARNING: ..." or "BUG: ..." header is kept, the registers and call trace are
# noise (and kernel addresses).
_DUMP = re.compile(r"^(?:(?:x[0-9]{1,2}|pc|lr|sp) ?: |pstate: |Call trace:|Modules linked in:|"
                   r"Hardware name: |Workqueue: |CPU: [0-9]+ UID: |Tainted: |---\[ end trace|"
                   r"</?TASK>|\S+\+0x[0-9a-f]+/0x[0-9a-f]+)")
# Kernel lines that carry names people choose: USB strings, input and HID device names.
_USB_STRING = re.compile(r"^(usb [0-9]+-[0-9]+(?:\.[0-9]+)*: (?:Product|Manufacturer)): .*$")
_INPUT_NAME = re.compile(r"^(input: ).+?( as <path>)$")
_HID_NAME = re.compile(r"^(\S+ \S+: input(?:,\S+)?: \S+ HID v[0-9.]+ \S+ )\[.*\]( on .*)?$")
_NAME_FIELD = re.compile(rf"(\b(?:name|alias)(?: *[=:] *| +)){_QUOTED}", re.IGNORECASE)
# An unquoted name runs to the next separator: it may have spaces ("name=Living room speaker").
_NAME_VALUE = re.compile(r"(\b(?:name|alias) *[=:] *)(?!<name>)[^,;()\[\]]+", re.IGNORECASE)
# A quoted value that looks like an identifier (a rule name, a factory, a property) stays; any other
# quoted text could be something a person wrote.
_CODE_WORD = re.compile(r"[A-Za-z0-9_.:/-]*[_.:/-][A-Za-z0-9_.:/-]*|<[a-z]+>|"
                        # how systemd says a service ended, and the kinds of sleep
                        r"signal|timeout|resources|dependency|watchdog|protocol|suspend|hibernate")
# What a program checked, "assertion 'value != NULL' failed": its source code, not someone's words.
_QUOTED_TEXT = re.compile(r"assertion '[^']{1,120}' failed|" + _QUOTED)


def _quoted(match):
    if match[0].startswith("assertion "):
        return match[0]
    text = match[0][1:-1]
    return match[0] if _CODE_WORD.fullmatch(text) else match[0][0] + "<text>" + match[0][0]


def _connector(name):
    return name if re.fullmatch(_OUTPUT, name) else "<output>"


def _display(line):
    # Old Display logs can name a virtual output, including spaces, in three places.
    prefix = "rg35xxh-display: " if line.startswith("rg35xxh-display: ") else ""
    text = line.removeprefix(prefix).lstrip()
    summary = " on cur=" in text or " off cur=" in text
    if text.startswith("wlr-randr --output ") and not summary:
        # The subprocess exception repeats the complete argument list with Python quoting.
        command, _, error = text.partition(": Command ")
        if error:
            result = re.search(r"(returned non-zero exit status [0-9]+\.|timed out after [0-9.]+ seconds)$", error)
            if not result:
                return None
            text = command + ": " + result[0]
        args = re.fullmatch(r"wlr-randr --output (.+) (--(?:on|off)\b.*)", text)
        return f"{prefix}wlr-randr --output {_connector(args[1])} {args[2]}" if args else None
    retry = re.fullmatch(r"(.+) (did not (?:apply transform|accept a mode with transform) [a-z0-9-]+; "
                         r"trying (?:normal|[0-9x@.]+)(?: \| .*)?)", text)
    if retry:
        text = _connector(retry[1]) + " " + retry[2]
    if summary:
        action, bar, heads = text.partition(" | ")
        if not bar:
            heads, action = text, ""
        parts = []
        for head in heads.split("; "):
            state = re.fullmatch(r"(.+) ((?:on|off) cur=[0-9x@.-]+(?: transform=[a-z0-9-]+ modes=[0-9]+)? "
                                 r"pref=[0-9x@.-]+)", head)
            if not state:
                return None
            parts.append(_connector(state[1]) + " " + state[2])
        text = action + bar + "; ".join(parts)
    return prefix + text


def _diagnostic(line):
    if _DUMP.match(line):
        return None
    line = _USB_STRING.sub(r"\1: <name>", line)
    line = _INPUT_NAME.sub(r"\1<name>\2", line)
    line = _POINTER.sub("<address>", line)
    line = _HID_NAME.sub(lambda match: match[1] + "[<name>]" + (match[2] or ""), line)
    line = _NAME_FIELD.sub(r"\1<name>", line)
    line = _NAME_VALUE.sub(r"\1<name>", line)
    return _QUOTED_TEXT.sub(_quoted, line)


@lru_cache(maxsize=1)
def _local_names():
    # gethostname is local. Looking up an FQDN can ask a resolver.
    names = []
    for read, placeholder in ((socket.gethostname, "<host>"), (getpass.getuser, "<user>")):
        try:
            value = read().rstrip(".")
        except (OSError, KeyError):
            continue
        if value:
            names.append((value, placeholder))
            if placeholder == "<host>" and "." in value:
                names.append((value.split(".", 1)[0], placeholder))
    patterns = []
    for name, placeholder in sorted(names, key=lambda pair: -len(pair[0])):
        suffix = r"(?:\.[\w-]+)*" if placeholder == "<host>" else ""
        pattern = r"(?<![\w.<-])" + re.escape(name) + suffix + r"(?![\w>-])"
        patterns.append((re.compile(pattern, re.IGNORECASE), placeholder))
    return tuple(patterns)


def _url(match):
    value = match[0].removesuffix(":")
    suffix = ":" if value != match[0] else ""
    try:
        url = urlsplit(value)
        host = url.hostname
    except ValueError:
        return "<path>"
    if not host or url.scheme not in ("http", "https"):
        return "<path>"
    try:
        ipaddress.ip_address(host)
    except ValueError:
        address = "<host>"
    else:
        address = "<ip>"
    path = "/<path>" if url.path not in ("", "/") else ""
    return f"{url.scheme}://{address}{path}{suffix}"


def _email(match):
    return match[0] if _NOT_EMAIL.fullmatch(match[0]) else "<email>"


def _ipv6(match):
    value = match[0].rstrip(".")
    address = value.split("/", 1)[0].split("%", 1)[0]
    try:
        ipaddress.IPv6Address(address)
    except ValueError:
        return match[0]
    return "<ip>" + match[0][len(value):]


def _path(match):
    path = match[0].strip("'\"")
    if path == "/var/lib/rg35xxh/panel-switched":
        return "panel-switched"
    if path.startswith("/dev/disk/by-"):
        return "<serial>"
    local_state = re.fullmatch(r"(?:/home/[^/]+|/root|~)/\.local/state/(.+)", path)
    if local_state and local_state[1] in _STATE_FILES:
        return local_state[1].rsplit("/", 1)[-1]
    return "<path>"


def redact_line(line, strict=True, *, unit=None) -> str | None:
    """Return safe diagnostic text, or drop a line whose contents are uncertain.

    strict: keep only known messages (network daemons, session logs). Otherwise keep the line with its
    identifiers, chosen names and free quoted text replaced (kernel, system services, sound, Handtop).
    """
    if not isinstance(line, str) or len(line) > 4096:
        return None
    if "\ufffd" in line or any(unicodedata.category(char) in ("Cc", "Cf", "Cs", "Zl", "Zp") for char in line):
        return None
    line = line.strip()
    if _DEBUG_LOG.search(line):
        return None
    line = _DAEMON_PREFIX.sub("", line, count=1)
    line = _FRAMING.sub("", line, count=1)
    line = _WAYBAR_STAMP.sub(r"\1", line, count=1)
    if not strict:
        for match in _STORAGE_UNIT.finditer(f"{unit} {line}" if isinstance(unit, str) else line):
            if match[0] not in FAILED_UNITS:
                result = _STORAGE_RESULT.search(line)
                return f"{match[1]}: {result[0]}" if result else None
        if " cur=" in line or "wlr-randr --output " in line or " did not " in line:
            line = _display(line)
            if line is None:
                return None
        # Filesystem errors quote even simple basenames, which otherwise look like code words.
        # A single name can itself contain quotes. EXT4 also prints an unquoted path with spaces.
        if line.startswith(("EXT4-fs", "FAT-fs", "exFAT-fs", "ntfs3", "BTRFS", "XFS")):
            line = re.sub(r": path .+", ": path <path>", line)
            line = re.sub(r"""(['"]).*\1""", "'<path>'", line)
    line = _USB_ALSA.sub("USB", line)
    line = _URL.sub(_url, line)
    line = _EMAIL.sub(_email, line)
    line = _NETWORK_FIELD.sub(r"\1<network>", line)
    line = _IWD_FIELD.sub(r"\1<network>\2", line)
    line = _IPV6.sub(_ipv6, line)
    line = _BLUEZ_DEVICE.sub("<mac>", line)
    line = _MAC.sub("<mac>", line)
    line = _COMPACT_MAC.sub(r"\1<mac>", line)
    line = _IPV4.sub("<ip>", line)
    line = _UUID.sub("<serial>", line)
    line = _SERIAL.sub(lambda match: match[1].rstrip() + " <serial>", line)
    line = _PATH.sub(_path, line)
    for name, placeholder in _local_names():
        line = name.sub(placeholder, line)
    nmcli = _NMCLI.fullmatch(line)
    if nmcli:
        line = f"{nmcli[1]}:{nmcli[2]}:" + ("--" if nmcli[3] == "--" else "<network>")
    safe = _SAFE_MESSAGES.fullmatch(line)
    if safe:
        if safe["command"] in ("01", "11"):
            return None
        if safe["command"] and safe["command"] not in ("02", "03", "04", "10", "21", "30", "48"):
            return line[:safe.end("command")]
        return line
    return None if strict else _diagnostic(line)


# ---- text people type ----------------------------------------------------------------------------
# Not the diagnostics above: a title or description is kept as written. This only points out what looks
# private, and replaces it if the person wants that.
_PHONE = re.compile(r"(?<![\w.+-])(?:\+[0-9]{1,3}[ .-]?(?:\(?[0-9]{1,4}\)?[ .-]?){2,4}[0-9]{2,4}|"
                    r"0[0-9]{1,2}-[0-9]{3,4}-[0-9]{4})(?![\w-])")
_KEY_TYPE = r"[A-Z0-9 ]*PRIVATE KEY"
_KEY = re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,}|"
                  r"tskey-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16})\b|"
                  rf"-----BEGIN ({_KEY_TYPE})-----(?:(?!-----BEGIN ).)*?-----END \1-----", re.DOTALL)
_PASSWORD_FIELD = r"\b(?:password|passwd|passphrase|passcode|psk|wi-?fi key)\s*[:=]\s*"
# Without quotes the next word could still be part of the password. Only take a lone value.
_PASSWORD = re.compile(rf"""({_PASSWORD_FIELD})(?:{_QUOTED}(?=$|[\s,.;!?])|[^\s'"<]\S*(?=[ \t]*$))""",
                       re.IGNORECASE | re.MULTILINE)
_UNRESOLVED = re.compile(rf"-----(?:BEGIN|END) {_KEY_TYPE}\b|{_PASSWORD_FIELD}(?!<password>|<key>[ \t]*$)\S",
                         re.IGNORECASE | re.MULTILINE)


def _address(match):
    value = match[0].split("/", 1)[0].split("%", 1)[0].rstrip(".")
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return match[0]
    return match[0] if address.is_loopback or address.is_unspecified else "<ip>"


_PRIVATE = (
    ("a password or key", _KEY, "<key>"), ("a password or key", _PASSWORD, r"\1<password>"),
    ("an e-mail address", _EMAIL, _email), ("a device address", _MAC, "<mac>"),
    ("a network address", _IPV6, _address), ("a network address", _IPV4, _address),
    ("a serial number or ID", _UUID, "<serial>"), ("a phone number", _PHONE, "<phone>"),
)


def private_text(text) -> tuple[str, list[str]]:
    """(the text with what looks private replaced, what was found in plain words)."""
    found = []
    for name, pattern, replacement in _PRIVATE:
        changed = pattern.sub(replacement, text)
        if changed != text and name not in found:
            found.append(name)
        text = changed
    if _UNRESOLVED.search(text) and "a password or key" not in found:
        found.append("a password or key")
    return text, found
