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
local headsets = {}      -- by device name: { route, volume, mute, switching }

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

local function active_output (device)
  for p in device:iterate_params ("Route") do
    local route = cutils.parseParam (p, "Route")
    if route and route.direction == "Output" then
      return route.name
    end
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
  if card.target then                          -- on its way already; WirePlumber asks twice
    if card.target.index ~= target.index then
      card.target = target
      set_route (device, id, target, true, false)
    end
    return
  end
  card.target = target
  mute_now (device)
  set_route (device, id, target, true, false)

  local waited, since = 0, nil
  local function check ()
    waited = waited + STEP
    -- The switch itself takes up to 0.7 s, and everything here waits for it. Count from its end.
    since = since or (active_output (device) == card.target.name and waited) or nil
    if (not since or waited - since < RUN_OUT) and waited < 3000 then
      Core.timeout_add (STEP, function () check (); return false end)
      return
    end
    local last = card.target
    card.target = nil
    card.route = last.name
    log:notice (last.name .. ": " .. (last.mute and "muted" or "on"))
    set_route (device, id, last, last.mute, last.save)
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
          local headset = headsets [name]
          -- Also in the second round, or its own saved volume comes back.
          if headset and headset.volume and (headset.switching or headset.route ~= route_info.name) then
            log:notice (route_info.name .. ": keeps the headset's volume")
            volumes, mute = { headset.volume }, headset.mute
          end
          headsets [name] = { route = route_info.name, volume = average (volumes), mute = mute,
                              switching = true }
          local this = headsets [name]
          Core.timeout_add (1500, function () this.switching = false; return false end)
        end
        local card = cards [name] or {}
        if own and card.route and (card.target or card.route ~= route_info.name) then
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
  after = "device/store-or-restore-routes",
  interests = {
    EventInterest {
      Constraint { "event.type", "=", "device-params-changed" },
      Constraint { "event.subject.param-id", "=", "Route" },
    },
  },
  execute = function (event)
    local device = event:get_subject ()
    local headset = headsets [device.properties ["device.name"]]
    if not headset or headset.switching then
      return
    end
    for p in device:iterate_params ("Route") do
      local route = cutils.parseParam (p, "Route")
      if route and route.direction == "Output" and route.name == headset.route and route.props then
        local props = route.props.properties
        headset.volume = average (props.channelVolumes) or headset.volume
        headset.mute = props.mute or false
      end
    end
  end
}:register ()

SimpleEventHook {
  name = "handtop/headset-gone",
  interests = { EventInterest { Constraint { "event.type", "=", "device-removed" } } },
  execute = function (event)
    headsets [event:get_subject ().properties ["device.name"] or ""] = nil
  end
}:register ()
