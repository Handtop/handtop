-- WirePlumber's device, node and default selection events. A profile replaces only the node.
local hooks, timers, saved, devices, nodes, notices = {}, {}, {}, {}, {}, {}
local now, failed = 0, false
local configured, default = "default.configured.audio.sink", "default.audio.sink"
local function plain (v) return v end
Log = { open_topic = function () return { notice = function (_, msg) table.insert (notices, msg) end } end }
Json = { Raw = function (v) return { parse = function () return v end } end,
         Object = function (v) return { to_string = function () return v end } end }
Constraint, EventInterest = plain, plain
SimpleEventHook = function (h) return { register = function () hooks [h.name] = h end } end
package.loaded ["common-utils"] = { parseParam = plain }
function State (name)
  local function copy (data)
    local result = {}
    for k, v in pairs (data or {}) do result [k] = v end
    return result
  end
  return { load = function () return copy (saved [name]) end,
           save = function (_, data) saved [name] = copy (data); return true end }
end
Core = { get_info = function () return { cookie = 123 } end,
         timeout_add = function (ms, f) table.insert (timers, { at = now + ms, f = f }) end }
GLib = { get_monotonic_time = function () return now * 1000 end }
local function pass (ms)
  now = now + ms
  for i = #timers, 1, -1 do if timers [i].at <= now then table.remove (timers, i).f () end end
end

local metadata = { find = function (self, _, key) return self [key] end }
local source = { call = function (_, _, kind)
  return {
    lookup = function (_, constraints)
      if kind == "metadata" then return metadata end
      return devices [tonumber (constraints [1][3])]
    end,
    iterate = function ()
      local list = {}
      for _, node in pairs (nodes) do table.insert (list, node) end
      local i = 0
      return function () i = i + 1; return list [i] end
    end,
  }
end }
local function emit (kind, object, props, data)
  props = props or object.properties
  props ["event.type"] = kind
  for _, h in pairs (hooks) do
    for _, interest in ipairs (h.interests) do
      local match = true
      for _, c in ipairs (interest) do if props [c [1]] ~= c [3] then match = false end end
      if match then
        h.execute ({ get_subject = function () return object end, get_source = function () return source end,
          get_properties = function () return props end, get_data = function (_, k) return data [k] end,
          set_data = function (_, k, v) data [k] = v end })
        break
      end
    end
  end
end
function metadata:set (_, key, _, value)
  self [key] = value
  emit ("metadata-changed", self, { ["metadata.name"] = "default", ["event.subject.key"] = key,
                                    ["event.subject.value"] = value })
end
local function choose (name) metadata:set (0, configured, "Spa:String:JSON", { name = name }) end
local function rescan (fallback)
  local list = {}
  for _, node in pairs (nodes) do table.insert (list, node.properties) end
  local wanted = metadata [configured] and metadata [configured].name
  local data = { ["available-nodes"] = Json.Raw (list),
                 ["selected-node"] = nodes [wanted] and wanted or fallback }
  emit ("select-default-node", nil, { ["default-node.type"] = "audio.sink" }, data)
  metadata [default] = { name = data ["selected-node"] }
  return metadata [default].name
end
local function check (what, got, expected)
  if got ~= expected then failed = true; print (what, got, "expected", expected) end
end

local codec, bt, usb, hdmi = "speaker", "bluez_output.AA_BB.1", "alsa_output.usb-PrivateSerial", "display"
local function device (id, serial, name, plugged, delay)
  local d = { ["bound-id"] = id, properties = { ["object.serial"] = tostring (serial),
    ["device.name"] = "card." .. name, ["device.api"] = name == bt and "bluez5" or "alsa",
    ["device.bus"] = name == usb and "usb", ["device.form-factor"] = name == codec and "internal" } }
  function d:iterate_params ()
    local first = self.plugged ~= nil
    return function ()
      if first then
        first = false
        return { direction = "Output", name = "analog-output-headphones", available = self.plugged and "yes" or "no" }
      end
    end
  end
  d.plugged = plugged
  devices [id] = d
  emit ("device-added", d)
  if delay then pass (delay) end
  local node = { properties = { ["node.name"] = name, ["device.id"] = tostring (id),
    ["media.class"] = "Audio/Sink", ["device.api"] = d.properties ["device.api"] } }
  nodes [name] = node
  emit ("node-added", node)
  return d
end
local function remove (name, keep_device)
  local p = nodes [name].properties
  nodes [name] = nil
  emit ("node-removed", { properties = {} }, p)
  if not keep_device then
    local id = tonumber (p ["device.id"])
    local d = devices [id]
    devices [id] = nil
    emit ("device-removed", { properties = {} }, d.properties)
  end
end
local function plug (yes)
  devices [1].plugged = yes
  emit ("device-params-changed", devices [1], { ["event.subject.param-id"] = "EnumRoute" })
end
local function start (serial, plugged, delay_headset)
  hooks, timers, nodes, devices = {}, {}, {}, {}
  metadata [default] = nil
  dofile (arg [1])
  device (1, serial, codec, plugged)
  if not delay_headset then device (2, serial + 1, bt) end
  device (3, serial + 2, hdmi)
end

start (1, false)
check ("login doesn't choose a headset", metadata [configured], nil)
rescan (codec); choose (hdmi); rescan (); remove (hdmi)
check ("manual selection remembers the effective default", rescan (bt), codec)
device (3, 4, hdmi)
choose (bt); rescan (); pass (6000)
check ("initial choice", rescan (), bt)
plug (true); check ("jack takes over", rescan (), codec)
start (11, true); rescan (); plug (false)
check ("pull after restart", rescan (), bt)
choose (hdmi); rescan (); remove (hdmi)
check ("automatic jack isn't a new speaker choice", rescan (codec), bt)
device (3, 14, hdmi)
pass (6100); plug (true); choose (hdmi); rescan (); plug (false)
check ("manual choice wins", rescan (), hdmi)
choose (bt); rescan (); plug (true); rescan ()
device (4, 20, usb); check ("new connection wins", rescan (), usb)
remove (usb); check ("jack still in when USB leaves", rescan (bt), codec)
device (4, 21, usb); rescan ()
plug (false); check ("pull leaves USB alone", rescan (), usb)
remove (usb)
check ("return past unplugged jack", rescan (codec), bt)
choose (codec); rescan (); pass (3900); remove (bt, true); pass (1100)
device (2, 12, bt)
check ("same card, new profile", rescan (), codec)
choose (codec); rescan (); remove (bt); device (2, 30, bt)
check ("quick reconnect with reused id", rescan (), bt)
choose (codec); rescan (); start (40, false)
check ("existing headset on restart", rescan (), codec)
pass (4200); device (4, 44, usb)
check ("new USB after restart", rescan (), usb)
pass (2000); choose (bt); rescan (); choose (codec); rescan (); choose (hdmi); rescan ()
remove (hdmi)
check ("recent speaker before higher priority headset", rescan (bt), codec)
choose (bt); rescan (); plug (true); rescan ()
-- WirePlumber was down for the pull. The codec's node comes back first.
start (50, false, true); rescan (codec)
device (2, 51, bt)
check ("return when the headset reappears", rescan (codec), bt)
choose (codec); rescan (); plug (true); rescan (); plug (false)
check ("speaker chosen before insertion", rescan (bt), codec)
start (60, false, true)
device (2, 61, bt, nil, 7000)
check ("device present on restart, late sink", rescan (bt), codec)
for _, line in ipairs (notices) do check ("no USB serial", line:find ("PrivateSerial"), nil) end
if not failed then print ("ok") end
os.exit (not failed)
