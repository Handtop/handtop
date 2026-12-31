-- Handtop: mono sound. With the setting handtop.mono on, every output plays left and right mixed
-- on both sides. PipeWire does the mixing inside the output, so nothing stops or reconnects when it
-- changes, and volume and mute work as before. WirePlumber 0.5.12 has a setting of its own for this
-- (node.features.audio.mono); Debian 13 has 0.5.8. See docs/apps/sound.md.

log = Log.open_topic ("s-handtop")

local MONO = [[{
  nodes = [
    { type = builtin name = mix label = mixer control = { "Gain 1" = 0.5 "Gain 2" = 0.5 } }
    { type = builtin name = left label = copy }
    { type = builtin name = right label = copy }
  ]
  links = [ { output = "mix:Out" input = "left:In" } { output = "mix:Out" input = "right:In" } ]
  inputs = [ "mix:In 1" "mix:In 2" ]
  outputs = [ "left:Out" "right:Out" ]
}]]

local mixed = {}         -- outputs that are mixed now, by id

local outputs = ObjectManager {
  Interest {
    type = "node",
    Constraint { "media.class", "=", "Audio/Sink", type = "pw-global" },
    Constraint { "device.id", "is-present" },
  }
}

local function apply (node)
  local id = node ["bound-id"]
  local wanted = Settings.get_boolean ("handtop.mono")
  if wanted == (mixed [id] or false) then
    return
  end
  -- A Bluetooth headset in call mode has one channel already.
  if wanted and node.properties ["api.bluez5.profile"] == "headset-head-unit" then
    return
  end
  log:notice (node, (node.properties ["node.name"] or "?") .. ": mono " .. (wanted and "on" or "off"))
  mixed [id] = wanted or nil
  node:set_param ("Props", Pod.Object {
    "Spa:Pod:Object:Param:Props", "Props",
    params = Pod.Struct { "audioconvert.filter-graph", wanted and MONO or "" }
  })
end

outputs:connect ("object-added", function (_, node) apply (node) end)
outputs:connect ("object-removed", function (_, node) mixed [node ["bound-id"]] = nil end)
Settings.subscribe ("handtop.mono", function ()
  for node in outputs:iterate () do
    apply (node)
  end
end)
outputs:activate ()
