-- Handtop: says where sound plays now, for the taskbar button and the notifications.
--
-- Writes the metadata "handtop-sound" whenever something changed:
--   output     kind (speaker, headphones, display, bluetooth, usb, other) and node name
--   muted      1 or 0
--   level      the volume: 0 (0 %), 1 (up to 30 %), 2 (up to 70 %) or 3
--   recording  the apps' streams while they hold a Bluetooth headset in call mode, or nothing
-- handtop-sound-status follows it with one small pw-metadata, so nothing has to keep reading all of
-- PipeWire's state. See docs/apps/sound.md.

cutils = require ("common-utils")
log = Log.open_topic ("s-handtop")

local HDMI = "alsa_card.platform-soc_ahub1_mach_hdmi"
local OURS = "handtop-sound-test"
local HOLD = 5000        -- ms a headset may take to change between music and call mode

local published = {}
local last = nil         -- the output last published: { name, device, bluetooth }
local held = nil         -- timer while a headset is changing its mode
local pending = nil
local status = ImplMetadata ("handtop-sound")

local sinks = ObjectManager { Interest { type = "node",
    Constraint { "media.class", "=", "Audio/Sink", type = "pw-global" } } }
local streams = ObjectManager { Interest { type = "node",
    Constraint { "media.class", "=", "Stream/Input/Audio", type = "pw-global" } } }
local devices = ObjectManager { Interest { type = "device",
    Constraint { "media.class", "=", "Audio/Device", type = "pw-global" } } }
local defaults = ObjectManager { Interest { type = "metadata",
    Constraint { "metadata.name", "=", "default" } } }

local function publish (key, value)
  if published [key] ~= value then
    published [key] = value
    status:set (0, key, "Spa:String", value)
  end
end

local function default_name (key)
  local metadata = defaults:lookup ()
  local value = metadata and metadata:find (0, key)
  local parsed = value and Json.Raw (value):parse ()
  return parsed and parsed.name
end

local function device_of (node)
  local id = node.properties ["device.id"]
  return id and devices:lookup { Constraint { "bound-id", "=", id, type = "gobject" } }
end

local function kind_of (node, device)
  local props = device and device.properties or {}
  if node.properties ["device.api"] == "bluez5" then
    return "bluetooth"
  elseif props ["device.name"] == HDMI then
    return "display"
  elseif props ["device.form-factor"] == "internal" then
    for p in device:iterate_params ("Route") do
      local route = cutils.parseParam (p, "Route")
      if route and route.name and route.name:find ("headphones") then
        return "headphones"
      end
    end
    return "speaker"
  end
  return props ["device.bus"] == "usb" and "usb" or "other"
end

-- Muted, and the volume as a step: 0 (0 %), 1 (up to 30 %), 2 (up to 70 %) or 3. The icon needs no more.
local function level_of (node, device)
  local found = {}
  -- A card keeps both with its route; the output itself only follows while it plays.
  if device then
    for p in device:iterate_params ("Route") do
      local route = cutils.parseParam (p, "Route")
      if route and route.direction == "Output" and route.props
          and tostring (route.device) == node.properties ["card.profile.device"] then
        table.insert (found, route.props.properties or route.props)
      end
    end
  end
  for p in node:iterate_params ("Props") do
    table.insert (found, cutils.parseParam (p, "Props"))
  end
  for _, props in ipairs (found) do
    if props.channelVolumes then
      local sum, count = 0, 0
      for _, volume in ipairs (props.channelVolumes) do
        sum, count = sum + volume, count + 1
      end
      -- wpctl and the volume keys count on a cubic scale.
      local percent = count > 0 and math.floor ((sum / count) ^ (1 / 3) * 100 + 0.5) or 100
      return props.mute, percent == 0 and 0 or percent <= 30 and 1 or percent <= 70 and 2 or 3
    end
  end
  return false, 3
end

local function update ()
  local name = default_name ("default.audio.sink")
  local node = name and sinks:lookup { Constraint { "node.name", "=", name } }
  if node and last and last.bluetooth and last.name ~= name and held ~= "over" then
    -- A headset changing its mode takes its output away for a moment. Sound didn't move then: the
    -- headset is still there and still the one that was chosen.
    local there = devices:lookup { Constraint { "device.name", "=", last.device } }
    local chosen = default_name ("default.configured.audio.sink")
    if there and chosen and chosen:find ("bluez_output", 1, true) and node.properties ["device.api"] ~= "bluez5" then
      held = held or Core.timeout_add (HOLD, function () held = "over"; update (); return false end)
      return
    end
  end
  if held and held ~= "over" then
    held:destroy ()
  end
  held = nil
  if node then
    local device = device_of (node)
    local kind = kind_of (node, device)
    last = { name = name, bluetooth = kind == "bluetooth",
             device = device and device.properties ["device.name"] or "" }
    publish ("output", kind .. " " .. name)
    local muted, level = level_of (node, device)
    publish ("muted", muted and "1" or "0")
    publish ("level", tostring (level))
  end

  local call, recording = false, {}
  for sink in sinks:iterate () do
    call = call or sink.properties ["api.bluez5.profile"] == "headset-head-unit"
  end
  for stream in streams:iterate () do
    if call and stream.properties ["node.name"] ~= OURS and not stream.properties ["node.link-group"] then
      table.insert (recording, tostring (stream ["bound-id"]))
    end
  end
  table.sort (recording)
  publish ("recording", #recording > 0 and table.concat (recording, " ") or nil)
end

-- Several changes come together; look once they have.
local function changed ()
  pending = pending or Core.timeout_add (150, function () pending = nil; update (); return false end)
end

status:activate (Features.ALL, function (_, e)
  if e then
    log:warning ("handtop-sound: " .. tostring (e))
    return
  end
  for _, om in ipairs { sinks, streams, devices } do
    om:connect ("object-added", function (_, object)
      if om ~= streams then
        object:connect ("params-changed", changed)
      end
      changed ()
    end)
    om:connect ("object-removed", changed)
  end
  defaults:connect ("object-added", function (_, metadata)
    metadata:connect ("changed", changed)
    changed ()
  end)
  for _, om in ipairs { defaults, devices, sinks, streams } do
    om:activate ()
  end
end)
