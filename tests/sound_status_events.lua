-- Feed the real status policy graph changes while notification delivery is busy.
local managers, timers, messages, payloads = {}, {}, {}, {}
local names = {}
Constraint, Interest = function (v) return v end, function (v) return v end
Log = { open_topic = function () return {} end }
Features = { ALL = 1 }
Core = { timeout_add = function (ms, run)
  local timer = { ms = ms, run = run, destroy = function (self) self.cancelled = true end }
  table.insert (timers, timer)
  return timer
end }
Json = {
  Raw = function (v) return { parse = function () return {name = v} end } end,
  Array = function (v) return v end,
  Object = function (v) return { to_string = function ()
    table.insert (payloads, v)
    return tostring (#payloads)
  end } end,
}
package.loaded["common-utils"] = {
  parseParam = function (v) return v end,
  parseBool = function (v) return v == "true" or v == "1" end,
}
ImplMetadata = function ()
  return {
    activate = function (self, _, cb) cb (self) end,
    set = function (_, _, key, _, value)
      messages[key] = messages[key] or {}
      table.insert (messages[key], value)
    end,
  }
end
local function connect (self, signal, cb) self.on[signal] = cb end
ObjectManager = function (spec)
  local interest = spec[1]
  local m = { objects = {}, on = {}, connect = connect, activate = function () end }
  managers[interest[1] and interest[1][3] or interest.type] = m
  function m:iterate ()
    local i = 0
    return function () i = i + 1; return self.objects[i] end
  end
  function m:lookup (constraint)
    for o in self:iterate () do
      if not constraint then return o end
      local key, wanted = constraint[1][1], constraint[1][3]
      local v = o.properties[key] or o[key]
      if tostring (v) == tostring (wanted) then return o end
    end
  end
  return m
end
assert (loadfile (arg[1])) ()
local function add (class, id, props, state)
  local m = assert (managers[class], class)
  local obj = { ["bound-id"] = id, properties = props, state = state, on = {}, connect = connect,
                iterate_params = function () return function () end end }
  table.insert (m.objects, obj)
  m.on["object-added"] (m, obj)
  return obj
end
local function settle (ms)
  for i = #timers, 1, -1 do
    local timer = timers[i]
    if timer.ms == ms then
      table.remove (timers, i)
      if not timer.cancelled then timer.run () end
    end
  end
end
local function latest (key)
  local values = messages[key]
  return payloads[tonumber (values[#values]:match ("%d+$"))]
end
local meta = add ("default", 1, {})
function meta:find (_, key) return names[key] end
local function select_sink (name)
  names["default.audio.sink"] = name
  meta.on.changed (meta, 0, "default.audio.sink")
end
local headset = "bluez_output.headset.1"
add ("Audio/Device", 2, {["device.name"]="bluez_card.headset", ["device.description"]="Headset"})
add ("Audio/Device", 3, {["device.name"]="codec", ["device.form-factor"]="internal"})
add ("Audio/Sink", 4, {["node.name"]=headset, ["device.api"]="bluez5", ["device.id"]="2",
                      ["api.bluez5.profile"]="headset-head-unit"})
add ("Audio/Sink", 5, {["node.name"]="speaker", ["device.id"]="3"})
add ("Audio/Source", 6, {["bluez5.loopback"]="true", ["device.id"]="2"})
add ("Audio/Source", 7, {["device.id"]="3"})
add ("Audio/Source", 8, {["node.link-group"]="filter"})
local function stream (id, app, extra, state)
  local props = extra or {}
  props["application.name"] = app
  props["object.serial"] = tostring (id + 100)
  return add ("Stream/Input/Audio", id, props, state or "running")
end
local function link (src, dst, state)
  return add ("link", src * 100 + dst, {["link.output.node"]=tostring (src), ["link.input.node"]=tostring (dst)},
              state or "active")
end
stream (15, "Filter", {["node.link-group"]="filter"})
link (6, 15)
stream (10, "Browser")
local browser = link (8, 10) -- a filter between the active headset and the real app
stream (11, "USB recorder")
link (7, 11)
stream (12, "Monitor", {["stream.monitor"]="true"})
link (6, 12)
stream (13, "Test", {["node.name"]="handtop-sound-test"})
link (6, 13)
stream (14, "Corked", {}, "idle")
link (6, 14)
select_sink (headset)
settle (150)
assert (latest ("output").name == "Headset")
local rec = latest ("recording")
assert (#rec.recorders == 1 and rec.recorders[1] == "Browser" and rec.streams[1] == "110")
browser.state = "paused"
browser.on["state-changed"] ()
assert (#latest ("recording").recorders == 0)
browser.state = "active"
browser.on["state-changed"] ()
assert (#latest ("recording").recorders == 1)
local before = #messages.output
select_sink ("speaker")
select_sink (headset)
assert (#messages.output == before + 2, "retain both rapid output changes")
names["default.configured.audio.sink"] = headset
select_sink ("speaker")
assert (#messages.output == before + 2, "hold during Bluetooth profile negotiation")
settle (5000)
assert (latest ("output").kind == "speaker")
select_sink (nil)
settle (150)
assert (latest ("output").kind == "none" and messages.level[#messages.level] == "0")
