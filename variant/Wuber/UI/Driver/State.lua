-- Module: UI.Driver.State
-- Purpose: Drive tab kit and state: layout constants, helpers (D.kit), engine read-outs, D.Role/Mode,
--   going online and pausing (D.SetOnline, D.SetPaused), advert hooks for the secure overlays
--   (D.AdvertPlan/Target/Clicked/Why, D.PaintAdvert).
-- API: W.Drive, W.Driver, D.screens, D.kit, D.FOLD, D.wide, D.Wide, D.CrewCount, D.Fix, D.Today,
--   D.Stations, D.StationReady, D.PayeeName, D.Role, D.Mode, D.OPEN_WHY, D.ShiftEnded, D.SetOnline,
--   (D.SetOnline(false) asks "N riders are still with you. Close anyway?" when riders are listed),
--   D.CanPause, D.SetPaused, D.AdvertPlan, D.AdvertWhy, D.AdvertTarget, D.AdvertClicked, D.PaintAdvert,
--   D.CrewShards, D.ShiftMinutes, D.SetShiftMinutes, D.CycleShiftMinutes, D.ShiftTimerText, D.CheckShiftTimer,
--   D.RidersHelpedText
-- Internals: Char, Crew, Dest, FOOT_H, HERO_H, IsOpen, IsPaused, IsWarlock, List, MAX_ROWS, N, PAD,
--   PILL_H, Price, Provider, QROW_GAP, QROW_H, Queue, ROW_GAP, ROW_H, RaidMode, S, SLOT_H, SLOT_W,
--   STRIP_H, TOP_FIXED, advertOn, call, dr, inCombat, money, now, safeScript, setShown, short,
--   toast
-- Uses: (none)
-- Later: (none)
-- Events: listens Listen DRIVE_MODE (2.3: fires PAGE); fires SETTINGS, PAGE; the built tab `ui` (old line 52) is owned by UI.Driver.Console;
--   read here as D.ui
-- Standalone: no
-- Test: tests/ui/driver/state_test.lua
-- From: Driver.lua 1-437 (Wuber 2.2.1)
--
-- Wuber: the Drive tab, the driver console (2.0). The engine (W.Drive, Drive_*.lua) does the
-- work: it invites, whispers, summons, reads trades and thanks. This tab only shows it and
-- gives the driver a few clear controls, phone style:
--
--   status line        Open / Paused / Closed / In combat, "50s to Undercity" (tap: the price
--                      and place sheet), today's rides and gold
--   the big button     WuberDriveButton (Drive_Button.lua) docks over the slot here; its title
--                      always says what its next click does. A Skip pill sits beside it.
--   control row        Open / Close (the secure WuberGoButton lies over it when going online
--                      also posts the advert), Pause / Resume, Advertise (WuberAdvertButton)
--   Ready to drive     only while something needs fixing, each with one fix pill
--   the queue          rows of riders (click, ctrl, right, shift-right, hold or "..." menu)
--   the crew strip     one chip per crew member in the group
--   Your business      at the end of the scrolling page: Crew · Messages · Blocked (N) · Earnings · Customers
--
-- The other screens (wizard, crew, messages, blocked, earnings, the sheets, the row menu, the
-- mini console and the retire card) are UI_Drive.lua's; they register in D.screens.
-- Reads DR.* only from events, timers and clicks, always nil-guarded: any engine file may be
-- a stub. Nothing here is secure; nothing here scales text.
--
-- W.Driver.Build(parent), .Refresh(), .Toggle(), .SetOnline(on), and the advert hooks UI.lua's
-- secure overlays call: .AdvertPlan(), .AdvertTarget(which), .AdvertClicked(which, plan),
-- .AdvertWhy(why, wait), .PaintAdvert(v, online).

local _, W = ...
local Mod = W.Module("UI.Driver.State", {})
local T = W.Theme
local A = T.Animate
local Try = T.Try

W.Drive = W.Drive or {}
local DR = W.Drive

local D = W.Driver or {}
W.Driver = D
D.screens = D.screens or {}  -- UI_Drive.lua: name -> builder(parent) -> { frame, update, enter }
D.kit = D.kit or {}
-- (2.3) the driver pages that unfold: page -> { build = fn(holder), layout = fn(unfolded,
-- holder) }, filled by UI.Driver.Console (console), Raid (raid), Earnings (earnings) and Messages
-- (messages); UI.Driver.Console registers them with UI.Fold when the Drive tab is built
D.FOLD = D.FOLD or {}
D.wide = D.wide or {} -- page -> true while its layout is the unfolded one

