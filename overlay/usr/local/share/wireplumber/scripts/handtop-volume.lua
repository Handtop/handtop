-- Handtop: no loud or leaking surprises when the output changes. See docs/apps/sound.md.
--
-- 1. Pulling the headphones: the speaker's amplifier goes on, and the kernel driver then waits
--    0.7 s before PipeWire gets to set the mute. And a new volume reaches the sound that is already
--    on its way 50 to 80 ms late. So the output is muted in hardware before it changes, and the new
--    one gets its own volume and mute once the old sound has run out.
-- 2. A Bluetooth headset has one volume. WirePlumber keeps one each for music and call mode, and a
--    new one starts at the default.
-- 3. What has no volume yet starts at 40 %, because it may be in somebody's ears. The handheld's
--    speaker and displays start at 100 %: they have their own limits.

cutils = require ("common-utils")
devinfo = require ("device-info-cache")
log = Log.open_topic ("s-handtop")

local HDMI = "alsa_card.platform-soc_ahub1_mach_hdmi"
local QUIET, FULL = 0.064, 1.0                 -- 40 % and 100 % on the cubic scale of wpctl
local RUN_OUT, STEP = 150, 30                  -- ms

local cards = {}         -- the handheld's own card, by device name: { route = active one, target = ... }
local headsets = {}      -- the current selection, by device name
local state = State ("handtop-headsets")
local saved = state:load ()

local function average (volumes)
  local sum, count = 0, 0
  for _, volume in ipairs (volumes or {}) do
    sum, count = sum + volume, count + 1
  end
  return count > 0 and sum / count or nil
end

local function set_route (device, id, target, muted, save)
  local volumes = { "Spa:Float" }
  for _, volume in ipairs (target.volumes) do
    table.insert (volumes, volume)
  end
  device:set_param ("Route", Pod.Object {
    "Spa:Pod:Object:Param:Route", "Route",
    index = target.index,
    device = tonumber (id),
    props = Pod.Object {
      "Spa:Pod:Object:Param:Props", "Route",
      mute = muted,
      channelVolumes = Pod.Array (volumes),
    },
    save = save,
  })
end

local function active_output (device, target)
  for p in device:iterate_params ("Route") do
    local route = cutils.parseParam (p, "Route")
    if route and route.direction == "Output" and route.name == target.name
        and route.index == target.index and route.device == target.id and route.props then
      return route.props.properties, route.save
    end
  end
end

-- Keep the stereo balance even in a mono call. A change there scales both channels
-- together on return. A zero level mustn't erase which side was silent.
local function headset_values (pair, route)
  if route:match ("%-hf%-output$") then return { pair.level }, pair.mute end
  local old = average (pair.volumes)
  if old == pair.level then return pair.volumes, pair.mute, pair.map end
  local volumes = {}
  for i, volume in ipairs (pair.volumes) do
    volumes [i] = old > 0 and math.min (volume * pair.level / old, math.max (1, pair.level)) or pair.level
  end
  return volumes, pair.mute, pair.map
end

