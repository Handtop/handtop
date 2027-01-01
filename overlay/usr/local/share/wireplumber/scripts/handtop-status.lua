-- Handtop: says where sound plays now, for the taskbar button and the notifications.
--
-- Writes the metadata "handtop-sound" whenever something changed:
--   output     kind and the route notice captured at the change
--   muted      1 or 0
--   level      the volume: 0 (0 %), 1 (up to 30 %), 2 (up to 70 %) or 3
--   recording  the running apps linked to a headset microphone in call mode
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
local sources = ObjectManager { Interest { type = "node",
    Constraint { "media.class", "=", "Audio/Source", type = "pw-global" } } }
local links = ObjectManager { Interest { type = "link" } }
local last_recorders = nil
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

-- Walk active links back through any capture filters to a headset in call mode.
local function recording_apps ()
  local calls, microphones, peers, filters = {}, {}, {}, {}
  for sink in sinks:iterate () do
    local p = sink.properties
    if p["api.bluez5.profile"] == "headset-head-unit" and p["device.id"] then
      calls[p["device.id"]] = true
    end
  end
  local ids, names, seen = {}, {}, {}
  if not next (calls) then return ids, names end
  for source in sources:iterate () do
    microphones[source["bound-id"]] = source.properties
  end
  for link in links:iterate () do
    local p = link.properties
    local input, output = tonumber (p["link.input.node"]), tonumber (p["link.output.node"])
    if input and output and link.state == "active" then
      peers[input] = peers[input] or {}
      peers[input][output] = true
    end
  end
  for stream in streams:iterate () do
    local group = stream.properties["node.link-group"]
    if group and stream.state == "running" and not cutils.parseBool (stream.properties["stream.monitor"]) then
      filters[group] = filters[group] or {}
      table.insert (filters[group], stream["bound-id"])
    end
  end
  local function headset_peer (id, visited)
    if visited[id] then return false end
    visited[id] = true
    for peer in pairs (peers[id] or {}) do
      local p = microphones[peer]
      if p then
        if calls[p["device.id"]] and (p["device.api"] == "bluez5" or p["bluez5.loopback"] == "true") then
          return true
        end
        for _, input in ipairs (filters[p["node.link-group"]] or {}) do
          if headset_peer (input, visited) then return true end
        end
      end
    end
    return false
  end
  for stream in streams:iterate () do
    local p = stream.properties
    if stream.state == "running" and p["node.name"] ~= OURS and not p["node.link-group"]
        and not cutils.parseBool (p["stream.monitor"]) and not cutils.parseBool (p["stream.capture.sink"])
        and headset_peer (stream["bound-id"], {}) then
      local name = p["application.name"] or p["application.process.binary"] or "An app"
      table.insert (ids, tostring (p["object.serial"] or stream["bound-id"]))
      if not seen[name] then
        table.insert (names, name)
        seen[name] = true
      end
    end
  end
  table.sort (ids)
  table.sort (names)
  return ids, names
end

local function update_output ()
  local name = default_name ("default.audio.sink")
  local node = name and sinks:lookup { Constraint { "node.name", "=", name } }
  if last and last.bluetooth and (not node or last.name ~= name) and held ~= "over" then
    -- A headset changing its mode takes its output away for a moment. Sound didn't move then: the
    -- headset is still there and still the one that was chosen.
    local there = devices:lookup { Constraint { "device.name", "=", last.device } }
    local chosen = default_name ("default.configured.audio.sink")
    local function headset_name (s)
      return s and s:match ("^(bluez_output%..+)%.%d+$")
    end
    local family = headset_name (last.name)
    if there and (chosen == last.name or (family and headset_name (chosen) == family))
        and (not node or node.properties ["device.api"] ~= "bluez5") then
      held = held or Core.timeout_add (HOLD, function () held = "over"; update_output (); return false end)
    else
      if held then held:destroy () end
      held = nil
    end
  else
    if held and held ~= "over" then held:destroy () end
    held = nil
  end
  if node and not held then
    local device = device_of (node)
    if node.properties["device.id"] and not device then return end
    local kind = kind_of (node, device)
    local props = device and device.properties or {}
    local key = kind == "bluetooth" and props["device.name"] or name
    local muted, level = level_of (node, device)
    if not last or last.key ~= key or last.kind ~= kind then
      local label = props["device.description"] or node.properties["node.description"] or kind
      local event = Json.Object { kind = kind, key = key, name = label, muted = muted, time = os.time () }
      publish ("output", kind .. " " .. event:to_string ())
    end
    last = { name = name, key = key, kind = kind, bluetooth = kind == "bluetooth",
             device = props["device.name"] or "" }
    publish ("muted", muted and "1" or "0")
    publish ("level", tostring (level))
  elseif not node and not held and last then
    last = nil
    publish ("output", "none " .. Json.Object { kind = "none", time = os.time () }:to_string ())
    publish ("muted", "1")
    publish ("level", "0")
  end
end

local function update_recording ()
  local ids, names = recording_apps ()
  local identity = table.concat (ids, " ")
  if identity ~= last_recorders then
    last_recorders = identity
    publish ("recording", Json.Object { streams = Json.Array (ids), recorders = Json.Array (names),
                                       time = os.time () }:to_string ())
  end
end

-- Several changes come together; look once they have.
local function changed ()
  pending = pending or Core.timeout_add (150, function ()
    pending = nil
    update_output ()
    update_recording ()
    return false
  end)
end

status:activate (Features.ALL, function (_, e)
  if e then
    log:warning ("Could not publish sound status")
    return
  end
  for _, om in ipairs { sinks, streams, devices, sources, links } do
    om:connect ("object-added", function (_, object)
      if om == streams or om == links then
        object:connect ("state-changed", update_recording)
      elseif om ~= sources then
        object:connect ("params-changed", changed)
      end
      changed ()
    end)
    om:connect ("object-removed", changed)
  end
  defaults:connect ("object-added", function (_, metadata)
    metadata:connect ("changed", function (_, _, key)
      if key == "default.audio.sink" then
        local name = default_name (key)
        if name and sinks:lookup { Constraint { "node.name", "=", name } } then
          update_output ()
          return
        end
      end
      changed ()
    end)
    changed ()
  end)
  for _, om in ipairs { defaults, devices, sinks, streams, sources, links } do
    om:activate ()
  end
end)