local PAD = 10
-- (round 7, the author's pick "06 v2") one status strip, the hero card (its top band holds Skip, the
-- big button docks over the slot under it), three quiet pills, calm one-line queue rows
local SLOT_W = 340
local STRIP_H = 34
local HERO_H, BAND_H = 146, 34
local SLOT_H = HERO_H - BAND_H
local PILL_H = 40
local ROW_H, ROW_GAP = 44, 6 -- the mini console's rows
local QROW_H, QROW_GAP = 52, 8 -- the console's
local MAX_ROWS = 8
local TOP_FIXED = STRIP_H + 10 + HERO_H + 12 + PILL_H + 12 -- the strip, the hero card and the pills
local FOOT_H = 42 -- the console has no footer bar any more (its list is at the page's end); the name stays exported


---------------------------------------------------------------------------
-- Small helpers
---------------------------------------------------------------------------

local function S(v) return W.Str(v) end
local function N(v) return W.Num(v) end

local function call(fn, ...)
	if type(fn) ~= "function" then return nil end
	local ok, a, b, c, d = pcall(fn, ...)
	if not ok then
		W.Error("drive ui", a)
		return nil
	end
	return a, b, c, d
end

-- DR[name](...) if the engine has it (any Drive file may still be a stub)
local function dr(name, ...) return call(DR[name], ...) end

local function now() return N(call(GetTime)) or 0 end
local function nowWall() return N(call(time)) or 0 end
local function inCombat() return call(W.InCombat) == true end
local function setShown(f, on) if on then f:Show() else f:Hide() end end
local function money(c) return W.Money(N(c) or 0) end
local function short(n) return W.Short(S(n) or "?") end
local function safeScript(frame, script, fn)
	frame:SetScript(script, function(...)
		local ok, err = pcall(fn, ...)
		if not ok then W.Error("drive " .. script, err) end
	end)
end

local function toast(text, kind, onClick, direct, button)
	if W.UI and type(W.UI.Toast) == "function" then call(W.UI.Toast, text, kind, onClick, direct, button) end
end

local function Char()
	if not W.myKey or type(W.Char) ~= "function" then return nil end
	local ok, c = pcall(W.Char)
	if ok and type(c) == "table" then return c end
	return nil
end

local function IsWarlock()
	if type(W.IsWarlock) == "function" then return call(W.IsWarlock) == true end
	local ok, _, class = pcall(UnitClass, "player")
	return ok and S(class) == "WARLOCK"
end

-- an external provider's name (a third-party addon, or the old 1.x summoning addon), else nil
local function Provider()
	local p = W.provider
	if p == nil or p == false then return nil end
	if type(p) == "table" then return S(p.name) or W.L["another addon"] end
	return W.L["another addon"]
end

local function Price()
	local c = Char()
	local p = c and N(c.price)
	local floor = W.MIN_PRICE or 5000
	if not p or p < floor then return floor end
	return math.floor(p + 0.5)
end

local function Dest()
	local d = S(dr("Dest"))
	if d and d ~= "" then return d end
	if type(W.DestHere) == "function" then
		local ok, name = pcall(W.DestHere)
		if ok then
			if type(name) == "table" then return S(name.name) or "here" end
			return S(name) or "here"
		end
	end
	return "here"
end

local function IsOpen() return dr("IsOpen") == true end
local function IsPaused() return dr("IsPaused") == true end
-- raid summon mode: free summons for your own raid; "sell" otherwise
local function RaidMode() return dr("Mode") == "raid" end

-- a list from the engine (nil or a stub: empty)
local function List(name, ...)
	local l = dr(name, ...)
	return type(l) == "table" and l or {}
end

-- the customers, as the engine sorts them
local function Queue()
	local list = dr("Sorted")
	if type(list) ~= "table" then return {} end
	return list
end

local function Crew()
	local list = dr("Crew")
	if type(list) ~= "table" then return {} end
	return list
end

-- (round 13, I10) the crew header's count: the sum its chips show (Warlocks with Wuber and a known
-- count; DR.TeamShards counts every Warlock heard, here or not). nil when none is known.
function D.CrewShards(list)
	local total
	for _, m in ipairs(type(list) == "table" and list or {}) do
		local sh = type(m) == "table" and m.role == "lock" and m.app ~= false and N(m.shards) or nil
		if sh and sh >= 0 then total = (total or 0) + math.floor(sh) end
	end
	return total
end

-- the crew without me (DR.Crew() lists me first)
function D.CrewCount()
	local n = 0
	for _, m in ipairs(Crew()) do
		if type(m) == "table" and not m.me and m.key ~= W.myKey then n = n + 1 end
	end
	return n
end

-- a Readiness fix as { label, run } (named or listed)
function D.Fix(fix)
	if type(fix) ~= "table" then return nil end
	local label = S(fix.label) or S(fix[1])
	local run = fix.run or fix[2]
	if not label or type(run) ~= "function" then return nil end
	return { label = label, run = run, tip = S(fix.tip) }
end

-- seconds since local midnight -> the start of today (time()); nil if the clock can't say
local function TodayStart()
	local t = N(call(time))
	if not t then return nil end
	local ok, d = pcall(date, "*t", t)
	if not ok or type(d) ~= "table" then return t - (t % 86400) end
	return t - ((N(d.hour) or 0) * 3600 + (N(d.min) or 0) * 60 + (N(d.sec) or 0))
end

-- today's rides and gold (the log when Drive_Log has it, else this session's count)
function D.Today()
	local since = TodayStart()
	local tot = since and dr("LogTotals", since, "me")
	if type(tot) == "table" then return N(tot.rides) or 0, N(tot.copper) or 0 end
	local s = type(DR.session) == "table" and DR.session or {}
	return N(s.rides) or 0, N(s.copper) or 0
end

-- (2.3) is this page drawn unfolded now (its layout said so, and the window is wide)?
function D.Wide(page)
	if D.wide[page] ~= true then return false end
	local F = W.UI and W.UI.Fold
	return type(F) == "table" and type(F.IsUnfolded) == "function" and call(F.IsUnfolded) == true
end

-- (2.3) selling or raid summons: the console's page is "console" or "raid"
W.Listen("DRIVE_MODE", function() W.Fire("PAGE") end)

