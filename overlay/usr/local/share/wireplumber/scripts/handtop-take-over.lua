-- Handtop: sound moves to headphones when you connect them.
--
-- A new Bluetooth or USB output and plugging headphones into the jack count as choosing
-- them. HDMI displays don't take over: many accept sound but have no speakers
-- (handtop-sound asks). See docs/apps/sound.md.

cutils = require ("common-utils")
log = Log.open_topic ("s-handtop")

local CONFIGURED = "default.configured.audio.sink"
local state = State ("handtop-outputs")
local saved = state:load ()
local function store ()
  if not state:save (saved) then log:notice ("could not save output choices") end
end

-- Six seconds at login, even if WirePlumber itself restarts. A replacement card
-- can have a new serial after a restart of the monitor in the same PipeWire session.
local cookie = tostring (Core.get_info ().cookie)
local now = GLib.get_monotonic_time ()
local login = tonumber (saved.login)
local existing, present, headphones = {}, {}, {}
for key in pairs (saved) do
  if key:match ("^card%.") then
    if saved.cookie == cookie then existing [key] = true end
    saved [key] = nil
  end
end
if saved.cookie ~= cookie or not login or login > now then
  login = now
  saved.cookie, saved.login = cookie, tostring (now)
  store ()
end
local function ready () return GLib.get_monotonic_time () - login >= 6000000 end
Core.timeout_add (6000, function () existing = nil; return false end)

local function defaults (source)
  local om = source:call ("get-object-manager", "metadata")
  return om:lookup { Constraint { "metadata.name", "=", "default" } }
end

local function sink (metadata, key)
  local value = metadata:find (0, key)
  if not value then return end
  local ok, data = pcall (function () return Json.Raw (value):parse () end)
  if ok and type (data) == "table" and type (data.name) == "string" then return data.name end
end

-- Start with WirePlumber's choices on an existing card. Keep the last outputs in
-- order of use: WirePlumber also adds the device's session priority to that order.
local recent = {}
local old = not saved.last1 and State ("default-nodes"):load ()
while true do
  local i = #recent + 1
  local key = i == 1 and CONFIGURED or CONFIGURED .. "." .. (i - 2)
  local name = saved ["last" .. i] or (old and old [key])
  if not name then break end
  recent [i], saved ["last" .. i] = name, name
end

