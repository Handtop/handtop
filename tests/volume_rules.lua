-- Plays WirePlumber for handtop-volume.lua: devices with routes, the "select-routes" event with its
-- second round, saved volumes, and a clock. Run by tests/test_sound_volume.py: lua FILE SCRIPT
local script = arg [1]
local hooks, timers, now = {}, {}, 0

local function plain (t) return t end
local function copy (value)
  if type (value) ~= "table" then return value end
  local out = {}
  for k, v in pairs (value) do out [k] = copy (v) end
  return out
end
local saved = {}
function State (name)
  return {
    load = function () return copy (saved [name] or {}) end,
    save = function (_, data) saved [name] = copy (data); return true end,
  }
end
Log = { open_topic = function () return { notice = function () end } end }
Json = { Raw = function (v) return { parse = function () return v end } end, Array = plain,
         Object = function (t) return { raw = t, to_string = function ()
           local out = {}
           for k, v in pairs (t) do out [k] = type (v) == "table" and v.raw or v end
           return out
         end } end }
Pod = { Object = plain, Array = function (t) return { table.unpack (t, 2) } end }
Constraint, EventInterest = plain, plain
SimpleEventHook = function (h) return { register = function () hooks [h.name] = h end } end
Core = { timeout_add = function (ms, f) table.insert (timers, { at = now + ms, f = f }) end }
local infos = {}
package.loaded ["common-utils"] = { parseParam = plain }
package.loaded ["device-info-cache"] = {
  get_device_info = function (_, d) return infos [d.properties ["device.name"]] end,
  find_route_info = function (info, route) return info [route.index] end }
dofile (script)

local function pass (ms)
  local till = now + ms
  while true do
    table.sort (timers, function (a, b) return a.at < b.at end)
    if not timers [1] or timers [1].at > till then break end
    local t = table.remove (timers, 1)
    now = math.max (now, t.at)
    t.f ()
  end
  now = math.max (now, till)
end

-- routes: { [index] = { name, saved volume or nil, saved mute } }
local function Device (props, routes)
  local d = { properties = props, log = {}, active = nil }
  local info = {}
  for i, r in pairs (routes) do
    info [i] = { index = i, name = r.name, direction = "Output", save = true, active = false }
  end
  infos [props ["device.name"]] = info
  function d.iterate_params ()
    local done = not d.active or d.absent
    return function ()
      if done then return nil end
      done = true
      return { name = routes [d.active].name, direction = "Output", index = d.active, device = 1,
               save = d.save, props = { properties = { channelVolumes = d.volumes,
                                                       channelMap = d.map, mute = d.mute } } }
    end
  end
  local function changed ()
    hooks ["handtop/headset-volume"].execute ({ get_subject = function () return d end })
    for i, r in pairs (info) do r.active = i == d.active end
  end
  function d.set_param (_, _, route)
    local new = d.active ~= route.index
    d.active = route.index
    local volumes = route.props.channelVolumes
    if volumes then d.volumes, d.volume, d.map = volumes, volumes [1], route.props.channelMap end
    d.save = route.save
    d.mute = route.props.mute
    table.insert (d.log, { at = now, route = routes [d.active].name, volume = d.volume, mute = d.mute })
    changed ()
    if new then d:select (route.index) end                -- WirePlumber's second round
  end
  function d.select (_, index)
    local r = routes [index]
    local selected = { ["1"] = { index = index, props = { channelVolumes = r.volumes or
        (r.volume and { r.volume }), channelMap = r.map, mute = r.mute } } }
    hooks ["handtop/route-volume"].execute ({ get_subject = function () return d end,
      get_data = function () return selected end, set_data = function (_, _, v) selected = v end })
    for _, s in pairs (selected) do d:set_param ("Route", { index = s.index, props = s.props, save = true }) end
  end
  function d.user (_, volume, mute)
    d.volume, d.volumes, d.mute, d.save = volume, { volume }, mute, true
    changed ()
  end
  function d.remove ()
    local snapshot = d.properties
    d.properties = {}
    hooks ["handtop/headset-gone"].execute ({ get_subject = function () return d end,
      get_properties = function () return snapshot end })
  end
  return d
end

local failed = false
local function check (what, is, should)
  local ok = is == should or type (is) == "number" and type (should) == "number" and math.abs (is - should) < 1e-6
  if not ok then failed = true; print (("%s: is %s, should be %s"):format (what, tostring (is), tostring (should))) end
end

-- A headset has one volume, also when WirePlumber saved another one for call mode.
local pods = Device ({ ["device.name"] = "bluez_card.A", ["device.api"] = "bluez5" },
  { { name = "music", volume = 0.2, mute = false }, { name = "call", volume = 0.091125, mute = false } })
pods:select (1); pass (3000)
check ("music mode, saved volume", pods.volume, 0.2)
pods:user (0.027, false); pass (100)
pods:select (2); check ("call mode at once", pods.volume, 0.027); pass (3000); check ("call mode later", pods.volume, 0.027)
for _, l in ipairs (pods.log) do check ("never the saved call volume", l.volume == 0.091125, false) end
pods:user (0.01, false); pass (100)
pods:select (1); pass (3000); check ("back in music mode, changed during the call", pods.volume, 0.01)
pods:user (0.01, true); pods:select (2); pass (3000); check ("still muted", pods.mute, true)

-- Something new starts quietly, the speaker and displays at full volume.
local new = Device ({ ["device.name"] = "bluez_card.B", ["device.api"] = "bluez5" }, { { name = "music" } })
new:select (1); pass (3000); check ("new headset", new.volume, 0.064)
local tv = Device ({ ["device.name"] = "alsa_card.platform-soc_ahub1_mach_hdmi", ["device.api"] = "alsa",
  ["device.form-factor"] = "internal" }, { { name = "analog-output" } })
