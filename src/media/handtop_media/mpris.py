"""Music for headphone buttons and media keys: the desktop's standard for that (MPRIS) on the session bus.

Not Debian's mpv-mpris, which Videos uses: that one runs GLib's default main loop on its own thread. In
an app with a window that is the window's loop, and closing the window then waited for itself."""
from gi.repository import Gio, GLib

NAME = "org.mpris.MediaPlayer2.handtop_music"
PATH = "/org/mpris/MediaPlayer2"
ROOT, PLAYER = "org.mpris.MediaPlayer2", "org.mpris.MediaPlayer2.Player"
XML = """<node>
<interface name="org.mpris.MediaPlayer2">
  <method name="Raise"/><method name="Quit"/>
  <property name="CanQuit" type="b" access="read"/><property name="CanRaise" type="b" access="read"/>
  <property name="HasTrackList" type="b" access="read"/><property name="Identity" type="s" access="read"/>
  <property name="DesktopEntry" type="s" access="read"/>
  <property name="SupportedUriSchemes" type="as" access="read"/>
  <property name="SupportedMimeTypes" type="as" access="read"/>
</interface>
<interface name="org.mpris.MediaPlayer2.Player">
  <method name="Next"/><method name="Previous"/><method name="Pause"/><method name="PlayPause"/>
  <method name="Stop"/><method name="Play"/>
  <method name="Seek"><arg name="Offset" type="x" direction="in"/></method>
  <method name="SetPosition"><arg name="TrackId" type="o" direction="in"/><arg name="Position" type="x" direction="in"/></method>
  <method name="OpenUri"><arg name="Uri" type="s" direction="in"/></method>
  <signal name="Seeked"><arg name="Position" type="x"/></signal>
  <property name="PlaybackStatus" type="s" access="read"/><property name="Rate" type="d" access="read"/>
  <property name="Metadata" type="a{sv}" access="read"/><property name="Volume" type="d" access="read"/>
  <property name="Position" type="x" access="read"/>
  <property name="MinimumRate" type="d" access="read"/><property name="MaximumRate" type="d" access="read"/>
  <property name="CanGoNext" type="b" access="read"/><property name="CanGoPrevious" type="b" access="read"/>
  <property name="CanPlay" type="b" access="read"/><property name="CanPause" type="b" access="read"/>
  <property name="CanSeek" type="b" access="read"/><property name="CanControl" type="b" access="read"/>
</interface></node>"""
V = GLib.Variant


class Mpris:
    def __init__(self, player, raise_, quit_):
        self.player, self.raise_, self.quit_ = player, raise_, quit_
        self.bus, self.told = None, {}
        self.stopped = None
        self.owner = Gio.bus_own_name(Gio.BusType.SESSION, NAME, Gio.BusNameOwnerFlags.NONE, self._on_bus, None, None)

    def _on_bus(self, bus, _name):
        self.bus = bus
        for interface in Gio.DBusNodeInfo.new_for_xml(XML).interfaces:
            bus.register_object(PATH, interface, self._call, self._get, None)

    def close(self):
        Gio.bus_unown_name(self.owner)
        self.bus = None

    # ---- what we say ---------------------------------------------------------------------------
    def values(self):
        """The player's state in MPRIS terms, without the position (that is asked for)."""
        st = self.player.state
        idle = bool(st["idle-active"] or not st["path"])
        if idle or self.player.playing or self.stopped != (st["path"], st["playlist-pos"]):
            self.stopped = None
        title, artist, album = self.player.title()
        song = {}
        if not idle:
            song = {"mpris:trackid": V("o", f"{PATH}/song/{max(0, st['playlist-pos'] or 0)}"),
                    "mpris:length": V("x", int((st["duration"] or 0) * 1e6)),
                    "xesam:title": V("s", title), "xesam:artist": V("as", [artist] if artist else []),
                    "xesam:album": V("s", album)}
        count, pos = st["playlist-count"] or 0, st["playlist-pos"] or 0
        return {"PlaybackStatus": V("s", "Stopped" if idle or self.stopped else "Playing" if self.player.playing else "Paused"),
                "Metadata": V("a{sv}", song), "CanPlay": V("b", not idle), "CanPause": V("b", not idle),
                "CanSeek": V("b", not idle), "CanGoPrevious": V("b", not idle),
                "CanGoNext": V("b", not idle and (pos + 1 < count or self.player.repeat() == "all"))}

    def update(self):
        """After a change in the player: tell who listens, only what is different."""
        if self.bus is None:
            return
        now = self.values()
        new = {k: v for k, v in now.items() if k not in self.told or not v.equal(self.told[k])}
        if new:
            self.told = now
            self.bus.emit_signal(None, PATH, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                                 V("(sa{sv}as)", (PLAYER, new, [])))

    def _get(self, _bus, _sender, _path, interface, name):
        if interface == ROOT:
            return {"CanQuit": V("b", True), "CanRaise": V("b", True), "HasTrackList": V("b", False),
                    "Identity": V("s", "Music"), "DesktopEntry": V("s", "rg35xxh-music"),
                    "SupportedUriSchemes": V("as", []), "SupportedMimeTypes": V("as", [])}[name]
        if name == "Position":
            return V("x", int((self.player.time_pos() or 0) * 1e6))
        if name in ("Rate", "MinimumRate", "MaximumRate", "Volume"):
            return V("d", 1.0)
        return V("b", True) if name == "CanControl" else self.values()[name]

    # ---- what we are told ------------------------------------------------------------------------
    def _call(self, _bus, _sender, _path, _interface, method, args, call):
        try:
            self.do(method, *args.unpack())
        finally:
            call.return_value(None)

    def do(self, method, *args):
        p = self.player
        if method == "Raise":
            self.raise_()
        elif method == "Quit":
            GLib.idle_add(self.quit_)                  # answer first
        elif method == "Next":
            p.next()
        elif method == "Previous":
            p.prev()
        elif method == "Stop" and not p.state["idle-active"]:
            # mpv's stop clears the whole queue. Keep this song loaded for the next Play.
            p.m.command("set", "pause", "yes")
            p.seek(0)
            self.stopped = (p.state["path"], p.state["playlist-pos"])
            # A status query can arrive before mpv reports pause (or it was paused already).
            p._observe("pause", True)
        elif method == "PlayPause":
            self.stopped = None
            p.toggle()
        elif method in ("Play", "Pause") and not p.state["idle-active"]:
            if method == "Play":
                self.stopped = None
            p.m.command("set", "pause", "yes" if method == "Pause" else "no")
        elif method == "Seek":
            p.seek((p.time_pos() or 0) + args[0] / 1e6)
        elif method == "SetPosition":
            p.seek(args[1] / 1e6)
