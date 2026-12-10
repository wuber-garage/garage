-- Module: Drive.Service
-- Purpose: Open/pause, price, place, service, caster, summoners, who casts, soul shards, advert
--   targets.
-- API: W.Drive, DR.refusals, DR.adPosted, DR.IsOpen, DR.Selling, DR.Mode, DR.RaidOn, DR.IsPaused,
--   DR.AutoPauseReason, DR.AutoPauseLine, DR.AutoPauseCheck (driver auto pause),
--   DR.CREW_NEED, DR.CREW_LINE, DR.CrewHere, DR.CrewShort, DR.CrewOffline (Open needs the crew, 2.4.8),
--   DR.InviteMissingCrew, DR.CrewRefusalButtons (2.6.2: refusal buttons when crew is short),
--   DR.CrewWaitLine (2.5.1: a crew member relogging),
--   DR.CrewParked, DR.CrewStops, DR.CrewHold, DR.CrewParkedLine, DR.CrewOnCall (2.5.1/2.6.2: "Keep driving with clickers offline", "Open with my crew on call"),
--   DR.ClickersOfflineWire, DR.ClickersOfflineHeard (2.5.1: a crew window follows its captain's setting),
--   DR.SetOpen, DR.SetPaused, DR.LastRide, DR.SetLastRide, DR.UnfinishedCount, DR.CheckLastRide, DR.SetPrice, DR.SetDest, DR.SetService, DR.SetCaster, DR.NameOf,
--   DR.Summoners, DR.SetSummoners, DR.AddSummoner, DR.RemoveSummoner, DR.SetOpt, DR.CastOrder,
--   DR.MainCaster, DR.CanCast, DR.MayCast, DR.NextCaster, DR.Payee, DR.PayeeHasApp, DR.WhoIs,
--   DR.TeamShards, DR.ShardsChanged, DR.AdTargets, DR.NextAd, DR.MarkAdvert, DR.AdvertDue,
--   DR.AdvertText, DR.CheckAdvert
-- Internals: myKey, o, AUTO_LINES, autoSeen, parkFrom, clickersOffline, onCallFrom, hasTwoCrew, crewOnCall, missingCrew
-- Uses: (none)
-- Later: (none)
-- Events: listens On BAG_UPDATE_DELAYED, On PLAYER_FLAGS_CHANGED, On PLAYER_ENTERING_WORLD, Listen ADVERT; fires DRIVE_CREW, SETTINGS
-- Standalone: no
-- Test: tests/drive/service_test.lua
-- From: Drive_Service.lua 1-602 (Wuber 2.2.1)
--
-- Drive_Service: running the service as one crew (Ritual Rides' Service.lua and the settings
-- side of its Commands.lua).
--
--   Open / Pause, price, place, service name, caster and habits: set here, shared with the
--   crew (CFG, PAU, SVC). Open is W.Char().drive (GO ONLINE).
--   The main caster: one Warlock summons (W.Char().caster, "" = whoever clicks); when it
--   cannot (no shard, cooldown, not in the group, silent 45 s) the next crew Warlock by name
--   takes over, and hands back when it can again.
--   Soul Shards: a warning at opts.lowShards and each lower count; the crew's total.
--   Adverts: which joined channel is next, and the reminder when one is due.
--   Blocked players: never invited, listed or served; shared BLK/UBL; told why once in 10 min.
--   DR.Readiness(): the "Ready to drive" card. DR.Tick(): once a second.

local _, W = ...
local Mod = W.Module("Drive.Service", {})
W.Drive = W.Drive or {}
local DR = W.Drive

local plain, str, num = W.Plain, W.Str, W.Num

DR.refusals = DR.refusals or {}
DR.adPosted = DR.adPosted or {} -- [channel base, lower case] = GetTime() of the last post there

local function o() return DR.opts() end
local function myKey() return W.myKey end

---------------------------------------------------------------------------
-- Open, paused, and the settings the crew shares
---------------------------------------------------------------------------

-- Open: selling (GO ONLINE), or in raid mode raid summons running (Start). Mode-aware for the
-- UI; the selling side of the engine asks DR.Selling().
function DR.IsOpen()
	if not DR.on then return false end
	if DR.Mode() == "raid" then return DR.RaidOn() end
	return DR.Selling()
end

-- Selling summons now (sell mode, open): what invites, whispers, trades and beacons need.
function DR.Selling()
	if not DR.on or DR.Mode() ~= "sell" then return false end
	if DR.Role() == "driver" then return DR.char().drive == true end
	return DR.crewOpen == true
end

-- Sell or raid mode: the runner's choice; a crew member follows the runner's CFG.
function DR.Mode()
	local ch = DR.char()
	if ch.captain ~= "" then return DR.crewMode == "raid" and "raid" or "sell" end
	return ch.mode == "raid" and "raid" or "sell"
end

-- Raid summons running (the console's Start), in raid mode.
function DR.RaidOn()
	if not DR.on or DR.Mode() ~= "raid" then return false end
	if DR.char().captain ~= "" then return DR.crewRaidRun == true end
	return DR.char().raidRun == true
end

function DR.IsPaused() return DR.char().paused == true end

---------------------------------------------------------------------------
-- (driver auto pause) A runtime pause, never saved: while the driver is AFK, inside an instance (dungeon, raid,
-- battleground, arena) or on a flight path, nothing is invited or whispered by itself. It is read live from the
-- game each time, so it ends by itself when the driver is back and leaves the saved driving setting alone.
---------------------------------------------------------------------------

local AUTO_LINES = W.LWords(function() return { away = W.L["Paused: away"], instance = W.L["Paused: in an instance"], flight = W.L["Paused: on a flight"],
	crew = W.L["Paused: crew not complete"] } end)

---------------------------------------------------------------------------
-- (2.4.8) Open needs the crew: a rider is summoned to the driver's place and brings nobody, so in sell mode a driver
-- lists only with at least 3 people in their own group who can click the ritual portal (the caster and 2 crew
-- members in the group). The crew list with "here" (DR.Crew) counts, not the group size: riders in the group never
-- count as clickers. Raid mode (the raid clicks) never asks.
---------------------------------------------------------------------------

DR.CREW_NEED = 3
W.LWords(function() DR.CREW_LINE = W.L["Open needs 2 others in your group to click the portal: invite them from Crew."] end) -- a string other files read at use

-- The people in my group who can click the portal: me and the crew members in my group who are online (the game
-- keeps a disconnected member in the group, but they cannot click).
function DR.CrewHere()
	local n = 0
	for _, m in ipairs(DR.Crew()) do
		if m.here and (m.me or DR.Online(DR.units[m.key]) ~= false) then n = n + 1 end
	end
	return n
end

-- A crew member in my group who is disconnected (the game keeps them in the party; they cannot click): the crew
-- screens say so (Ready checklist, Crew page), as CrewHere does not count them.
function DR.CrewOffline(key)
	local unit = key and DR.units[key]
	return unit ~= nil and DR.Online(unit) == false
end

-- (2.5.1) A crew member who logs out to relog (or to move to another zone) stays in the group, offline. The open
-- driver stays paused for the crew (nobody can click for them), but the Drive screen says whom it waits for and that
-- it goes on by itself (the queue timer looks every second), not "invite them". nil unless open and short with every
-- missing clicker one of those offline members (one who left the group still gets DR.CREW_LINE).
local function offlineCrew()
	local names = {}
	for _, m in ipairs(DR.Crew()) do
		if m.here and not m.me and DR.CrewOffline(m.key) then names[#names + 1] = W.Short(m.name) end
	end
	return names
end

function DR.CrewWaitLine()
	if not DR.IsOpen() or not DR.CrewShort() then return nil end
	local names = offlineCrew()
	if #names == 0 or DR.CrewHere() + #names < DR.CREW_NEED then return nil end
	return W.Lf("Waiting for %s to come back online: driving goes on by itself.", table.concat(names, ", "))
end

-- (2.5.1, power users) "Keep driving with clickers offline" (DR.Opt("clickersOffline"), off by default): a player
-- with several Warlocks keeps the clickers logged out and logs them in when a rider is waiting. While it is on and
-- every missing clicker is a crew member in the group who is offline, the crew rule does not stop the service
-- (DR.CrewStops is false: open, listed as busy, riders taken), but DR.CrewHold keeps every summon back until enough of
-- the crew can click. A clicker who left the group still stops it: logging in would not bring them to the portal.
-- The setting as this window obeys it: the runner's own; a crew window follows its captain's (CFG field 13, heard
-- from the captain only), so a crew Warlock's own window holds exactly as the runner's does. A crew window of 2.5.0
-- does not hear it and does not hold. Off: "" on the wire, so the CFG is as before byte for byte.
-- What a crew window heard is kept in this character's saved data, per captain (DR.char().clickersOfflineFrom), so
-- after a /reload or a login the window holds from its first moment, not only once the captain's CFG comes in. The key
-- is written only when a captain's setting was heard on, and taken away when it is heard off: a crew window that never
-- heard it on writes nothing, and its saved data stays as in 2.5.0.
local function parkFrom() -- [captain key] = true: that captain's CFG said "keep driving with clickers offline"
	local ch = DR.char()
	return type(ch.clickersOfflineFrom) == "table" and ch.clickersOfflineFrom or nil
end
local function clickersOffline()
	if DR.IsCaptain() then return DR.Opt("clickersOffline") == true end
	local cap = DR.CaptainKey()
	local from = cap ~= nil and parkFrom()
	return from and from[cap] == true or false
end

local function onCallFrom() -- [captain key] = true: that captain's CFG said "Open with my crew on call"
	local ch = DR.char()
	return type(ch.crewOnCallFrom) == "table" and ch.crewOnCallFrom or nil
end
local function hasTwoCrew()
	local n = 0
	for _, m in ipairs(DR.Crew()) do
		if not m.me then n = n + 1 end
	end
	return n >= (DR.CREW_NEED - 1)
end
local function crewOnCall()
	if DR.IsCaptain() then return DR.Opt("crewOnCall") == true and hasTwoCrew() end
	local cap = DR.CaptainKey()
	local from = cap ~= nil and onCallFrom()
	return from and from[cap] == true or false
end
local function missingCrew()
	local names = {}
	for _, m in ipairs(DR.Crew()) do
		if not m.me and not m.here then names[#names + 1] = W.Short(m.name) end
	end
	return names
end

-- CFG field 13: "" off, "1" clickersOffline, "2" crewOnCall, "3" both (2.5.1-2.6.1 crew windows read only "1" as on).
function DR.ClickersOfflineWire()
	local off, onCall = clickersOffline(), crewOnCall()
	if off and onCall then return "3"
	elseif onCall then return "2"
	elseif off then return "1"
	end
	return ""
end

-- A CFG's field 13 from a crew window (Drive.Team): counts only from my captain.
function DR.ClickersOfflineHeard(key, v)
	local cap = DR.CaptainKey()
	if not key or key ~= cap or key == W.myKey then return end
	local off = v == "1" or v == "3"
	local onCall = v == "2" or v == "3"
	local from = parkFrom()
	local fromCall = onCallFrom()
	local chOff = (from ~= nil and from[key] == true) ~= off
	local chCall = (fromCall ~= nil and fromCall[key] == true) ~= onCall
	if not chOff and not chCall then return end
	local ch = DR.char()
	if chOff then
		if off then
			ch.clickersOfflineFrom = from or {}
			ch.clickersOfflineFrom[key] = true
		else
			from[key] = nil
			if next(from) == nil then ch.clickersOfflineFrom = nil end
		end
		W.Fire("SETTINGS", "drive.clickersOffline")
	end
	if chCall then
		if onCall then
			ch.crewOnCallFrom = fromCall or {}
			ch.crewOnCallFrom[key] = true
		else
			fromCall[key] = nil
			if next(fromCall) == nil then ch.crewOnCallFrom = nil end
		end
		W.Fire("SETTINGS", "drive.crewOnCall")
	end
	if DR.on then DR.AutoPauseCheck() end
	DR.Changed()
end

function DR.CrewOnCall()
	return crewOnCall() and DR.CrewShort()
end

function DR.CrewParked()
	if not DR.CrewShort() then return false end
	if crewOnCall() then return true end
	if not clickersOffline() then return false end
	local n = #offlineCrew()
	return n > 0 and DR.CrewHere() + n >= DR.CREW_NEED
end

-- The crew rule stops the service (no Open, not listed, paused): the crew is short and not parked as above.
function DR.CrewStops()
	return DR.CrewShort() and not DR.CrewParked()
end

-- No summon now: the setting is on and fewer than DR.CREW_NEED can click (the setting off: never; the 2.4.8 pause does it).
function DR.CrewHold()
	return (clickersOffline() or crewOnCall()) and DR.CrewShort()
end

-- The Drive screen's line while parked, naming whom to log in or invite; nil otherwise.
function DR.CrewParkedLine()
	if not DR.CrewParked() then return nil end
	local miss = crewOnCall() and missingCrew() or {}
	if #miss > 0 then
		return W.Lf("Crew on call: invite %s when a rider is waiting.", table.concat(miss, ", "))
	end
	local off = offlineCrew()
	if clickersOffline() and #off > 0 then
		return W.Lf("Clickers offline: log in %s to summon riders.", table.concat(off, ", "))
	end
	if #off > 0 then
		return W.Lf("Crew on call: invite %s when a rider is waiting.", table.concat(off, ", "))
	end
	local all = {}
	for _, m in ipairs(DR.Crew()) do
		if not m.me then all[#all + 1] = W.Short(m.name) end
	end
	return W.Lf("Crew on call: invite %s when a rider is waiting.", table.concat(all, ", "))
end

local inviteCrewIdx = 0

-- Opens the chat box with "/invite <name>" for each missing saved crew member, one at a time.
function DR.InviteMissingCrew()
	local crew = DR.Crew()
	local missing, total = {}, 0
	for _, m in ipairs(crew) do
		if not m.me then
			total = total + 1
			if not m.here and m.name and m.name ~= "" then
				missing[#missing + 1] = m.name
			end
		end
	end
	if #missing == 0 then
		if W.UI and W.UI.Toast then
			W.UI.Toast(total == 0 and W.L["No saved crew members to invite"] or W.L["All saved crew members are already in your group"], "info")
		end
		return false
	end
	inviteCrewIdx = (inviteCrewIdx % #missing) + 1
	local name = missing[inviteCrewIdx]
	if type(DR.ChatBox) ~= "function" then error("DR.ChatBox missing") end
	return DR.ChatBox("/invite " .. name)
end

-- The two buttons shown on the Ready card and when Open is refused with "crew".
function DR.CrewRefusalButtons()
	local inv = function() DR.InviteMissingCrew() end
	local find = function()
		local UI = W.UI
		if UI and UI.SelectTab then UI.SelectTab("Clickers") end
	end
	return {
		{ W.L["Invite my crew"], inv, label = W.L["Invite my crew"], run = inv },
		{ W.L["Find clickers"], find, label = W.L["Find clickers"], run = find },
	}
end

-- Sell mode with fewer than DR.CREW_NEED of the crew in my group: Open is refused, and while open nothing is
-- listed, advertised, invited or whispered by itself (a ride already going on finishes).
function DR.CrewShort()
	if not DR.on or DR.Mode() ~= "sell" then return false end
	return DR.CrewHere() < DR.CREW_NEED
end
local autoSeen = nil

-- "crew" (the crew is not complete: always, whatever the setting), "flight", "instance", "away" or nil (not paused,
-- or "Pause driving when I am away, in an instance or on a flight" is off)
function DR.AutoPauseReason()
	if not DR.on then return nil end
	if DR.CrewStops() then return "crew" end
	if DR.opts().autoPause == false then return nil end
	if type(UnitOnTaxi) == "function" then
		local ok, v = pcall(UnitOnTaxi, "player")
		if ok and W.Plain(v) == true then return "flight" end
	end
	if W.InInstance and W.InInstance() then return "instance" end
	if type(UnitIsAFK) == "function" then
		local ok, v = pcall(UnitIsAFK, "player")
		if ok and W.Plain(v) == true then return "away" end
	end
	return nil
end

-- The one plain line for the Drive screen while paused this way; nil when not paused or not open
function DR.AutoPauseLine()
	local why = DR.AutoPauseReason()
	if not why or not DR.IsOpen() then return nil end
	return AUTO_LINES[why]
end

-- The reason changed (an event or the queue timer): screens redraw, and on the way back waiting riders go on
function DR.AutoPauseCheck()
	local why = DR.AutoPauseReason()
	-- (2.5.1) parked with the clickers offline counts as a change too: the screens redraw when they log in or out
	local seen = why or (DR.CrewParked() and "parked") or nil
	if seen == autoSeen then return end
	autoSeen = seen
	W.Fire("SETTINGS", "paused")
	DR.Changed()
	if not why and DR.PumpInvites then DR.PumpInvites() end
end

-- (no listener for PLAYER_CONTROL_LOST or _GAINED: a flight is seen on the queue timer, one second at most; Core.FlightTimes
-- keeps those two events unregistered for a player who never flies)
for _, ev in ipairs({ "PLAYER_FLAGS_CHANGED", "PLAYER_ENTERING_WORLD" }) do
	W.On(ev, function() if DR.on then DR.AutoPauseCheck() end end)
end
-- (2.4.8) the crew joins or leaves: looked at once the roster is read (Drive.Queue's own handler fills DR.units)
W.On("GROUP_ROSTER_UPDATE", function()
	if DR.on then W.After(0.1, function() if DR.on then DR.AutoPauseCheck() end end) end
end)
W.Listen("DRIVE_CREW", function()
	if DR.on then DR.AutoPauseCheck() end
end)

-- Open (GO ONLINE) or close; in raid mode Start / Stop raid summons. Returns ok, why ("rr",
-- "provider", "class", "summoner": a non-Warlock runner with nobody to cast, "lead": raid
-- summons without lead or assist, "crew": fewer than 3 of the crew in the group, DR.CREW_LINE).
-- (2.5.3) waitCrew: the Clickers tab's "I need clickers" click opens a short crew too; it is paused for the crew
-- (DR.AutoPauseReason "crew": not listed, nothing invited or whispered) until 2 clickers are in the group.
function DR.SetOpen(on, waitCrew)
	on = on and true or false
	if on then
		local lock = DR.Lock()
		if lock then return false, lock end
		if not DR.on then return false, "rr" end
		if DR.Role() ~= "driver" then return false, "class" end
	end
	if DR.Mode() == "raid" then return DR.SetRaidRun(on) end
	if on and not DR.IsWarlock() and #DR.Summoners() == 0 then return false, "summoner" end
	-- (2.4.8) the runner opens only with the crew in the group; a crew member follows the captain as before
	if on and DR.IsCaptain() then
		if DR.SyncRoster then DR.SyncRoster() end
		if DR.CrewStops() and not waitCrew then return false, "crew", DR.CrewRefusalButtons() end
	end
	local ch = DR.char()
	if ch.price < (W.MIN_PRICE or 5000) then ch.price = W.MIN_PRICE or 5000 end
	local was = ch.drive == true
	ch.drive = on
	if not on then
		DR.adReminded, DR.adDue = nil, nil -- a later shift gets its own reminder
		ch.lastRide = nil
	end
	if DR.SyncRoster then DR.SyncRoster() end
	-- Close/Open: riders for a place we no longer serve go now (Drive.Queue)
	if DR.PlaceSweep then DR.PlaceSweep(true) end
	DR.SendConfig()
	if was ~= on then W.Fire("SETTINGS", "drive") end
	if on and DR.PumpInvites then
		-- (AUD-66) riders who queued over QUEUE_TTL ago expire first: no invite out of the blue on reopen
		local now = GetTime()
		for _, c in pairs(DR.customers) do
			if c.state == "queued" and now - (c.at or now) > DR.QUEUE_TTL then DR.Remove(c, "expired") end
		end
		DR.PumpInvites()
	end
	DR.Changed()
	return true
end

-- Pause: no new invites in any crew window; the rides going on carry on.
-- Returns true, or false and "helper": a crew helper's window never pauses (
-- review #17: the Warlocks would stay open while the helper's screen said Paused).
function DR.SetPaused(on)
	if DR.Role() == "helper" then return false, "helper" end
	local ch = DR.char()
	local was = ch.paused
	ch.paused = on and true or false
	DR.Send("PAU", ch.paused and 1 or 0)
	-- (review 2.2 #9: a paused raid says so in HI - no "Request a summon" for the group)
	if was ~= ch.paused and DR.Mode() == "raid" and W.InGroup() then DR.Hello() end
	if not ch.paused then
		DR.driverActAt = GetTime() -- Resume is the driver's action: the away clock starts again (AU24-02)
		for _, c in pairs(DR.customers) do c.awayAt = nil end
		if DR.PumpInvites then DR.PumpInvites() end
	end
	W.Fire("SETTINGS", "paused")
	DR.Changed()
	return true
end

local LAST_RIDE_TTL = 7200 -- 2 hours
local closingLastRide = false

local function nowWall()
	return (type(time) == "function" and time()) or 0
end

-- Unfinished riders listed (every state except lead, done and paid).
function DR.UnfinishedCount()
	local n = 0
	for _, c in pairs(type(DR.customers) == "table" and DR.customers or {}) do
		if type(c) == "table" and c.state ~= "lead" and c.state ~= "done" and c.state ~= "paid" then
			n = n + 1
		end
	end
	return n
end

-- Last ride: take no new riders, finish the ones we have, then close.
function DR.LastRide()
	if not DR.on or not DR.Selling() then return false end
	local ch = DR.char()
	local lr = ch and ch.lastRide
	if type(lr) ~= "table" then return false end
	local at = tonumber(lr.at)
	if not at or (nowWall() - at) > LAST_RIDE_TTL then
		ch.lastRide = nil
		return false
	end
	return true
end

function DR.CheckLastRide()
	if closingLastRide or not DR.LastRide() then return false end
	if DR.UnfinishedCount() > 0 then return false end
	closingLastRide = true
	local ch = DR.char()
	if ch then ch.lastRide = nil end
	if W.Driver and type(W.Driver.SetOnline) == "function" then
		local ok, err = pcall(W.Driver.SetOnline, false, nil, true)
		if not ok and W.Error then W.Error("lastRide SetOnline", err) end
	else
		DR.SetOpen(false)
	end
	closingLastRide = false
	return true
end

function DR.SetLastRide(on)
	on = on and true or false
	local ch = DR.char()
	if on then
		if not DR.Selling() then return false end
		ch.lastRide = { at = nowWall() }
		if DR.CheckLastRide() then return true end
	else
		ch.lastRide = nil
	end
	if DR.NetCheck then DR.NetCheck() end
	W.Fire("SETTINGS", "lastRide")
	DR.Changed()
	return true
end

W.Listen("DRIVE_STATE", function() if DR.LastRide() then DR.CheckLastRide() end end)
W.Listen("DRIVE_REMOVED", function() if DR.LastRide() then DR.CheckLastRide() end end)

-- The price (copper), clamped to Wuber's lowest fare. Returns the price, and true when clamped.
function DR.SetPrice(copper)
	copper = tonumber(copper)
	if not copper or copper ~= copper then return DR.char().price, false end
	copper = math.floor(copper + 0.5)
	local min = W.MIN_PRICE or 5000
	local clamped = copper < min
	if clamped then copper = min end
	copper = math.min(99999999, copper)
	DR.char().price = copper
	DR.SendConfig()
	W.Fire("SETTINGS", "price")
	DR.Changed()
	return copper, clamped
end

-- The place: "" = where I stand. `words`: the "Also called" names (comma separated), or nil.
function DR.SetDest(text, words)
	local ch = DR.char()
	ch.dest = W.Clean(text or "", 32)
	if words ~= nil then ch.destWords = W.Clean(words, 120) end
	if DR.PlaceSweep then DR.PlaceSweep(true) end -- a new place: riders for the old one go
	DR.SendConfig()
	W.Fire("SETTINGS", "dest")
	DR.Changed()
	return ch.dest
end

-- The service name riders see. Refused with the spam reason ("word", "digits", ...).
function DR.SetService(text)
	text = W.Clean(plain(text) or "", 96)
	local ch = DR.char()
	if text == "" then
		ch.service = ""
	else
		local why = W.SpamReason(text)
		if why then return false, why end
		local name = W.CleanService(text, W.myName)
		ch.service = name
	end
	DR.SendService()
	W.Fire("SETTINGS", "service")
	DR.Changed()
	return true
end

function DR.SetCaster(name)
	DR.char().caster = W.Clean(name or "", 48)
	DR.SendService()
	W.Fire("SETTINGS", "caster")
	DR.Changed()
end

---------------------------------------------------------------------------
-- The chosen summoners: W.Char().summoners, full names in cast order
---------------------------------------------------------------------------

-- A full name for a key (me, a peer, a crew member, a group member), or nil.
function DR.NameOf(k)
	if not k then return nil end
	if k == myKey() then return W.myName or W.Me() end
	local peer = DR.peers[k]
	if peer and peer.name then return peer.name end
	local m = DR.CrewEntry(k)
	if m then return m.name end
	local app = DR.apps[k]
	if app and app.name then return app.name end
	local unit = DR.units[k]
	return unit and W.UnitName(unit) or nil
end

-- Whether a key may summon for this crew: me as a Warlock, or a crew Warlock (with or
-- without Wuber).
local function lockKey(k)
	if k == myKey() then return DR.IsWarlock() end
	local m = DR.CrewEntry(k)
	if m then return m.role == "lock" end
	local cap = DR.char().captain
	return cap ~= "" and W.Key(cap) == k and DR.peers[k] ~= nil and DR.peers[k].role == "L"
end

-- The summoners' keys in cast order (empty: 2.0's rule, the runner casts then the crew).
function DR.Summoners()
	local ch = DR.char()
	local names = ch.captain == "" and ch.summoners or (DR.crewSummoners or {})
	local out, seen = {}, {}
	for _, n in ipairs(names) do
		local k = W.Key(n)
		if k and not seen[k] and lockKey(k) then
			seen[k] = true
			out[#out + 1] = k
		end
	end
	return out
end

-- The runner picks who summons (keys or names, in order). Marks this character a runner.
function DR.SetSummoners(list)
	local ch = DR.char()
	if ch.captain ~= "" then return false end
	local names, seen = {}, {}
	for _, v in ipairs(type(list) == "table" and list or {}) do
		local k = W.Key(v)
		if k and not seen[k] and #names < 8 then
			seen[k] = true
			names[#names + 1] = W.Clean(DR.NameOf(k) or v, 48)
		end
	end
	ch.summoners = names
	ch.runner = true
	DR.SendService()
	W.Fire("DRIVE_CREW")
	W.Fire("SETTINGS", "summoners")
	DR.Changed()
	return true
end

-- One more summoner at the end of the list (a raid pick, a plain Warlock added).
function DR.AddSummoner(name)
	local ch = DR.char()
	local k = W.Key(name)
	if not k or ch.captain ~= "" then return false end
	local list = {}
	for _, n in ipairs(ch.summoners) do
		if W.Key(n) == k then return true end
		list[#list + 1] = n
	end
	list[#list + 1] = name
	return DR.SetSummoners(list)
end

function DR.RemoveSummoner(name)
	local ch = DR.char()
	local k = W.Key(name)
	if not k or ch.captain ~= "" then return false end
	local list = {}
	for _, n in ipairs(ch.summoners) do
		if W.Key(n) ~= k then list[#list + 1] = n end
	end
	if #list == #ch.summoners then return false end
	ch.summoners = list
	DR.SendService()
	W.Fire("DRIVE_CREW")
	DR.Changed()
	return true
end

local SHARED_CFG = { kickAfter = true, whisperMode = true, maxGroup = true, raidsum = true, raidclick = true, showPass = true,
	clickersOffline = true, crewOnCall = true }

-- One habit (W.db.drive.opts[key]), cleaned; the shared ones go to the crew.
function DR.SetOpt(key, value)
	local clean = DR.CleanOpt(key, value)
	if clean == nil then return nil end
	o()[key] = clean
	if SHARED_CFG[key] then DR.SendConfig() end
	if key == "keywords" then DR.SendService() end
	if key == "autoInvite" or key == "maxGroup" or key == "oneAtATime" then
		if DR.PumpInvites then DR.PumpInvites() end
	end
	if key == "ritual" then DR.lastCd = nil end
	if key == "clickersOffline" or key == "crewOnCall" then DR.AutoPauseCheck() end -- (2.5.1/2.6.2) the crew pause lifts or comes back at once
	W.Fire("SETTINGS", "drive." .. key)
	DR.Changed()
	return clean
end

---------------------------------------------------------------------------
-- Who casts
---------------------------------------------------------------------------

local function peerIsLock(key)
	local peer = DR.peers[key]
	if peer and peer.role then return peer.role == "L" end
	local m = DR.CrewEntry(key)
	return m ~= nil and m.role == "lock"
end

-- At a station's place (nil: anywhere), for the cast order.
local function atPlace(key, place)
	if not place or not DR.PlaceOf then return true end
	local p = DR.PlaceOf(key)
	return p == nil or W.SamePlace(p, place)
end

-- The crew Warlocks in casting order: the chosen summoners in their order; else the
-- main caster first, then the others by name. `place`: only those standing there (stations).
function DR.CastOrder(place)
	local keys = {}
	local chosen = DR.Summoners()
	if #chosen > 0 then
		for _, k in ipairs(chosen) do
			if (k == myKey() or (DR.units[k] and (DR.TrustKey(k) or not DR.SummonerHasApp(k)))) and atPlace(k, place) then
				keys[#keys + 1] = k
			end
		end
		return keys
	end
	if DR.IsWarlock() and atPlace(myKey(), place) then keys[1] = myKey() end
	for key in pairs(DR.peers) do
		if DR.TrustKey(key) and DR.units[key] and peerIsLock(key) and atPlace(key, place) then keys[#keys + 1] = key end
	end
	if #keys > 1 then
		table.sort(keys)
		local main = DR.MainCaster()
		if main then
			for i = 2, #keys do
				if keys[i] == main then
					for j = i, 2, -1 do keys[j] = keys[j - 1] end
					keys[1] = main
					break
				end
			end
		end
	end
	return keys
end

-- The key of the main caster, or nil when anyone may cast. W.Char().caster: "" = me (the
-- default), "-" = whoever clicks, else a crew Warlock's full name.
function DR.MainCaster()
	local cv = DR.char().caster or ""
	if cv == "-" then return nil end -- whoever clicks
	local chosen = DR.Summoners()
	if #chosen > 0 then return chosen[1] end
	if cv == "" then return DR.IsWarlock() and myKey() or nil end -- "" = me
	local want = W.Key(cv)
	if not want then return nil end
	if want == myKey() or (myKey() or ""):match("^(%S+)") == want then return myKey() end
	for key in pairs(DR.peers) do
		if key == want or key:match("^(%S+)") == want then return key end
	end
	return want -- named, but not in this group now
end

-- Whether a crew Warlock (or this window) can summon now, and why not.
function DR.CanCast(key)
	local opts, now = o(), GetTime()
	if key == myKey() then
		if not DR.IsWarlock() then return false, W.L["is not a Warlock"] end
		local _, known, early = DR.Ritual()
		if not known and not early then return false, W.L["does not know the summoning spell"] end -- (early: the spellbook may not be loaded yet)
		local shards = DR.Shards()
		if opts.needShards and shards == 0 then return false, W.L["has no Soul Shards"] end
		if DR.RitualCooldown() > 0 then return false, W.L["summon on cooldown"] end
		return true
	end
	if DR.units[key] and not DR.SummonerHasApp(key) then
		-- a summoner without Wuber: we can't see shards or cooldown; in the group is enough
		local m = DR.CrewEntry(key)
		if m and m.role == "lock" then return true end
	end
	local peer = DR.peers[key]
	if not peer or not DR.units[key] then return false, W.L["not in the group"] end
	if not peerIsLock(key) then return false, W.L["is not a Warlock"] end
	if now - (peer.at or 0) > 45 then return false, W.L["its window is silent"] end
	if opts.needShards and peer.shards == 0 then return false, W.L["has no Soul Shards"] end
	if (peer.cdUntil or 0) > now then return false, W.L["summon on cooldown"] end
	return true
end

-- Whose turn it is in a cast order: the first who can, else the first.
local function turnIn(order)
	for _, key in ipairs(order) do
		if DR.CanCast(key) then return key end
	end
	return order[1]
end

-- The station place this window plans for (several stations: where I stand), or nil.
local function myPlace()
	if DR.MultiStation and DR.MultiStation() and DR.MyStation then return (DR.MyStation()) end
	return nil
end

-- Whether this window casts the next summon, and if not, whose turn it is. With several
-- stations, the turn goes round the summoners where this window stands.
function DR.MayCast()
	local place = myPlace()
	if not DR.IsWarlock() then
		return false, turnIn(DR.CastOrder(place))
	end
	local order = DR.CastOrder(place)
	if not DR.MainCaster() then
		-- whoever clicks first: only among the ticked summoners, when some are ticked and here
		if #DR.Summoners() == 0 or #order == 0 then return true, myKey() end
		for _, key in ipairs(order) do
			if key == myKey() then return true, myKey() end
		end
		return false, turnIn(order)
	end
	for _, key in ipairs(order) do
		if DR.CanCast(key) then return key == myKey(), key end
	end
	-- nobody can: this window may try (the game says why not), if it is one of the summoners
	for _, key in ipairs(order) do
		if key == myKey() then return true, myKey() end
	end
	if #order == 0 then return true, myKey() end
	return false, order[1]
end

-- The summoner (key) the queue expects to cast for this rider: who did, else the turn at
-- their station.
function DR.NextCaster(name)
	local c = name and DR.Find(name)
	if c and c.caster and DR.Rank(c.state) >= DR.Rank("summoning") then return c.caster end
	local place = c and c.station
	if place and not (DR.MultiStation and DR.MultiStation()) then place = nil end
	local turn = turnIn(DR.CastOrder(place))
	if turn then return turn end
	if DR.IsWarlock() then return myKey() end
	return DR.MainCaster()
end

-- Who the rider pays: the summoner who cast them, else the one expected to. A
-- key; the runner's when nobody summons.
function DR.Payee(name)
	local c = name and DR.Find(name)
	if c and c.caster then return c.caster end
	return DR.NextCaster(name) or DR.CaptainKey()
end

-- Whether the payee runs Wuber (a trade with a summoner without it can't be seen).
function DR.PayeeHasApp(name) return DR.SummonerHasApp(DR.Payee(name)) end

-- A short name for a key.
function DR.WhoIs(key)
	if key == myKey() then return W.Short(W.myName or "you") end
	local peer = key and DR.peers[key]
	if peer then return W.Short(peer.name) end
	local m = DR.CrewEntry(key)
	if m then return W.Short(m.name) end
	return key and (key:gsub("^%l", string.upper):match("^(%S+)")) or "?"
end

---------------------------------------------------------------------------
-- Soul Shards
---------------------------------------------------------------------------

-- The crew's shards: total, and a line ("Anita 5   Farra 8   Hayley 7").
function DR.TeamShards()
	local total, parts = 0, {}
	if DR.IsWarlock() then
		local mine = DR.Shards()
		if mine then total = total + mine end
		parts[#parts + 1] = DR.WhoIs(myKey()) .. " " .. tostring(mine or "?")
	end
	local peers = {}
	for key, peer in pairs(DR.peers) do
		if peerIsLock(key) then peers[#peers + 1] = { key = key, peer = peer } end
	end
	table.sort(peers, function(a, b) return a.key < b.key end)
	for _, x in ipairs(peers) do
		local s = x.peer.shards or -1
		if s >= 0 then total = total + s end
		parts[#parts + 1] = W.Short(x.peer.name) .. " " .. (s >= 0 and s or "?")
	end
	return total, table.concat(parts, "   ")
end

local lastShards, warnedAt
function DR.ShardsChanged()
	if not DR.IsWarlock() then return end
	local n = DR.Shards()
	if n == nil then return end
	if lastShards ~= nil and n ~= lastShards and W.InGroup() then DR.Hello() end
	local was = lastShards
	lastShards = n
	-- back above the low line: the next fall warns again, even if the rise was one shard
	if n > (tonumber(o().lowShards) or 0) then warnedAt = nil end
	if not (DR.IsOpen() and was and n < was) then return end
	local low = tonumber(o().lowShards) or 0
	if low > 0 and n <= low and warnedAt ~= n then
		warnedAt = n
		local main = DR.MainCaster()
		local more = (main and main ~= myKey()) and "" or (" " .. W.L["Drain Soul a mob as it dies to make more."])
		DR.Alert(W.Plural(n, "%d Soul Shard left.", "%d Soul Shards left.") .. more, "shards")
	end
end
W.On("BAG_UPDATE_DELAYED", function() if DR.on then DR.ShardsChanged() end end)

---------------------------------------------------------------------------
-- Adverts: which channel, and when
---------------------------------------------------------------------------

-- "2. Trade - City" -> "trade"; "Trade (Services) - City" -> "services".
local function base(name)
	if W.ChannelBase then return W.ChannelBase(name) end
	local n = str(name)
	if not n then return nil end
	n = n:lower():gsub("^%d+%.%s*", "")
	if n:find("^trade %(services%)") then return "services" end
	return n:match("^(%a+)")
end

-- The channels this character is in and may post to: { { index, name, base } }.
local function joined()
	local out = {}
	if type(GetChannelList) ~= "function" then return out end
	local list = { pcall(GetChannelList) }
	if not list[1] then return out end
	for i = 2, #list, 3 do
		local id, name, off = num(list[i]), str(list[i + 1]), plain(list[i + 2])
		if id and name and off ~= true then
			out[#out + 1] = { index = id, name = name, base = base(name) or name:lower() }
		end
	end
	return out
end

-- Where adverts go, in opts.adChannels order (names or numbers), joined ones only.
function DR.AdTargets()
	local out, seen = {}, {}
	local chans = joined()
	local capital
	for entry in tostring(o().adChannels or ""):gmatch("[^,]+") do
		entry = entry:gsub("^%s+", ""):gsub("%s+$", "")
		local n = tonumber(entry:match("^/?(%d+)$") or "")
		for _, c in ipairs(chans) do
			local hit
			if n then
				hit = c.index == n
			elseif entry ~= "" then
				local want = entry:lower():gsub("%s+", "")
				hit = c.base == want or c.name:lower():gsub("%s+", ""):find(want, 1, true) ~= nil
			end
			if hit and c.base == "services" then
				if capital == nil then
					local ok, _, place = pcall(W.DestHere)
					capital = ok and type(place) == "table" and place.kind == "city"
				end
				hit = capital
			end
			if hit and not seen[c.index] then
				seen[c.index] = true
				out[#out + 1] = c
			end
		end
	end
	return out
end

-- The channel the next Advertise click posts to: the one posted to longest ago.
function DR.NextAd()
	local best, bestAt
	for _, t in ipairs(DR.AdTargets()) do
		local at = DR.adPosted[t.base] or -1e9
		if not bestAt or at < bestAt then best, bestAt = t, at end
	end
	if not best then return nil end
	return { index = best.index, name = best.name, base = best.base }
end

function DR.MarkAdvert(channelName)
	local b = base(channelName) or (type(channelName) == "string" and channelName:lower()) or nil
	if b then DR.adPosted[b] = GetTime() end
	DR.adReminded = nil
	DR.Changed()
end

-- Wuber's ADVERT "posted" (Net) is a post too.
W.Listen("ADVERT", function(what, channel)
	if what ~= "posted" then return end
	local name = channel
	if type(channel) == "number" then
		for _, c in ipairs(joined()) do if c.index == channel then name = c.name end end
	end
	if type(name) == "string" then DR.MarkAdvert(name) else DR.adReminded = nil end
end)

-- An advert is due: open and not paused, the leader's window, adEvery set, the network's
-- 15-minute gap over, and a channel not posted to for adEvery minutes. Never in raid mode.
function DR.AdvertDue()
	local every = (tonumber(o().adEvery) or 0) * 60
	if every <= 0 or not DR.Selling() or DR.IsPaused() or not DR.IsLeader() or DR.Role() ~= "driver" then return false end
	if DR.CrewStops() then return false end -- (2.4.8) the crew is not complete: not listed anywhere
	if W.AdvertWait and W.AdvertWait() > 0 then return false end
	local now = GetTime()
	for _, t in ipairs(DR.AdTargets()) do
		if now - (DR.adPosted[t.base] or -1e9) >= every then return true end
	end
	return false
end

-- The driver's advert line: their own "advert" message when they wrote one, else Wuber's
-- line (W.AdvertText: the place, the fare, and where riders get Wuber; review
-- #13). "" when neither can be made.
function DR.AdvertText()
	local own = DR.db and type(DR.db.templates) == "table" and DR.db.templates.advert
	if (type(own) ~= "string" or own == "") and W.AdvertText then
		local dest = DR.Dest and DR.Dest() or ""
		if dest == "" and W.DestHere then dest = W.DestHere() end
		local ok, text = pcall(W.AdvertText, dest, DR.char().price)
		if ok and type(text) == "string" and text ~= "" then return text end
	end
	if DR.Text then
		local ok, text = pcall(DR.Text, "advert")
		if ok and type(text) == "string" then return text end
	end
	return ""
end

-- (3045 answer 4) Wuber's own advert line as the driver would see it in the editor: the line
-- DR.AdvertText posts when no own words are saved, without the [Wuber] tag Wuber adds in front. "" when none.
function DR.DefaultAdvertLine()
	if not W.AdvertText then return "" end
	local dest = DR.Dest and DR.Dest() or ""
	if dest == "" and W.DestHere then dest = W.DestHere() end
	local ok, text = pcall(W.AdvertText, dest, DR.char().price)
	if not ok or type(text) ~= "string" then return "" end
	local tag = W.ADVERT_TAG or "[Wuber]"
	if text:sub(1, #tag) == tag then text = text:sub(#tag + 1):gsub("^%s+", "") end
	return text
end

function DR.CheckAdvert()
	local due = DR.AdvertDue()
	DR.adDue = due or nil
	if due and not DR.adReminded then
		DR.adReminded = true
		local t = DR.NextAd()
		if t then DR.Alert(W.Lf("Time to advertise in %s: tap Advertise.", t.name), "advert")
		else DR.Alert(W.L["Time to advertise: tap Advertise."], "advert") end
	end
	if not due then DR.adReminded = nil end
end

-- for other modules (REFACTOR-MAP section 2): set at the end, when every local holds its final value
Mod.myKey = myKey
Mod.o = o
