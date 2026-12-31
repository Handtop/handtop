-- Plays WirePlumber for handtop-volume.lua: devices with routes, the "select-routes" event with its
-- second round, saved volumes, and a clock. Run by tests/test_sound_volume.py: lua FILE SCRIPT
local script = arg [1]
local hooks, timers, now = {}, {}, 0

local function plain (t) return t end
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
    info [i] = { index = i, name = r.name, direction = "Output", save = true }
  end
  infos [props ["device.name"]] = info
  function d.iterate_params ()
    local done = not d.active
    return function ()
      if done then return nil end
      done = true
      return { name = routes [d.active].name, direction = "Output", index = d.active, device = 1,
               props = { properties = { channelVolumes = { d.volume }, mute = d.mute } } }
    end
  end
  local function changed ()
    hooks ["handtop/headset-volume"].execute ({ get_subject = function () return d end })
  end
  function d.set_param (_, _, route)
    local new = d.active ~= route.index
    d.active = route.index
    local volumes = route.props.channelVolumes
    if volumes then d.volume = volumes [1] end
    d.mute = route.props.mute
    table.insert (d.log, { at = now, route = routes [d.active].name, volume = d.volume, mute = d.mute })
    changed ()
    if new then d:select (route.index) end                -- WirePlumber's second round
  end
  function d.select (_, index)
    local r = routes [index]
    local selected = { ["1"] = { index = index, props = r.volume and { channelVolumes = { r.volume }, mute = r.mute } or {} } }
    hooks ["handtop/route-volume"].execute ({ get_subject = function () return d end,
      get_data = function () return selected end, set_data = function (_, _, v) selected = v end })
    for _, s in pairs (selected) do d:set_param ("Route", { index = s.index, props = s.props }) end
  end
  function d.user (_, volume, mute) d.volume, d.mute = volume, mute; changed () end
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
if not failed then print ("ok") end
os.exit (not failed)
