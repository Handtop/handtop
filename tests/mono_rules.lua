-- Plays WirePlumber for handtop-mono.lua: outputs, the cards they belong to with their routes, and the
-- two settings. Run by tests/test_sound_volume.py: lua FILE SCRIPT
local settings, watchers, managers = {}, {}, {}
Log = { open_topic = function () return { notice = function () end } end }
Settings = { get_boolean = function (k) return settings [k] or false end,
             subscribe = function (k, f) watchers [k] = f end }
Pod = { Object = function (t) return t end, Struct = function (t) return t end }
Constraint, Interest = function (t) return t end, function (t) return t end
package.loaded ["common-utils"] = { parseParam = function (p) return p end }

local function Manager (kind)
  local m = { objects = {}, on = {} }
  function m:connect (what, f) self.on [what] = f end
  function m:activate () end
  function m:iterate ()
    local i = 0
    return function () i = i + 1; return self.objects [i] end
  end
  function m:lookup (c)
    for _, o in ipairs (self.objects) do
      if tostring (o ["bound-id"]) == c [1] [3] then return o end
    end
  end
  function m:add (o) table.insert (self.objects, o); self.on ["object-added"] (self, o) end
  managers [kind] = m
  return m
end
ObjectManager = function (t) return Manager (t [1].type) end
dofile (arg [1])

local function set (key, value) settings [key] = value; watchers [key] () end
local function Device (id, props, route)
  local d = { ["bound-id"] = id, properties = props, route = route }
  function d:connect (_, f) self.changed = f end
  function d:iterate_params ()
    local list, i = self.route and { { direction = "Input", name = "mic" }, { direction = "Output", name = self.route } } or {}, 0
    return function () i = i + 1; return list [i] end
  end
  function d:use (r) self.route = r; self:changed ("Route") end
  managers.device:add (d)
  return d
end
local function Node (id, props)
  local n = { ["bound-id"] = id, properties = props, mixed = false, calls = 0 }
  function n:set_param (_, p) self.mixed = p.params [2] ~= ""; self.calls = self.calls + 1 end
  managers.node:add (n)
  return n
end
local function check (what, n, want)
  if n.mixed ~= want then error (what .. ": " .. tostring (n.mixed), 2) end
end

local own = Device (49, { ["device.name"] = "codec", ["device.form-factor"] = "internal" }, "analog-output-speaker")
Device (50, { ["device.name"] = "alsa_card.platform-soc_ahub1_mach_hdmi", ["device.form-factor"] = "internal" }, "hdmi")
Device (51, { ["device.name"] = "buds" }, "headset")
local speaker = Node (57, { ["node.name"] = "codec", ["device.id"] = "49" })
local hdmi = Node (58, { ["node.name"] = "hdmi", ["device.id"] = "50" })
local buds = Node (59, { ["node.name"] = "buds", ["device.id"] = "51" })
check ("two speakers", speaker, false)

set ("handtop.one-speaker", true)
check ("the only speaker", speaker, true); check ("a display", hdmi, false); check ("buds", buds, false)
own:use ("analog-output-headphones"); check ("headphones in", speaker, false)
own:use ("analog-output-speaker"); check ("headphones out", speaker, true)
local before = speaker.calls
own:changed ("Props"); own:changed ("Route"); assert (speaker.calls == before, "told again for nothing")

set ("handtop.mono", true)
check ("mono: speaker", speaker, true); check ("mono: display", hdmi, true); check ("mono: buds", buds, true)
own:use ("analog-output-headphones"); check ("mono: headphones", speaker, true)
set ("handtop.mono", false)
check ("your own setting off", speaker, false); check ("display again", hdmi, false)
own:use ("analog-output-speaker"); check ("speaker again", speaker, true)

-- The output is there before its card, as after a restart of WirePlumber.
local late = Node (70, { ["node.name"] = "late", ["device.id"] = "69" })
check ("no card yet", late, false)
Device (69, { ["device.name"] = "codec2", ["device.form-factor"] = "internal" }, "analog-output-speaker")
check ("its card came", late, true)
print ("ok")