tv:select (1); pass (3000); check ("display", tv.volume, 1.0)

-- The jack: muted before the change, the new output's own volume and mute after it.
local card = Device ({ ["device.name"] = "alsa_card.codec", ["device.api"] = "alsa", ["device.form-factor"] = "internal" },
  { { name = "analog-output-speaker", volume = 0.001, mute = true }, { name = "analog-output-headphones", volume = 0.5, mute = false } })
card:select (2); pass (3000); check ("headphones", card.volume, 0.5)
card.log = {}; local start = now; card:select (1); pass (3000)
check ("the first thing is a mute", card.log [1].mute, true)
check ("while still on the headphones", card.log [1].route, "analog-output-headphones")
for i = 1, #card.log - 1 do check ("muted all the way, step " .. i, card.log [i].mute, true) end
check ("the speaker's own mute", card.mute, true); check ("the speaker's own volume", card.volume, 0.001)
card.log = {}; start = now; card:select (2); pass (3000)
check ("headphones again", card.mute, false); check ("at their volume", card.volume, 0.5)
for i, l in ipairs (card.log) do if not l.mute then check ("open only after the old sound ran out", l.at - start >= 150, true) end end
-- The last edit can be the only Route notification before a profile change or a restart.
local function loud ()
  return Device ({ ["device.name"] = "bluez_card.C", ["device.api"] = "bluez5" },
    { { name = "music", volume = 1 }, { name = "call", volume = 1 } })
end
local bt = loud ()
bt:select (1); pass (120); bt:user (0.001, true); bt:select (2)
check ("quiet in the first second", bt.volume, 0.001)
check ("muted in the first second", bt.mute, true)
pass (1600); bt:user (0.008, true); bt:remove ()
bt = loud (); bt:select (2)
check ("same profile reconnect", bt.volume, 0.008)
check ("muted on reconnect", bt.mute, true)
pass (1600); bt:user (0.027, true)
dofile (script)
bt = loud (); bt:select (1)
check ("music after a restart in a call", bt.volume, 0.027)
check ("mute after a restart in a call", bt.mute, true)
-- The device can settle at a different gain without a further change notification.
bt.volumes, bt.mute = { 0.01 }, false
pass (1600); bt:select (2)
check ("settled volume", bt.volume, 0.01)
check ("settled mute", bt.mute, false)

local stereo = Device ({ ["device.name"] = "bluez_card.D", ["device.api"] = "bluez5" },
  { { name = "headset-output", volumes = { 0, 1 }, map = { "FL", "FR" } },
    { name = "headset-hf-output", volume = 1 } })
stereo:select (1)
check ("silent left on repeat", stereo.volume, 0)
check ("right on repeat", stereo.volumes [2], 1)
check ("map on repeat", (stereo.map or {}) [2], "FR")
stereo:select (2); check ("one call channel", #stereo.volumes, 1)
stereo:user (0.125, true); stereo:select (1)
check ("left after call", stereo.volume, 0)
check ("right after quieter call", stereo.volumes [2], 0.25)
check ("map after call", (stereo.map or {}) [1], "FL")
check ("mute after call", stereo.mute, true)
stereo:select (2); pass (1600); stereo:user (0.01, true)
dofile (script)
stereo = Device ({ ["device.name"] = "bluez_card.D", ["device.api"] = "bluez5" },
  { { name = "headset-output", volumes = { 1, 1 }, map = { "FR", "FL" } } })
stereo:select (1); pass (1600)
check ("silent left after restarting in a call", stereo.volume, 0)
check ("stereo gain after restart", stereo.volumes [2], 0.02)
check ("channel order after restart", (stereo.map or {}) [1], "FL")

local function jack ()
  local d = Device ({ ["device.name"] = "alsa_card.codec", ["device.api"] = "alsa",
    ["device.form-factor"] = "internal" }, { { name = "speaker", volume = 0.2 },
      { name = "headphones", volume = 0.5 } })
  d:select (1); d:select (2)
  return d
end
local d = jack ()
pass (90); d:user (0.01, true); pass (300)
check ("mute during switch", d.mute, true)
check ("volume during switch", d.volume, 0.01)
d = jack (); pass (150); d:select (1); pass (30)
check ("reversed switch still draining", d.mute, true)
pass (150); check ("reversed switch finished", d.mute, false)
d = jack (); pass (90); d.absent = true; pass (60); d.absent = false; pass (60)
check ("confirmation interrupted", d.mute, true)
pass (150); check ("confirmation recovered", d.mute, false)
d = jack (); d.absent = true; pass (3100)
check ("never confirmed", d.mute, true)
check ("no endless wait", #timers, 0)
d = jack (); d.mute = false; pass (3100)
check ("missing mute confirmation", d.mute, true)
d = jack (); pass (60); d:remove (); pass (300)
check ("no stale timer after removal", d.mute, true)
d = jack (); pass (90); d:user (0.02, false); pass (100)
check ("unmute waits for the drain", d.mute, true)
pass (150); check ("unmute after the drain", d.mute, false)
check ("volume with unmute", d.volume, 0.02)
-- An invalid state entry must not disable the other rules.
local store = saved ["handtop-headsets"]
if store then store ["bluez_card.B"] = { volumes = { "bad" }, level = 1, mute = false } end
dofile (script)
new:select (1); pass (1600); check ("invalid state, new headset", new.volume, 0.064)

if not failed then print ("ok") end
os.exit (not failed)
