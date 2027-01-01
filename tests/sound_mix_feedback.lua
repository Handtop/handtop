-- Simulate a node whose first write is ignored and whose second write becomes visible in Props.
local callbacks, timers, settings, managers = {}, {}, {}, {}
os.getenv = function (key) if key == "XDG_RUNTIME_DIR" then return "/run/test" end end
GLib = { access = function (path, mode)
  assert (path == "/run/test/handtop-one-speaker" and mode == "f")
  return true
end }
Log = { open_topic = function () return { notice = function () end } end }
Settings = {
  get_boolean = function (k) return settings[k] or false end,
  subscribe = function (k, fn) callbacks[k] = fn end,
  set = function (k, v) settings[k] = v end,
}
Pod = { Object = function (v) return v end, Struct = function (v) return v end }
Json = { Boolean = function (v) return v end }
Core = { timeout_add = function (_, fn) table.insert (timers, fn) end }
Constraint, Interest = function (v) return v end, function (v) return v end
package.loaded["common-utils"] = { parseParam = function (v) return v end }
ObjectManager = function (spec)
  local m = { on = {}, objects = {} }
  managers[spec[1].type] = m
  function m:connect (event, fn) self.on[event] = fn end
  function m:activate () end
  function m:iterate ()
    local i = 0
    return function () i = i + 1; return self.objects[i] end
  end
  function m:lookup () return self.objects[1] end
  return m
end
assert (loadfile (arg[1])) ({parse = function () return { ["confirmation-setting"] = "handtop.speaker-mixed" } end})
assert (settings["handtop.one-speaker"], "restore the volatile flag when only WirePlumber restarted")
local route = "analog-output-speaker"
local device = { properties = { ["device.form-factor"] = "internal" }, connect = function () end }
function device:iterate_params () return coroutine.wrap (function () coroutine.yield ({direction="Output",name=route}) end) end
managers.device.objects = {device}
local writes, loaded = 0, false
local node = { ["bound-id"] = 8, properties = { ["device.id"] = "4" } }
function node:set_param (_, value)
  assert (value.params[1] == "audioconvert.filter-graph.0")
  writes = writes + 1
  loaded = writes > 1 and value.params[2] ~= ""
end
function node:iterate_params ()
  return coroutine.wrap (function ()
    if loaded then coroutine.yield ({params={"handtop_mono:Gain 1", 0.5, "handtop_mono:Gain 2", 0.5}}) end
  end)
end
managers.node.objects = {node}
managers.node.on["object-added"] (managers.node, node)
assert (not settings["handtop.speaker-mixed"])
for _ = 1, 10 do
  local fn = table.remove (timers, 1)
  if not fn then break end
  fn ()
end
assert (writes == 2 and settings["handtop.speaker-mixed"] and #timers == 0)
route = "analog-output-headphones"
callbacks["handtop.one-speaker"] ()
assert (not loaded and not settings["handtop.speaker-mixed"])