local function load_pair (name)
  if not saved [name] then return end
  local ok, pair = pcall (function () return Json.Raw (saved [name]):parse () end)
  if not ok or type (pair) ~= "table" or type (pair.mute) ~= "boolean"
      or type (pair.level) ~= "number" or pair.level < 0 or pair.level >= math.huge
      or type (pair.volumes) ~= "table" or #pair.volumes == 0 then return end
  if pair.map and (type (pair.map) ~= "table" or #pair.map ~= #pair.volumes) then return end
  for i, v in ipairs (pair.volumes) do
    if type (v) ~= "number" or v < 0 or v >= math.huge
        or (pair.map and type (pair.map [i]) ~= "string") then return end
  end
  return pair
end

local function remember (name, headset, props)
  local level = average (props.channelVolumes)
  if not level or props.mute == nil then return end
  local pair = headset.pair
  pair.level, pair.mute = level, props.mute
  if #props.channelVolumes > 1 and level > 0 then
    pair.volumes = props.channelVolumes
    pair.map = props.channelMap or pair.map
    if pair.map and #pair.map ~= #pair.volumes then pair.map = nil end
  end
  local json = Json.Object { level = level, mute = pair.mute, volumes = Json.Array (pair.volumes),
      map = pair.map and Json.Array (pair.map) }:to_string ()
  if saved [name] ~= json then
    saved [name] = json
    -- A restart during a call must not recover the older music level.
    if not state:save (saved) then log:notice ("could not save headset volume") end
  end
end

-- Mute the output in use, whatever it is, and leave the rest of it alone.
local function mute_now (device)
  for p in device:iterate_params ("Route") do
    local route = cutils.parseParam (p, "Route")
    if route and route.direction == "Output" then
      device:set_param ("Route", Pod.Object {
        "Spa:Pod:Object:Param:Route", "Route",
        index = route.index,
        device = route.device,
        props = Pod.Object { "Spa:Pod:Object:Param:Props", "Route", mute = true },
        save = false,
      })
    end
  end
end

-- The handheld's own output changes: muted before and meanwhile, then as it should be.
local function change_quietly (device, id, name, target)
  local card = cards [name]
  target.id = tonumber (id)
  if card.target and card.target.index == target.index and card.target.id == target.id
      and card.target.name == target.name then  -- WirePlumber asks twice
    return
  end
  card.target = target
  mute_now (device)
  set_route (device, id, target, true, false)

  local waited = 0
  local function check ()
    if cards [name] ~= card or card.target ~= target then return end
    waited = waited + STEP
    -- The switch itself takes up to 0.7 s, and everything here waits for it. Count from its end.
    local props = active_output (device, target)
    if props and props.mute then
      target.since = target.since or waited
    else
      target.since = nil
    end
    if target.since and waited - target.since >= RUN_OUT then
      card.target, card.route = nil, target.name
      log:notice (target.name .. ": " .. (target.mute and "muted" or "on"))
      set_route (device, id, target, target.mute, target.save)
    elseif waited >= 3000 then
      card.target, card.route = nil, false     -- the next selection must also switch quietly
      if not props or not props.mute then mute_now (device) end
      log:notice ("output change unconfirmed, leaving it muted")
    else
      Core.timeout_add (STEP, function () check (); return false end)
    end
  end
  Core.timeout_add (STEP, function () check (); return false end)
end

SimpleEventHook {
  name = "handtop/route-volume",
  after = { "device/find-stored-routes", "device/find-best-routes", "device/apply-route-props" },
  before = "device/apply-routes",
  interests = { EventInterest { Constraint { "event.type", "=", "select-routes" } } },
  execute = function (event)
    local device = event:get_subject ()
    local props = device.properties
    local name = props ["device.name"]
    local selected = event:get_data ("selected-routes")
    local info = devinfo:get_device_info (device)
    if not name or not selected or not info then
      return
    end
    local bluetooth = props ["device.api"] == "bluez5"
    local own = props ["device.form-factor"] == "internal" and name ~= HDMI
    local result = {}
    for id, json in pairs (selected) do
      local route = Json.Raw (json):parse ()
      local route_info = devinfo.find_route_info (info, route, false)
      if route_info and route_info.direction == "Output" then
        local wanted = route.props or {}
        local volumes, mute = wanted.channelVolumes, wanted.mute or false
        if not average (volumes) then
          local loud = name == HDMI or (own and not route_info.name:find ("headphones"))
          volumes = { loud and FULL or QUIET }
        end
        if bluetooth then
          local pair = headsets [name] and headsets [name].pair or load_pair (name)
          if not pair then
            pair = { level = average (volumes), mute = mute, volumes = volumes, map = wanted.channelMap }
          elseif #pair.volumes == 1 and #volumes > 1 then
            -- A call was the first mode we saw. Music can already have a saved balance.
            pair.volumes, pair.map = volumes, wanted.channelMap
          end
          local this = { name = route_info.name, index = route_info.index, id = tonumber (id),
                         serial = props ["object.serial"], pair = pair }
          headsets [name] = this
          volumes, mute, wanted.channelMap = headset_values (pair, this.name)
          Core.timeout_add (1500, function ()
            if headsets [name] == this then
              local live = active_output (device, this)
              if live then remember (name, this, live) end
            end
            return false
          end)
        end
        local card = cards [name]
        if own and (not card or card.serial ~= props ["object.serial"]) then
          card = { serial = props ["object.serial"] }
        end
        if own and card.route ~= nil and (card.target or card.route ~= route_info.name) then
          change_quietly (device, id, name, { index = route_info.index, name = route_info.name,
              volumes = volumes, mute = mute, save = route_info.save })
          goto next
        elseif own then
          card.route = route_info.name
          cards [name] = card
        end
        wanted.channelVolumes = Json.Array (volumes)
        wanted.mute = mute
        wanted.channelMap = #volumes > 1 and wanted.channelMap and Json.Array (wanted.channelMap) or nil
        wanted.iec958Codecs = wanted.iec958Codecs and Json.Array (wanted.iec958Codecs) or nil
        json = Json.Object { index = route.index, props = Json.Object (wanted) }:to_string ()
      end
      result [id] = json
      ::next::
    end
    event:set_data ("selected-routes", result)
  end
}:register ()

-- Remember what you set, in either mode of a headset.
SimpleEventHook {
  name = "handtop/headset-volume",
  before = "device/store-or-restore-routes",
  interests = {
    EventInterest {
      Constraint { "event.type", "=", "device-params-changed" },
      Constraint { "event.subject.param-id", "=", "Route" },
    },
  },
  execute = function (event)
    local device = event:get_subject ()
    local name = device.properties ["device.name"]
    local card, headset = cards [name], headsets [name]
    if card and card.target and card.serial == device.properties ["object.serial"] then
      local target = card.target
      local props, save = active_output (device, target)
      if not props or not props.mute then target.since = nil end
      -- Our temporary mute has save=false. Keep a volume or mute set meanwhile.
      if props and save then
        target.volumes = props.channelVolumes or target.volumes
        target.mute, target.save = props.mute, true
        if not props.mute then mute_now (device) end
      end
    elseif headset and headset.serial == device.properties ["object.serial"] then
      -- Before WirePlumber marks it active, the first report can still be the
      -- new profile's old level. Subsequent edits count even during the switch.
      local info = devinfo:get_device_info (device)
      local route = info and devinfo.find_route_info (info, headset, false)
      if route and route.active then
        local props = active_output (device, headset)
        if props then remember (name, headset, props) end
      end
    end
  end
}:register ()

SimpleEventHook {
  name = "handtop/headset-gone",
  interests = { EventInterest { Constraint { "event.type", "=", "device-removed" } } },
  execute = function (event)
    local props = event:get_properties ()
    local name, serial = props ["device.name"], props ["object.serial"]
    if headsets [name] and headsets [name].serial == serial then headsets [name] = nil end
    if cards [name] and cards [name].serial == serial then cards [name] = nil end
  end
}:register ()
