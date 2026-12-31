-- Handtop: sound moves to headphones when you connect them.
--
-- WirePlumber goes back to the output you chose last, even when headphones are connected after that.
-- Here a Bluetooth or USB output that appears, and headphones plugged into the jack, count as being
-- chosen. When they go away WirePlumber returns to the one before by itself. HDMI displays don't take
-- over: many accept sound but have no speakers (handtop-sound asks). See docs/apps/sound.md.

cutils = require ("common-utils")
log = Log.open_topic ("s-handtop")

-- What is there when the session starts isn't "connected now": keep the last choice then.
local ready = false
Core.timeout_add (6000, function () ready = true; return false end)

local present = {}       -- outputs' devices that already took over, by device or node name
local headphones = {}    -- last known state of a card's headphone jack, by device name

local function use (source, name, why)
  local om = source:call ("get-object-manager", "metadata")
  local metadata = om:lookup { Constraint { "metadata.name", "=", "default" } }
  if metadata and name then
    log:notice ("sound moves to " .. name .. ": " .. why)
    metadata:set (0, "default.configured.audio.sink", "Spa:String:JSON",
        Json.Object { ["name"] = name }:to_string ())
  end
end

-- The name a Bluetooth headset keeps while it changes between music and call mode.
local function owner (props)
  local name = props ["node.name"] or ""
  return name:match ("^bluez_output%.([%x_]+)") or props ["device.id"] or name
end

SimpleEventHook {
  name = "handtop/output-connected",
  interests = {
    EventInterest {
      Constraint { "event.type", "=", "node-added" },
      Constraint { "media.class", "=", "Audio/Sink", type = "pw-global" },
    },
  },
  execute = function (event)
    local props = event:get_subject ().properties
    local source = event:get_source ()
    local bluetooth = props ["device.api"] == "bluez5"
    local usb = false
    if not bluetooth and props ["device.id"] then
      local device = source:call ("get-object-manager", "device"):lookup {
        Constraint { "bound-id", "=", props ["device.id"], type = "gobject" }
      }
      usb = device ~= nil and device.properties ["device.bus"] == "usb"
    end
    if not (bluetooth or usb) then
      return
    end
    local key = tostring (owner (props))
    local new = not present [key]
    present [key] = true
    if new and ready then
      use (source, props ["node.name"], "connected")
    end
  end
}:register ()

-- Forget a device once none of its outputs has been there for a while. Changing between music and
-- call mode takes its output away for a moment only.
SimpleEventHook {
  name = "handtop/output-gone",
  interests = {
    EventInterest {
      Constraint { "event.type", "=", "node-removed" },
      Constraint { "media.class", "=", "Audio/Sink", type = "pw-global" },
    },
  },
  execute = function (event)
    -- What went away can't be asked for its name any more: look at what is left.
    local om = event:get_source ():call ("get-object-manager", "node")
    Core.timeout_add (4000, function ()
      local left = {}
      for node in om:iterate { Constraint { "media.class", "=", "Audio/Sink", type = "pw-global" } } do
        left [tostring (owner (node.properties))] = true
      end
      for key in pairs (present) do
        if not left [key] then
          present [key] = nil
        end
      end
      return false
    end)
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
    if not name or device.properties ["device.api"] ~= "alsa" then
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
    if ready and plugged and before == false then
      local source = event:get_source ()
      for node in source:call ("get-object-manager", "node"):iterate {
        Constraint { "media.class", "=", "Audio/Sink", type = "pw-global" },
      } do
        if tostring (node.properties ["device.id"]) == tostring (device ["bound-id"]) then
          use (source, node.properties ["node.name"], "headphones plugged in")
          break
        end
      end
    end
  end
}:register ()