D.kit.call, D.kit.dr, D.kit.now, D.kit.money, D.kit.short, D.kit.toast = call, dr, now, money, short, toast
D.kit.Char, D.kit.IsWarlock, D.kit.Provider, D.kit.Price, D.kit.Dest = Char, IsWarlock, Provider, Price, Dest
D.kit.safeScript, D.kit.inCombat = safeScript, inCombat
D.kit.RaidMode, D.kit.List = RaidMode, List

-- (w4) A translated word wider than its pill: the label takes a smaller inset and the pill grows to maxW at most. On an English
-- client, or for a word that already fits, nothing moves (the English pill is exactly as it was).
function D.RoomyPill(p, maxW, inset)
	local loc = W.Locale
	local fs = type(p) == "table" and p.label
	if not (loc and loc.Active and loc.Active()) or not fs or not fs.wuberBase or T.poppins == false then return end
	local w, h = N(p:GetWidth()) or 0, N(p:GetHeight()) or 0
	local need = math.ceil(T.MeasureText(fs.wuberText or "", fs.wuberBase, fs.wuberWeight) * 1.06) + 1
	if need <= w - h then return end
	local nw = math.min(maxW or w, math.max(w, need + 2 * inset))
	if nw ~= w then p:SetWidth(nw) end
	fs:ClearAllPoints()
	fs:SetPoint("LEFT", p, "LEFT", inset, 0)
	fs:SetPoint("RIGHT", p, "RIGHT", -inset, 0)
	fs.wuberRoom = nw - 2 * inset
	T.Fit(fs)
end