local function remember (name, remove)
  if not name or (not remove and name == recent [1]) then return end
  for i, other in ipairs (recent) do
    if other == name then table.remove (recent, i); break end
  end
  if not remove then table.insert (recent, 1, name) end
  for i, other in ipairs (recent) do saved ["last" .. i] = other end
  saved ["last" .. (#recent + 1)] = nil
  return true
end

-- The monitor can publish the card well before it has negotiated an output.
local function first_output (card, seeding)
  local serial, name = card ["object.serial"], card ["device.name"]
  if not serial or not name or present [serial] then return end
  local key = "card." .. name
  local new = not existing or not existing [key]
  if seeding and new then return end
  if existing then existing [key] = nil end
  present [serial], saved [key] = key, serial
  store ()
  return new
end

local function configure (metadata, name, kind)
  log:notice ("sound moves to " .. kind)
  metadata:set (0, CONFIGURED, "Spa:String:JSON", Json.Object { name = name }:to_string ())
end

local function use (source, name, kind, jack)
  local metadata = defaults (source)
  if metadata and name then
    local previous = sink (metadata, "default.audio.sink")
    local changed = remember (previous)
    if jack and previous and previous ~= name then
      saved.jack, saved.device = name, jack
      changed = true
    end
    if remember (name) or changed then store () end
    configure (metadata, name, kind)
  end
end

SimpleEventHook {
  name = "handtop/output-connected",
  interests = {
    EventInterest { Constraint { "event.type", "=", "device-added" } },
    EventInterest {
      Constraint { "event.type", "=", "node-added" },
      Constraint { "media.class", "=", "Audio/Sink", type = "pw-global" },
    },
  },
  execute = function (event)
    local props = event:get_subject ().properties
    local source = event:get_source ()
    if event:get_properties () ["event.type"] == "device-added" then
      if existing then first_output (props, true) end
      return
    end
    if not props ["device.id"] then return end
    local device = source:call ("get-object-manager", "device"):lookup {
      Constraint { "bound-id", "=", props ["device.id"], type = "gobject" }
    }
    if not device then return end
    local card = device.properties
    local bluetooth = props ["device.api"] == "bluez5"
    if not bluetooth and card ["device.bus"] ~= "usb" then return end
    if first_output (card) and ready () then
      use (source, props ["node.name"], bluetooth and "Bluetooth" or "USB")
    end
  end
}:register ()

-- A profile change replaces the sink, but the device remains, even during a long gap.
SimpleEventHook {
  name = "handtop/output-gone",
  interests = { EventInterest { Constraint { "event.type", "=", "device-removed" } } },
  execute = function (event)
    local serial = event:get_properties () ["object.serial"]
    local key = present [serial]
    if key then
      present [serial] = nil
      if saved [key] == serial then saved [key] = nil; store () end
    end
  end
}:register ()

SimpleEventHook {
  name = "handtop/headphones-plugged-in",
  interests = {
    EventInterest {
      Constraint { "event.type", "=", "device-params-changed" },
      Constraint { "event.subject.param-id", "=", "EnumRoute" },
    },
    EventInterest { Constraint { "event.type", "=", "device-added" } },
  },
  execute = function (event)
    local device = event:get_subject ()
    local name = device.properties ["device.name"]
    if not name or device.properties ["device.api"] ~= "alsa" or device.properties ["device.bus"] == "usb" then
      return
    end
    local plugged = nil
    for p in device:iterate_params ("EnumRoute") do
      local route = cutils.parseParam (p, "EnumRoute")
      if route and route.direction == "Output" and route.name:find ("headphones") then
        plugged = plugged or route.available == "yes"
      end
    end
    local before = headphones [name]
    headphones [name] = plugged
    if ready () and plugged and before == false then
      local source = event:get_source ()
      for node in source:call ("get-object-manager", "node"):iterate {
        Constraint { "media.class", "=", "Audio/Sink", type = "pw-global" },
      } do
        if tostring (node.properties ["device.id"]) == tostring (device ["bound-id"]) then
          use (source, node.properties ["node.name"], "headphones", name)
          break
        end
      end
    end
  end
}:register ()

-- On a pull the speaker and jack still have the same node. Only undo our own
-- automatic choice. A subsequent choice in Sound or another connection wins.
SimpleEventHook {
  name = "handtop/return-output",
  after = { "default-nodes/find-best-default-node", "default-nodes/find-selected-default-node",
            "default-nodes/find-stored-default-node" },
  before = "default-nodes/apply-default-node",
  interests = {
    EventInterest {
      Constraint { "event.type", "=", "select-default-node" },
      Constraint { "default-node.type", "=", "audio.sink" },
    },
  },
  execute = function (event)
    local source = event:get_source ()
    local metadata = defaults (source)
    local choice = metadata and sink (metadata, CONFIGURED)
    if not choice then
      if not saved.jack and remember (event:get_data ("selected-node")) then store () end
      return
    end
    local available = {}
    for _, props in ipairs (event:get_data ("available-nodes"):parse ()) do
      local name = props ["node.name"]
      if name then available [name] = true end
    end
    -- While still plugged in the jack itself can be the output to return to.
    -- Choosing it again by hand after another output ends the automatic choice.
    local pulled = saved.jack and headphones [saved.device] == false
    local manual = choice == saved.jack and recent [1] ~= choice
    local restore = pulled and choice == saved.jack and not manual
    if pulled or manual then
      remember (saved.jack, true)
      saved.jack, saved.device = nil, nil
      store ()
    end
    if not restore and available [choice] then
      if remember (choice) then store () end
      return
    end
    local best
    for _, name in ipairs (recent) do
      if available [name] then best = name; break end
    end
    if best then event:set_data ("selected-node", best) end
    if restore then
      -- During startup the previous headset may still be appearing. Keep it
      -- configured while the best available output plays in the meantime.
      local previous = existing and recent [1] or best
      if previous then configure (metadata, previous, "previous output") end
    end
  end
}:register ()
