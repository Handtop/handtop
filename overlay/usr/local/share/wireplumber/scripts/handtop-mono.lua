-- Handtop: mono sound. With the setting handtop.mono on, every output plays left and right mixed
-- on both sides. With handtop.one-speaker on (a handheld with one speaker, set at log-in by
-- handtop-sound-status from the profile), the handheld's speaker does too, and only that. PipeWire does the mixing inside the output, so nothing stops or reconnects when it
-- changes, and volume and mute work as before. WirePlumber 0.5.12 has a setting of its own for this
-- (node.features.audio.mono); Debian 13 has 0.5.8. See docs/apps/sound.md.

log = Log.open_topic ("s-handtop")

local MONO = [[{
  nodes = [
    { type = builtin name = handtop_mono label = mixer control = { "Gain 1" = 0.5 "Gain 2" = 0.5 } }
    { type = builtin name = left label = copy }
    { type = builtin name = right label = copy }
  ]
  links = [ { output = "handtop_mono:Out" input = "left:In" } { output = "handtop_mono:Out" input = "right:In" } ]
  inputs = [ "handtop_mono:In 1" "handtop_mono:In 2" ]
  outputs = [ "left:Out" "right:Out" ]
}]]

local HDMI = "alsa_card.platform-soc_ahub1_mach_hdmi"

cutils = require ("common-utils")

-- Older configuration has no readback setting. Its user Mono switch still works.
local args = ...
local confirmation = args and args:parse (1)["confirmation-setting"]
local mixed = {}         -- latest request by node id
local speaker_id = nil
local reported = nil
-- A WirePlumber-only restart keeps the runtime directory, even with an older desktop autostart.
local runtime = os.getenv ("XDG_RUNTIME_DIR")
if confirmation and runtime and GLib.access (runtime .. "/handtop-one-speaker", "f") then
  Settings.set ("handtop.one-speaker", Json.Boolean (true))
end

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

local function set_confirmed (value)
  if confirmation and (reported ~= value or Settings.get_boolean (confirmation) ~= value) then
    reported = value
    Settings.set (confirmation, Json.Boolean (value))
  end
end

local function graph_active (node)
  -- PipeWire 1.4.2 returns an empty graph descriptor, but reports the loaded mixer's controls.
  for pod in node:iterate_params ("Props") do
    local props = cutils.parseParam (pod, "Props")
    local params = props and props.params or {}
    local left, right = false, false
    for i = 1, #params, 2 do
      if params[i] == "handtop_mono:Gain 1" then left = params[i+1] == 0.5 end
      if params[i] == "handtop_mono:Gain 2" then right = params[i+1] == 0.5 end
    end
    if left and right then return true end
  end
  return false
end

local function write_graph (node, wanted)
  node:set_param ("Props", Pod.Object {
    "Spa:Pod:Object:Param:Props", "Props",
    params = Pod.Struct { "audioconvert.filter-graph.0", wanted and MONO or "" }
  })
end

local function verify (id, request, remaining)
  Core.timeout_add (250, function ()
    if mixed[id] ~= request then return false end
    local node = outputs:lookup { Constraint { "bound-id", "=", id, type = "gobject" } }
    if not node then return false end
    local active = graph_active (node)
    if speaker_id == id then set_confirmed (active and request.wanted) end
    if active ~= request.wanted then
      if remaining > 0 then
        write_graph (node, request.wanted)
        verify (id, request, remaining - 1)
      else
        request.failed = true  -- a later route/setting event can try again
      end
    end
    return false
  end)
end

local function apply (node)
  local id = node ["bound-id"]
  local speaker = Settings.get_boolean ("handtop.one-speaker") and on_speaker (node)
  local wanted = Settings.get_boolean ("handtop.mono") or speaker
  if speaker and speaker_id ~= id then
    speaker_id = id
    set_confirmed (false)
    if confirmation then mixed[id] = nil end
  elseif not speaker and speaker_id == id then
    speaker_id = nil
    set_confirmed (false)
  end
  local previous = mixed[id]
  if previous and previous.wanted == wanted and not previous.failed then return end
  if not previous and not wanted and (not confirmation or not graph_active (node)) then
    mixed[id] = { wanted = false }
    return
  end
  -- A Bluetooth headset in call mode has one channel already.
  if wanted and node.properties ["api.bluez5.profile"] == "headset-head-unit" then
    return
  end
  local request = { wanted = wanted }
  mixed[id] = request
  write_graph (node, wanted)
  if confirmation then verify (id, request, 2) end
end

outputs:connect ("object-added", function (_, node) apply (node) end)
outputs:connect ("object-removed", function (_, node)
  local id = node["bound-id"]
  mixed[id] = nil
  if speaker_id == id then
    speaker_id = nil
    set_confirmed (false)
  end
end)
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
