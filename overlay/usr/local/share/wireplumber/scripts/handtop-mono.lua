-- Handtop: mono sound. With the setting handtop.mono on, every output plays left and right mixed
-- on both sides. With handtop.one-speaker on (a handheld with one speaker, set at log-in by
-- handtop-sound-status from the profile), the handheld's speaker does too, and only that. PipeWire does the mixing inside the output, so nothing stops or reconnects when it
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

local HDMI = "alsa_card.platform-soc_ahub1_mach_hdmi"

cutils = require ("common-utils")

local mixed = {}         -- outputs that are mixed now, by id

local outputs = ObjectManager {
  Interest {
    type = "node",
    Constraint { "media.class", "=", "Audio/Sink", type = "pw-global" },
    Constraint { "device.id", "is-present" },
  }
}

local devices = ObjectManager {
  Interest {
    type = "device",
    Constraint { "media.class", "=", "Audio/Device", type = "pw-global" },
  }
}

-- Does the handheld's speaker play this output? The headphones are another route of the same output.
local function on_speaker (node)
  local device = devices:lookup { Constraint { "bound-id", "=", node.properties ["device.id"], type = "gobject" } }
  local props = device and device.properties or {}
  if props ["device.form-factor"] ~= "internal" or props ["device.name"] == HDMI then
    return false
  end
  for p in device:iterate_params ("Route") do
    local route = cutils.parseParam (p, "Route")
    if route and route.direction == "Output" and route.name then
      return not route.name:find ("headphones")
    end
  end
  return false
end

local function apply (node)
  local id = node ["bound-id"]
  local wanted = Settings.get_boolean ("handtop.mono")
      or (Settings.get_boolean ("handtop.one-speaker") and on_speaker (node))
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
local function apply_all ()
  for node in outputs:iterate () do
    apply (node)
  end
end
Settings.subscribe ("handtop.mono", apply_all)
Settings.subscribe ("handtop.one-speaker", apply_all)
devices:connect ("object-added", function (_, device)
  device:connect ("params-changed", function (_, param)
    if param == "Route" then                     -- headphones in or out
      apply_all ()
    end
  end)
  apply_all ()
end)
devices:activate ()
outputs:activate ()