-- The stations: places where a crew summoner stands. 2+ = several stations.
function D.Stations()
	local out = {}
	for _, st in ipairs(List("Stations")) do
		if type(st) == "table" and S(st.place) then out[#out + 1] = st end
	end
	return out
end

-- a station is ready with a summoner and two others there
function D.StationReady(st)
	if type(st) ~= "table" then return false end
	if st.ready ~= nil then return st.ready == true end
	local n1 = type(st.summoners) == "table" and #st.summoners or 0
	local n2 = type(st.helpers) == "table" and #st.helpers or 0
	return n1 >= 1 and n1 + n2 >= 3
end

-- the payee's short name for a rider when it isn't the one speaking, else nil
function D.PayeeName(c)
	if type(c) ~= "table" then return nil end
	local k = S(dr("Payee", c.name)) or S(c.payee)
	if not k or k == W.myKey then return nil end
	return short(S(dr("WhoIs", k)) or k)
end

---------------------------------------------------------------------------
-- Which view: the console, the welcome (any class: "Run a summoning service"), or another
-- addon driving
---------------------------------------------------------------------------

function D.Role()
	local r = S(dr("Role"))
	if r then return r end
	return IsWarlock() and "driver" or nil
end

function D.Mode()
	if dr("Lock") == "rr" or Provider() then return "provider" end
	local role = D.Role()
	if role == "helper" then return "console" end
	-- any class runs a service once set up; before that: the welcome
	if role ~= "driver" then return "welcome" end
	local c = Char()
	if c and not RaidMode() and not IsOpen() and #Queue() == 0 and D.CrewCount() == 0 then
		if not (W.Advanced and W.Advanced()) and IsWarlock() then return "welcome" end
		if c.wizard ~= true and c.welcomed ~= true then return "welcome" end
	end
	return "console"
end

---------------------------------------------------------------------------
-- Going online (GO ONLINE = Open), pausing
---------------------------------------------------------------------------

-- why DR.SetOpen said no, in plain words
D.OPEN_WHY = W.LWords(function() return {
	summoner = W.L["Choose who summons first: a Warlock has to cast"],
	lead = W.L["You need lead or assist in your raid"],
	class = W.L["Set up driving first"],
	rr = W.L["Your old summoning addon is still on"],
	provider = W.L["Another addon drives for you right now"],
	member = W.L["Your captain starts and stops the raid summons."],
	crew = W.L["Open needs 2 others in your group to click the portal: invite them from Crew."], -- (2.4.8) DR.CREW_LINE
} end)

-- The shift that ends when a seller closes (review #20): DR.ShiftSummary() taken just before
-- the close, shown as a card (UI_Drive.lua's "shift" sheet) when there was a ride.
-- (2.3) `cut` = the crew's casts, clicks and shares taken just before the close
-- ({ rows, rule, pct, text }; else read now): the card's "Fair split".
local function cutNow()
	if type(D.CutRows) ~= "function" then return nil end
	local rows, rule, pct = D.CutRows()
	if type(rows) ~= "table" or #rows == 0 then return nil end
	return { rows = rows, rule = rule, pct = pct, text = S(dr("CutText")) }
end

function D.HelperShiftEnded()
	if IsWarlock() or RaidMode() or D.Role() ~= "helper" then return nil end
	local row
	if type(D.CutRows) == "function" then
		for _, x in ipairs((D.CutRows())) do
			if x.key == W.myKey then row = x break end
		end
	end
	local clicks = row and math.max(0, math.floor(N(row.clicks) or 0)) or 0
	local share = row and math.max(0, math.floor(N(row.share) or 0)) or 0
	if clicks < 1 and share < 1 then return nil end
	D.lastHelperShift = { clicks = clicks, share = share, at = now() }
	local onDrive = W.UI and W.UI.IsShown and W.UI.IsShown() and W.UI.state and W.UI.state.tab == "Drive"
	if onDrive and D.ShowSheet("helpershift") then return D.lastHelperShift end
	local shareText = share > 0 and money(share) or "0c"
	toast(W.Lf("Shift closed: %s. Click for your summary.", W.Lf("Suggested share: %s", shareText)), "found", function()
		if W.UI and W.UI.ShowDrive then W.UI.ShowDrive("console") end
		D.ShowSheet("helpershift")
	end)
	return D.lastHelperShift
end

function D.ShiftEnded(sum, cut)
	if type(sum) ~= "table" then return nil end
	local rides, crewRides = N(sum.rides) or 0, N(sum.crewRides) or 0
	if rides + crewRides < 1 then return nil end
	if type(cut) ~= "table" or type(cut.rows) ~= "table" or #cut.rows == 0 then cut = cutNow() end
	D.lastShift = { rides = rides, copper = N(sum.copper) or 0, tips = N(sum.tips) or 0, open = N(sum.open),
		bestHour = N(sum.bestHour), bestCopper = N(sum.bestCopper), crewRides = crewRides,
		crewCopper = N(sum.crewCopper) or 0, at = now(), cut = cut }
	rides = rides + crewRides
	local onDrive = W.UI and W.UI.IsShown and W.UI.IsShown() and W.UI.state and W.UI.state.tab == "Drive"
	if onDrive and D.ShowSheet("shift") then return D.lastShift end
	-- (round 13, I11) the crew's whole takings, as the card's headline
	toast(W.Lf("Shift closed: %s · %s. Click for your summary.", W.Plural(rides, "%d ride", "%d rides"), money(D.lastShift.copper + D.lastShift.crewCopper)), "found", function()
		if W.UI and W.UI.ShowDrive then W.UI.ShowDrive("console") end
		D.ShowSheet("shift")
	end)
	return D.lastShift
end

-- (decisions round, FAB-02) Close with riders still listed asks first: "2 riders are still with you.
-- Close anyway?" Yes closes as before, Cancel leaves it open. Grey lead rows and finished rides are not riders.
local CLOSE_ASK = "WUBER_CLOSE_RIDERS"
local function ridersListed()
	if type(DR.UnfinishedCount) == "function" then return DR.UnfinishedCount() end
	local n = 0
	for _, c in pairs(type(DR.customers) == "table" and DR.customers or {}) do
		if type(c) == "table" and c.state ~= "lead" and c.state ~= "done" and c.state ~= "paid" then n = n + 1 end
	end
	return n
end

local setOnline

-- true when the question is up (the close waits for the answer)
local function askClose(n)
	local dialogs, show = rawget(_G, "StaticPopupDialogs"), rawget(_G, "StaticPopup_Show")
	if type(dialogs) ~= "table" or type(show) ~= "function" then return false end
	dialogs[CLOSE_ASK] = {
		text = W.Plural(n, "%d rider is still with you. Close anyway?", "%d riders are still with you. Close anyway?"),
		button1 = W.L["Last ride"], button2 = W.L["Cancel"], button3 = W.L["Yes"],
		OnAccept = function()
			if type(DR.SetLastRide) == "function" then W.Safe("last ride", DR.SetLastRide, true) end
		end,
		OnCancel = function() end,
		OnAlt = function() W.Safe("close", setOnline, false) end,
		timeout = 0, whileDead = 1, hideOnEscape = 1, preferredIndex = 3,
	}
	local ok, dlg = pcall(show, CLOSE_ASK)
	return ok and dlg ~= nil
end

-- (2.5.3) waitCrew: open with a short crew, paused for it (only the Clickers tab's "I need clickers" click)
function D.SetOnline(on, waitCrew, noAsk)
	on = on and true or false
	if not on and not noAsk and IsOpen() and not RaidMode() and D.Role() == "driver" then
		local n = ridersListed()
		if n > 0 and askClose(n) then return false end
	end
	return setOnline(on, waitCrew)
end

function setOnline(on, waitCrew)
	on = on and true or false
	local c = Char()
	if not c then return false end
	if on and (Provider() or dr("Lock")) then return false end
	local shiftEnds = not on and IsOpen() and not RaidMode() and D.Role() == "driver"
	local cut = shiftEnds and cutNow() or nil
	if type(DR.SetOpen) == "function" then
		local ok, why, btns = call(DR.SetOpen, on, on and waitCrew or nil)
		if on and not ok then
			if why then toast(D.OPEN_WHY[why] or tostring(why), "warn", nil, true, btns) end
			if why == "crew" and not (W.Advanced and W.Advanced()) and IsWarlock() and D.CrewCount() == 0
				and W.UI and type(W.UI.ShowDrive) == "function" then
				call(W.UI.ShowDrive, "console")
			end
			return false
		end
		-- a crew member cannot stop the captain's raid summons: say so, no close sound
		if not on and ok == false and why == "member" then
			toast(D.OPEN_WHY.member, "warn")
			return false
		end
	else
		if on and not IsWarlock() then return false end
		c.drive = on
		if type(W.SetDriving) == "function" then call(W.SetDriving, on) else W.Fire("SETTINGS", "drive") end
	end
	if not (W.db and (W.db.driverSounds == "fares" or W.db.driverSounds == "off")) then W.Sound(on and "open" or "close") end
	if on and not RaidMode() and D.Role() == "driver" and IsOpen() and not c.advertTipShown then
		c.advertTipShown = true
		toast(W.L["Tip: put the word Wuber in any advert you type yourself. Wuber players' addons hear it and find you."], "info")
	end
	D.Refresh()
	if shiftEnds and not IsOpen() then
		if D.ClearTenMore then D.ClearTenMore() end
		D.ShiftEnded(dr("ShiftSummary"), cut)
	end
	return true
end

---------------------------------------------------------------------------
-- Part-time clock (2.6.3: 15, 30, 60 minutes, or until I close)
---------------------------------------------------------------------------

local SHIFT_CHOICES = { 0, 15, 30, 60 }
local SHIFT_VALID = { [0] = true, [15] = true, [30] = true, [60] = true }

function D.ShiftMinutes()
	local c = Char()
	local m = c and N(c.shiftMinutes)
	if m and SHIFT_VALID[m] then return m end
	return 0
end

function D.SetShiftMinutes(mins)
	local c = Char()
	if not c then return 0 end
	local m = N(mins)
	if not m or not SHIFT_VALID[m] then m = 0 end
	c.shiftMinutes = m
	if IsOpen() and not RaidMode() and D.Role() == "driver" and not (DR.LastRide and DR.LastRide()) then
		c.shiftEndsAt = m > 0 and (nowWall() + m * 60) or 0
	end
	W.Fire("SETTINGS", "shiftMinutes")
	D.Refresh()
	return m
end

function D.CycleShiftMinutes()
	local cur = D.ShiftMinutes()
	for i, m in ipairs(SHIFT_CHOICES) do
		if m == cur then
			local nxt = SHIFT_CHOICES[(i % #SHIFT_CHOICES) + 1]
			return D.SetShiftMinutes(nxt)
		end
	end
	return D.SetShiftMinutes(0)
end

function D.ShiftTimerText()
	if not IsOpen() or RaidMode() or D.Role() ~= "driver" then return nil end
	local c = Char()
	local ends = c and N(c.shiftEndsAt) or 0
	if ends <= 0 then return nil end
	local rem = ends - nowWall()
	if DR.LastRide and DR.LastRide() then
		if rem > 0 then return nil end
		local mins = D.ShiftMinutes()
		if mins <= 0 then mins = 30 end
		local shiftRow = W.Plural(mins, "Your %d minute is up: finishing the riders waiting.", "Your %d minutes are up: finishing the riders waiting.")
		return shiftRow, "amber"
	end
	if rem > 0 then
		local mins = math.max(1, math.ceil(rem / 60))
		local shiftRow = W.Plural(mins, "Open for %d more minute", "Open for %d more minutes")
		return shiftRow, "muted"
	end
	return nil
end

local wasOpen, wasSellOpen
local function syncShiftEndsAt()
	local c = Char()
	if not c then return end
	local openNow = IsOpen()
	local raidNow = RaidMode()
	local sellOpenNow = openNow and not raidNow
	if openNow then
		if wasOpen == false and not raidNow and D.Role() == "driver" then
			local mins = D.ShiftMinutes()
			c.shiftEndsAt = mins > 0 and (nowWall() + mins * 60) or 0
		end
		wasOpen = true
	else
		c.shiftEndsAt = 0
		wasOpen = false
	end
	if wasSellOpen == true and not sellOpenNow and not raidNow and not IsWarlock() and D.Role() == "helper" then
		D.HelperShiftEnded()
	end
	wasSellOpen = sellOpenNow
end

W.Listen("SETTINGS", function(key)
	if key == "drive" then
		syncShiftEndsAt()
		D.Refresh()
	end
end)

function D.CheckShiftTimer()
	if not IsOpen() or RaidMode() or D.Role() ~= "driver" then return false end
	local c = Char()
	local ends = c and N(c.shiftEndsAt) or 0
	if ends <= 0 or nowWall() < ends then return false end
	if DR.LastRide and DR.LastRide() then return false end
	if type(DR.SetLastRide) == "function" then
		call(DR.SetLastRide, true)
		D.Refresh()
		return true
	end
	return false
end

W.OnLogin(function()
	wasOpen = IsOpen()
	wasSellOpen = wasOpen and not RaidMode()
	W.Every(1, function() W.Safe("shift timer", D.CheckShiftTimer) end)
end)

---------------------------------------------------------------------------
-- Raid end card (2.6.3 09b: offer to open for 15 minutes after raid summons)
---------------------------------------------------------------------------

local function serverDay()
	local fn = rawget(_G, "GetServerTime")
	local ok, t = false, nil
	if type(fn) == "function" then ok, t = pcall(fn) end
	local sec = (ok and N(t)) or nowWall()
	return (type(date) == "function" and date("%Y%m%d", sec)) or "0"
end

function D.RaidCardDue()
	if IsOpen() then
		DR.raidEnded = false
		D.raidCardActive = false
		return false
	end
	if D.Role() ~= "driver" then D.raidCardActive = false return false end
	if not IsWarlock() and #List("Summoners") == 0 then D.raidCardActive = false return false end
	local here = dr("CrewHere")
	local need = DR.CREW_NEED or 3
	local crewShort = type(here) == "number" and here < need and dr("CrewParked") ~= true
	if dr("IsCaptain") == false or not W.InGroup() or dr("CrewStops") == true or crewShort then
		D.raidCardActive = false
		DR.raidEnded = false
		return false
	end
	if inCombat() or call(W.InInstance) == true then return false end
	if D.raidCardActive then return true end
	if not DR.raidEnded then return false end
	local c = Char()
	if c and c.raidCardDay == serverDay() then
		DR.raidEnded = false
		return false
	end
	return true
end

function D.ShowRaidCard()
	if not D.RaidCardDue() then return false end
	if not D.raidCardActive then
		local c = Char()
		if c then c.raidCardDay = serverDay() end
		DR.raidEnded = false
		D.raidCardActive = true
	end
	return true
end

function D.DismissRaidCard()
	D.raidCardActive = false
	DR.raidEnded = false
	D.Refresh()
end

function D.OpenFromRaidCard()
	if inCombat() and not IsOpen() then
		toast(W.L["Opening works after the fight"], "warn")
		return false
	end
	D.raidCardActive = false
	DR.raidEnded = false
	if RaidMode() and type(DR.SetMode) == "function" then
		call(DR.SetMode, "sell")
	end
	local prev = D.ShiftMinutes()
	D.SetShiftMinutes(15)
	if not D.SetOnline(true) then
		D.SetShiftMinutes(prev)
		return false
	end
	D.Refresh()
	return true
end

-- Only the people who summon pause the crew: a helper's pause would flip their own screen to
-- "Paused" while the Warlocks stay open (review #17), so helpers get no pause anywhere.
function D.CanPause() return D.Role() ~= "helper" end

function D.SetPaused(on)
	if type(DR.SetPaused) ~= "function" then return false end
	if not D.CanPause() then
		toast(W.L["Only your crew's Warlocks can pause"], "info")
		return false
	end
	call(DR.SetPaused, on and true or false)
	D.Refresh()
	return true
end

---------------------------------------------------------------------------
-- Adverts (the line, the channel and the 15 min wait are Net.lua's W.AdvertPlan; the secure
-- macro buttons are UI.lua's WuberGoButton and WuberAdvertButton)
---------------------------------------------------------------------------

local WHY_TEXT = W.LWords(function() return { combat = W.L["Not in combat"], channel = W.L["Join Trade or General first"], text = W.L["Couldn't make the advert"],
	crew = W.L["No adverts while your crew is not complete."] } end)

-- What a click would post now, or nil and why (see W.AdvertPlan). "crew": open but paused because the crew is not
-- complete (nothing is advertised by itself then, so the Advertise pill is greyed too; the maintainer's decision, 2 Dec).
function D.AdvertPlan()
	if type(W.AdvertPlan) ~= "function" then return nil, "text" end
	if IsOpen() and not RaidMode() and dr("IsCaptain") ~= false and dr("CrewStops") == true then return nil, "crew" end
	local opts
	local own = S(dr("AdvertText"))
	local nextAd = dr("NextAd")
	if (own and own ~= "") or type(nextAd) == "table" then
		opts = { text = own ~= "" and own or nil, channel = type(nextAd) == "table" and nextAd.index or nil }
	end
	local ok, plan, why, wait = pcall(W.AdvertPlan, Dest(), Price(), opts)
	if not ok then return nil, "text" end
	return plan, why, wait
end

function D.AdvertWhy(why, wait)
	if why == "wait" then
		local m = math.max(1, math.ceil((tonumber(wait) or 60) / 60))
		return W.Lf("You can advertise again in %d min", m)
	end
	if why == "spam" or why == "word" or why == "link" or why == "digits" or why == "letters" then
		return W.L["Your advert line was refused by the spam check. Change it in Messages."]
	end
	return WHY_TEXT[why or ""] or W.L["Couldn't post the advert"]
end

local function advertOn()
	return not (W.db and W.db.advertOnline == false)
end

-- The frame a secure advert button lies over now, or nil: "go" (the Open pill while closed,
-- when opening would also post the advert) or "advert" (the Advertise pill, while open).
function D.AdvertTarget(which)
	if which ~= "go" and which ~= "advert" then return nil end
	local v = D.ui and D.ui.console
	if not v or D.sub or Provider() or not Char() then return nil end
	-- any class may run (and advertise) a service; raid summons never advertise
	if D.Role() ~= "driver" or RaidMode() then return nil end
	local open = IsOpen()
	if which == "go" then
		if open or not advertOn() then return nil end
	elseif not open then
		return nil
	end
	if not v:IsVisible() or D.SheetOpen() or inCombat() then return nil end
	if which == "go" then
		if not v.open:IsVisible() then return nil end
		-- (AUD-130) Open would be refused (a non-Warlock with nobody to summon): no advert goes out
		if not IsWarlock() then
			local s = dr("Summoners")
			if type(s) ~= "table" or #s == 0 then return nil end
		end
		-- (2.4.8) Open would be refused (the crew is not in the group): no advert either
		if dr("CrewStops") == true then return nil end
		if not D.AdvertPlan() then return nil end
		return v.open
	else
		if not v.advert:IsVisible() then return nil end
		if not D.AdvertPlan() then return nil end
		return v.advert
	end
end

local function channelLabel(plan)
	local c = S(plan and plan.channel) or "chat"
	return (c:gsub("^%d+%.%s*", ""):match("^([^%-]+)") or c):gsub("%s+$", "")
end

-- After a click on a secure advert button (plan: the line it posted, or nil if none went).
function D.AdvertClicked(which, plan)
	if which == "go" then
		if not IsOpen() then D.SetOnline(true) end
		-- (AUD-131) a line that went out is always recorded (15-minute wait), open or refused
		if plan and type(W.AdvertPosted) == "function" then
			call(W.AdvertPosted, plan)
			if IsOpen() then toast(W.Lf("You're open · advert posted in %s", channelLabel(plan)), "info") end
		end
	elseif plan and type(W.AdvertPosted) == "function" then
		call(W.AdvertPosted, plan)
		toast(W.Lf("Advert posted in %s", channelLabel(plan)), "info")
	else
		local _, why, wait = D.AdvertPlan()
		toast(D.AdvertWhy(why, wait), "warn")
	end
	D.Refresh()
end

-- The Advertise pill: quiet when it may go (violet when a reminder says it's due), else muted
-- with a countdown ("Advert 12m") or why not.
function D.PaintAdvert(v, online)
	local b = v and v.advert
	if not b then return end
	if not online then
		b:SetLabel(W.L["Advertise"])
		b:SetStyle("dark")
		b:SetActive(false)
		return
	end
	local plan, why, wait = D.AdvertPlan()
	if plan then
		-- quiet like its neighbours (round 7: gold is the big button's); a due reminder glows violet
		local due = dr("AdvertDue") == true
		b:SetLabel(due and W.L["Advertise!"] or W.L["Advertise"])
		b:SetStyle(due and "violet" or "dark")
		b:SetActive(true)
	else
		if why == "wait" then
			local m = math.max(1, math.ceil((tonumber(wait) or 60) / 60))
			b:SetLabel(W.Lf("Advert %dm", m))
		elseif why == "combat" then
			b:SetLabel(W.L["In combat"])
		elseif why == "channel" then
			b:SetLabel(W.L["No channel"])
		else
			b:SetLabel(W.L["Advertise"])
		end
		b:SetStyle("dark")
		-- paused for the crew: greyed (disabled), as Open is while closed with the crew short; its tip and a click say why
		b:SetActive(why ~= "crew")
		if why ~= "crew" then b.label:SetTextColor(T.RGB("muted")) end
	end
end

-- (2.6.3, step 08a) [Just 10 more minutes] state (in-memory per open shift)
local TEN_MORE_SECS = 600
local stayState = {}

local function epochNow()
	if type(time) == "function" then
		local ok, t = pcall(time)
		if ok and type(t) == "number" then return t end
	end
	return math.floor(GetTime())
end

function D.ClearTenMore()
	stayState.tenStart, stayState.tenEnd, stayState.tenDone = nil, nil, nil
end

function D.StartTenMore()
	if not IsOpen() or RaidMode() or D.Role() ~= "driver" then return false end
	stayState.tenStart = epochNow()
	stayState.tenEnd = now() + TEN_MORE_SECS
	stayState.tenDone = nil
	if type(D.RefreshNow) == "function" then D.RefreshNow() elseif type(D.Refresh) == "function" then D.Refresh(true) end
	return true
end

function D.TenMoreInfo(t)
	if not IsOpen() or RaidMode() or D.Role() ~= "driver" then
		D.ClearTenMore()
		return nil
	end
	if stayState.tenDone then
		return { mode = "done", rides = stayState.tenDone.rides, copper = stayState.tenDone.copper }
	end
	if stayState.tenEnd then
		t = t or now()
		if t < stayState.tenEnd then
			return { mode = "counting", left = math.max(0, math.ceil(stayState.tenEnd - t)) }
		end
		local tot = dr("LogTotals", stayState.tenStart or epochNow())
		stayState.tenDone = {
			rides = type(tot) == "table" and N(tot.rides) or 0,
			copper = type(tot) == "table" and N(tot.copper) or 0,
		}
		stayState.tenStart, stayState.tenEnd = nil, nil
		return { mode = "done", rides = stayState.tenDone.rides, copper = stayState.tenDone.copper }
	end
	local mins = N(dr("BusySoon"))
	if mins then return { mode = "offer", mins = mins } end
	return nil
end

-- Returns the waiting-room lines while open with an empty queue, or nil when closed, paused, in raid mode, or riders are present.
function D.StayLine(hasRiders)
	if not IsOpen() or IsPaused() or RaidMode() or D.Role() ~= "driver" then
		return nil
	end
	if hasRiders then
		return nil
	end

	local BZ = W.BusyZones
	local s = type(BZ) == "table" and call(BZ.Summary, "asking") or nil -- (the asking count is all this line shows)
	local asking = type(s) == "table" and N(s.asking) or 0
	local mins = N(dr("BusySoon"))
	local busyPara = mins and W.Plural(mins, "Don't leave now: it usually gets busy in %d minute.", "Don't leave now: it usually gets busy in %d minutes.") or nil
	local base = busyPara or W.L["It can take a while. That is normal."]
	local lines = { base }
	local v = D.ui and D.ui.console
	local busyShown = v and v.busy and type(v.busy.IsShown) == "function" and call(v.busy.IsShown, v.busy) == true
	if asking > 0 and not busyShown then
		local winMins = math.max(1, math.floor((type(BZ) == "table" and N(BZ.WINDOW) or 600) / 60))
		lines[#lines + 1] = W.Plural(asking, "%d rider looked in the last %d minutes", "%d riders looked in the last %d minutes", winMins)
	end
	if not inCombat() and D.AdvertPlan and D.AdvertPlan() then
		lines[#lines + 1] = W.L["Tap Advertise above to post in chat."]
	end
	return table.concat(lines, "\n\n")
end

---------------------------------------------------------------------------
-- Streaks and praise (2.6.3 step 08b, 263-D12)
---------------------------------------------------------------------------

local PRAISE_COOLDOWN = 600 -- at most one praise line per 10 minutes
local PRAISE_SHOW = 120 -- keep a praise line visible up to 2 minutes
local streakUi = { praised = {} }

local function praiseTextFor(n)
	-- drawn by drawConsoleNote with T.Lines(fs, 2) (wrapping 2-line paragraph)
	local praisePara
	if n == 10 then praisePara = W.L["That's your 10th rider tonight."]
	elseif n == 25 then praisePara = W.L["That's your 25th rider tonight."]
	elseif n == 50 then praisePara = W.L["That's your 50th rider tonight."] end
	return praisePara
end

function D.StreakLine()
	if RaidMode() or D.Role() ~= "driver" then
		streakUi.nudgeActive = false
		return nil
	end
	local days, hasToday = 0, false
	if type(DR.Streak) == "function" then
		days, hasToday = DR.Streak()
	end
	days = N(days) or 0
	if days < 2 then
		streakUi.nudgeActive = false
		return nil
	end
	if hasToday then
		streakUi.nudgeActive = false
		return W.Lf("Day %d of your streak.", days), "gold"
	end
	if not IsOpen() then
		streakUi.nudgeActive = false
		return nil
	end
	local today = type(DR.ServerDay) == "function" and DR.ServerDay() or 0
	if streakUi.nudgeActive and streakUi.nudgeDay == today then
		return W.Lf("One fare today keeps your %d-day streak.", days), "amber"
	end
	if streakUi.nudgeDay == today then
		return nil
	end
	streakUi.nudgeDay = today
	streakUi.nudgeActive = true
	return W.Lf("One fare today keeps your %d-day streak.", days), "amber"
end

function D.CheckPraise(t)
	if not IsOpen() or RaidMode() or D.Role() ~= "driver" then
		streakUi.praiseN = nil
		streakUi.praiseAt = nil
		return nil
	end
	local n = type(DR.TonightRides) == "function" and (N(DR.TonightRides()) or 0) or 0
	local text = praiseTextFor(n)
	if not text then return nil end
	local today = type(DR.ServerDay) == "function" and DR.ServerDay() or 0
	local mark = tostring(today) .. ":" .. tostring(n)
	if streakUi.praised[mark] then return nil end
	t = N(t) or now()
	if streakUi.lastPraiseAt and (t - streakUi.lastPraiseAt) < PRAISE_COOLDOWN then return nil end
	streakUi.praised[mark] = true
	streakUi.lastPraiseAt = t
	streakUi.praiseN = n
	streakUi.praiseAt = t
	return text
end

function D.PraiseLine(t)
	if not IsOpen() or RaidMode() or D.Role() ~= "driver" then
		streakUi.praiseN = nil
		streakUi.praiseAt = nil
		return nil
	end
	if streakUi.praiseN and streakUi.praiseAt then
		t = N(t) or now()
		if (t - streakUi.praiseAt) <= PRAISE_SHOW then
			return praiseTextFor(streakUi.praiseN)
		end
	end
	streakUi.praiseN = nil
	streakUi.praiseAt = nil
	return nil
end

function D.RidersHelpedText(total, tonight)
	if total == nil and type(DR.RidersHelped) == "function" then
		total, tonight = DR.RidersHelped()
	end
	total = math.max(0, math.floor(N(total) or 0))
	tonight = math.max(0, math.floor(N(tonight) or 0))
	if total <= 0 then return nil end
	if tonight > 0 then
		return W.Lf("Riders you've helped: %d (+%d tonight)", total, tonight)
	end
	return W.Lf("Riders you've helped: %d", total)
end

local function frameShown(f)
	return f ~= nil and type(f.IsShown) == "function" and call(f.IsShown, f) == true
end

function D.ConsoleHasCard(v, t)
	if frameShown(v.raidCard) or frameShown(v.tenMore) or frameShown(v.ready)
		or frameShown(v.owing) or frameShown(v.leftEarly) then
		return true
	end
	if type(v.scrollCards) == "table" then
		for _, sc in ipairs(v.scrollCards) do
			if frameShown(sc) then return true end
		end
	end
	return false
end

W.Listen("SETTINGS", function(key)
	if key == "drive" and not IsOpen() then
		streakUi.nudgeActive = false
		streakUi.praiseN = nil
		streakUi.praiseAt = nil
	end
end)
W.Listen("DRIVE_LOG", function()
	D.CheckPraise()
end)

-- for other modules (REFACTOR-MAP section 2): set at the end, when every local holds its final value
Mod.Char = Char
Mod.Crew = Crew
Mod.Dest = Dest
Mod.FOOT_H = FOOT_H
Mod.HERO_H = HERO_H
Mod.IsOpen = IsOpen
Mod.IsPaused = IsPaused
Mod.IsWarlock = IsWarlock
Mod.List = List
Mod.MAX_ROWS = MAX_ROWS
Mod.N = N
Mod.PAD = PAD
Mod.PILL_H = PILL_H
Mod.Price = Price
Mod.Provider = Provider
Mod.QROW_GAP = QROW_GAP
Mod.QROW_H = QROW_H
Mod.Queue = Queue
Mod.ROW_GAP = ROW_GAP
Mod.ROW_H = ROW_H
Mod.RaidMode = RaidMode
Mod.S = S
Mod.SLOT_H = SLOT_H
Mod.SLOT_W = SLOT_W
Mod.STRIP_H = STRIP_H
Mod.TOP_FIXED = TOP_FIXED
Mod.advertOn = advertOn
Mod.call = call
Mod.dr = dr
Mod.inCombat = inCombat
Mod.money = money
Mod.now = now
Mod.safeScript = safeScript
Mod.setShown = setShown
Mod.short = short
Mod.toast = toast
