-- Module: Drive.Log
-- Purpose: Earnings log and stats (was Drive_Log.lua).
-- API: W.Drive, DR.Log, DR.LogRide, DR.LogTeamRide, DR.LogRaid, DR.RaidCount, DR.LogAsk, DR.LogNet,
--   DR.LogRivals, DR.Rivals, DR.LogTick, DR.ResetStats, DR.RestoreStats, DR.Stats, DR.LogSince, DR.LogTotals, DR.Hours,
--   DR.BestHours, DR.TryHours, DR.BusySoon, DR.ServerDay, DR.Streak, DR.TonightRides, DR.IsBestNight, DR.EarningsRecords,
--   DR.WDAYS, DR.Heatmap, DR.RideCount, DR.RidersHelped, DR.ShiftCheck, DR.ShiftSummary,
--   DR.LogReport, DR.LogPrune, DR.SummonAvg (FEAT-01: the usual summon time of the last 20 whole rides; 2.6.0: the
--   median, so one slow ride does not move it),
--   DR.CountAuto, DR.CountWrong, DR.AutoRecord, DR.AutoRecordText,
--   DR.CountRide (a full fare from a rider who left the group a moment ago: Drive.Queue's applyPaid),
--   DR.LogRating, DR.RatingSummary, DR.MedalStats, DR.LogThankYou, DR.HearThank, DR.RecentThanks
-- Internals: (none)
-- Uses: (none)
-- Later: (none)
-- Events: listens Listen DRIVE_RAID_DONE, Listen DRIVE_PAID, Listen DRIVE_STATE, Listen DRIVE_PAID,
--   Listen DRIVE_STATE, Listen DRIVE_LOG, Listen DRIVE_STATE, Listen SETTINGS, login; fires DRIVE_LOG
-- Standalone: no
-- Test: tests/drive/log_test.lua
-- From: Drive_Log.lua 1-754 (Wuber 2.2.1)
--
-- Wuber 2.0 · Drive_Log.lua (agent D): the driver's earnings log and stats.
--
-- Kept in W.db.drive.log (account-wide: one account = one game window for a multiboxer),
-- written to disk at logout or /reload. The line formats are the old summon log's, so
-- tools\heatmap.js reads both:
--   rides   one line per payment this window took:    "time,copper,name,dest,how,price"
--           (how: t = traded, m = marked paid by hand; price: the fare charged - 2.0 adds it,
--           so a tip is copper - price)
--   team    one line per payment a crew mate took:     "time,copper,name,dest,cashier,payee"
--           (for the in-game crew view only; the tool reads each account's own rides; 2.1 adds
--           payee = the summoner the rider was to pay, and logs here the rides a runner marks
--           paid for a summoner without Wuber)
--   raid    raiders summoned in raid mode (free), by local hour
--   asks    one line per buyer seen in public chat:    "time,want,name,where,dest,text"
--           (want: match, noplace, unclear, elsewhere; where: m = market channels, o = other)
--   open    minutes open (open and not paused), by local hour "2026111719"
--   seen    minutes the game ran with the engine active, by local hour
--   wreq    Wuber ride requests this window received, by local hour
--   wdec    ... and of those, the ones it declined
--   rivals  the most other Wuber drivers (not the crew) online at once, by local hour
-- Beside the log: W.db.drive.summons, the summon times of the last 20 whole rides (DR.SummonAvg).
-- Each window logs only what it saw or took; the tool adds payments, takes the longest open
-- time of any window per hour and counts a buyer several windows saw once.
--
-- Stats: W.db.drive.stats (lifetime, this account's payments) and DR.session (this session,
-- the whole crew), kept from DRIVE_PAID and DRIVE_STATE (A's Apply never touches them).

local ADDON, W = ...
local Mod = W.Module("Drive.Log", {})
W.Drive = W.Drive or {}
local DR = W.Drive

-- Caps (2.2, review #27: a smaller WuberDB, so logout and /reload stay quick): rides keep the
-- earnings history; crew lines and public asks are only for the recent views. The hourly maps
-- keep 120 days.
local MAX_LINES = { rides = 10000, team = 2500, asks = 2500, ratings = 500, thanks = 50 }
local MAX_DAYS = 120
local MAX_HOURS = 24 * MAX_DAYS
DR.LOG_MAX_LINES, DR.LOG_MAX_DAYS = MAX_LINES, MAX_DAYS
local LISTS = { "rides", "team", "asks", "ratings", "thanks" }
local MAPS = { "open", "seen", "wreq", "wdec", "rivals", "raid" }
local MINUTE = 60
local THANKS_DAYS = 30
local THANKS_WINDOW = 120
local THANKS_MAX = 80
local recentPaid = {}

local function now()
	if type(time) == "function" then
		local ok, t = pcall(time)
		if ok and type(t) == "number" then return t end
	end
	return math.floor(GetTime())
end

local function hourKey(t) return date("%Y%m%d%H", t) end

-- epoch seconds of an hour key ("2026111719" -> 19:00 that day, local time)
local function keyTime(k)
	local y, mo, d, h = tostring(k):match("^(%d%d%d%d)(%d%d)(%d%d)(%d%d)$")
	if not y then return nil end
	local ok, t = pcall(time, { year = tonumber(y), month = tonumber(mo), day = tonumber(d), hour = tonumber(h), min = 0, sec = 0 })
	if ok and type(t) == "number" then return t end
	return nil
end

local function driveDB()
	local db = W.db
	if type(db) ~= "table" then return nil end
	if type(db.drive) ~= "table" then
		if DR.InitDB then
			local ok = pcall(DR.InitDB)
			if not ok or type(db.drive) ~= "table" then return nil end
		else
			db.drive = { v = 1 }
		end
	end
	return db.drive
end

local function log()
	local d = driveDB()
	if not d then return nil end
	local l = d.log
	if type(l) ~= "table" then
		l = {}
		d.log = l
	end
	l.v = 1
	for _, k in ipairs(LISTS) do if type(l[k]) ~= "table" then l[k] = {} end end
	for _, k in ipairs(MAPS) do if type(l[k]) ~= "table" then l[k] = {} end end
	return l
end

local function stats()
	local d = driveDB()
	if not d then return nil end
	local s = d.stats
	if type(s) ~= "table" then
		s = {}
		d.stats = s
	end
	for _, k in ipairs({ "rides", "copper", "tips" }) do s[k] = tonumber(s[k]) or 0 end
	return s
end

local function session()
	DR.session = type(DR.session) == "table" and DR.session or {}
	local s = DR.session
	for _, k in ipairs({ "rides", "copper", "tips" }) do s[k] = tonumber(s[k]) or 0 end
	return s
end

function DR.Log()
	return log() or { v = 1, rides = {}, team = {}, asks = {}, ratings = {}, thanks = {}, open = {}, seen = {}, wreq = {}, wdec = {}, rivals = {}, raid = {} }
end

-- No commas, bars or line breaks inside a field.
local function field(v, max)
	v = tostring(v or ""):gsub("[,\r\n|]", " "):gsub("%s+", " ")
	v = v:gsub("^ ", ""):gsub(" $", "")
	if max and #v > max then v = v:sub(1, max) end
	return v
end

local function trim(list, max)
	local over = #list - max
	if over <= 0 then return end
	-- one move, not one table.remove per line (each of those shifts the whole list)
	local n = #list
	for i = 1, n - over do list[i] = list[i + over] end
	for i = n - over + 1, n do list[i] = nil end
end

local function push(list, line, max)
	list[#list + 1] = line
	trim(list, max or MAX_LINES.rides)
end

local function destNow()
	if DR.Dest then
		local ok, d = pcall(DR.Dest)
		if ok and type(d) == "string" and d ~= "" then return d end
	end
	if W.DestHere then
		local ok, d = pcall(W.DestHere)
		if ok and type(d) == "table" then d = d.name end
		if ok and type(d) == "string" then return d end
	end
	return ""
end

local function copperOf(v) return math.max(0, math.floor(tonumber(v) or 0)) end

local medalVer, medalCache = 0, nil
local function changed()
	medalVer = medalVer + 1
	medalCache = nil
	W.Fire("DRIVE_LOG")
end

---------------------------------------------------------------------------
-- Writing
---------------------------------------------------------------------------

function DR.LogRide(copper, name, how, price)
	local l = log()
	if not l then return end
	copper = copperOf(copper)
	price = copperOf(price)
	push(l.rides, table.concat({ now(), copper, field(name, 40), field(destNow(), 40), how == "m" and "m" or "t", price }, ","), MAX_LINES.rides)
	changed()
	if copper > 0 and W.CheckMilestones then W.Safe("milestones", W.CheckMilestones) end
end

function DR.LogTeamRide(copper, name, cashierKey, payeeKey)
	local l = log()
	if not l then return end
	push(l.team, table.concat({ now(), copperOf(copper), field(name, 40), field(destNow(), 40), field(cashierKey, 40),
		field(payeeKey or cashierKey, 40) }, ","), MAX_LINES.team)
	changed()
end

-- Ratings (2.6.2): keep rider ratings ("time,stars,rideId,buyer"), at most 500 lines,
-- refusing a rideId already seen in the last 50 lines so a /reload cannot double-count it.
function DR.LogRating(rideId, buyer, stars)
	rideId = field(rideId, 60)
	local who = field(buyer, 40)
	stars = tonumber(stars)
	if rideId == "" or who == "" or not stars then return false end
	stars = math.floor(stars)
	if stars < 1 or stars > 5 then return false end
	local l = log()
	if not l then return false end
	local list = l.ratings
	local from = math.max(1, #list - 49)
	for i = from, #list do
		local line = list[i]
		if type(line) == "string" then
			local _, _, rid = line:match("^([^,]+),([^,]+),([^,]+),")
			if rid == rideId then return false end
		end
	end
	push(list, table.concat({ now(), stars, rideId, who }, ","), MAX_LINES.ratings)
	changed()
	if stars >= 5 and W.CheckMilestones then W.Safe("milestones", W.CheckMilestones) end
	return true
end

-- Returns average (one decimal) and count of logged ratings, or nil, 0 when empty.
function DR.RatingSummary()
	local l = log()
	local list = l and l.ratings
	if type(list) ~= "table" or #list == 0 then return nil, 0 end
	local sum, n = 0, 0
	for i = 1, #list do
		local line = list[i]
		if type(line) == "string" then
			local s = tonumber(line:match("^[^,]+,([^,]+),"))
			if s and s >= 1 and s <= 5 then
				sum = sum + s
				n = n + 1
			end
		end
	end
	if n == 0 then return nil, 0 end
	return math.floor((sum / n) * 10 + 0.5) / 10, n
end

-- Thank-yous kept (2.6.4): last five whispers from riders after a paid ride, kept 30 days on this PC only.
local function cleanThank(text)
	text = tostring(text or "")
	text = text:gsub("|c%x%x%x%x%x%x%x%x", ""):gsub("|r", "")
	text = text:gsub("|H[^|]*|h(.-)|h", "%1")
	text = text:gsub("|T[^|]*|t", "")
	return W.Clean(text, THANKS_MAX)
end

local function pruneThanks(list)
	if type(list) ~= "table" then return end
	local cutoff = now() - THANKS_DAYS * 86400
	local out = {}
	for i = 1, #list do
		local e = list[i]
		if type(e) == "table" and (tonumber(e.at) or 0) >= cutoff then
			out[#out + 1] = e
		end
	end
	trim(out, MAX_LINES.thanks)
	for i = 1, #list do list[i] = nil end
	for i = 1, #out do list[i] = out[i] end
end

function DR.LogThankYou(sender, text)
	local s = W.Str(sender)
	local raw = W.Str(text)
	if not s or not raw then return false end
	local cleaned = cleanThank(raw)
	if cleaned == "" then return false end
	local short = W.Short(s)
	if short == "" or short == "?" then return false end
	local l = log()
	if not l then return false end
	local rs = type(W.Ruleset) == "function" and W.Ruleset() or nil
	l.thanks[#l.thanks + 1] = { at = now(), name = short, text = cleaned, ruleset = rs }
	pruneThanks(l.thanks)
	changed()
	return true
end

function DR.RecentThanks(limit)
	limit = tonumber(limit) or 5
	local l = log()
	local list = l and l.thanks
	if type(list) ~= "table" or #list == 0 or limit <= 0 then return {} end
	local cutoff = now() - THANKS_DAYS * 86400
	local out = {}
	for i = #list, 1, -1 do
		local e = list[i]
		if type(e) == "table" and (tonumber(e.at) or 0) >= cutoff
			and (type(W.SeenHere) ~= "function" or W.SeenHere(e)) then
			local name = W.Str(e.name)
			local text = W.Str(e.text)
			if name and text then
				out[#out + 1] = { at = e.at, name = name, text = text }
				if #out >= limit then break end
			end
		end
	end
	return out
end

-- Raid mode (2.1): one raider summoned (free). Counted once per raider per 10 minutes.
local raidSeen = {}
function DR.LogRaid(name)
	local l = log()
	local k = W.Key(name)
	if not l or not k then return end
	local t = now()
	if raidSeen[k] and t - raidSeen[k] < 600 then return end
	raidSeen[k] = t
	local hk = hourKey(t)
	l.raid[hk] = (tonumber(l.raid[hk]) or 0) + 1
	changed()
end

-- Raiders summoned since `since` (epoch seconds; default: the last 6 hours, "tonight", as the console says).
function DR.RaidCount(since)
	local l = log()
	if not l then return 0 end
	since = tonumber(since) or (now() - 6 * 3600)
	local from, n = hourKey(since), 0
	for hk, m in pairs(l.raid) do
		if tostring(hk) >= from then n = n + (tonumber(m) or 0) end
	end
	return n
end

-- A raider landed after a summon (A fires it in every window; the caster's window also counts
-- its own END in raid mode, in case the event never comes).
W.Listen("DRIVE_RAID_DONE", function(name) DR.LogRaid(name) end)

local WANTS = { match = true, noplace = true, unclear = true, elsewhere = true }
function DR.LogAsk(want, name, text, inMarket)
	local l = log()
	if not l or not WANTS[want] then return end
	push(l.asks, table.concat({ now(), want, field(name, 40), inMarket and "m" or "o", field(destNow(), 40), field(text, 100) }, ","), MAX_LINES.asks)
	changed()
end

-- A Wuber request this window received ("wreq") or declined ("wdec"), this hour.
function DR.LogNet(kind)
	local l = log()
	if not l or (kind ~= "wreq" and kind ~= "wdec") then return end
	local k = hourKey(now())
	l[kind][k] = (tonumber(l[kind][k]) or 0) + 1
end

-- Other Wuber drivers online right now: the most seen this hour is kept.
function DR.LogRivals(n)
	local l = log()
	n = tonumber(n)
	if not l or not n then return end
	local k = hourKey(now())
	l.rivals[k] = math.max(tonumber(l.rivals[k]) or 0, math.max(0, math.floor(n)))
end

---------------------------------------------------------------------------
-- The minute: seen, open, rivals
---------------------------------------------------------------------------

local function locked()
	if not DR.Lock then return false end
	local ok, why = pcall(DR.Lock)
	return ok and why ~= nil
end

local function active()
	if locked() then return false end
	if DR.Active then
		local ok, on = pcall(DR.Active)
		return ok and on == true
	end
	return false
end

local function isOpen()
	-- selling only: raid summons (free) are not open hours in the heatmap
	local open = DR.Selling or DR.IsOpen
	if open then
		local ok, on = pcall(open)
		if ok then on = on == true else on = false end
		if not on then return false end
	else
		local c = W.Char and W.Char()
		if not (c and c.drive == true) then return false end
	end
	if DR.IsPaused then
		local ok, p = pcall(DR.IsPaused)
		if ok and p then return false end
	else
		local c = W.Char and W.Char()
		if c and c.paused then return false end
	end
	return true
end

local function isCrewKey(k)
	if not DR.IsCrewKey then return false end
	local ok, yes = pcall(DR.IsCrewKey, k)
	return ok and yes == true
end

-- How many drivers other than me and my crew are on Wuber now.
function DR.Rivals()
	if W.RINGS_ON then return W.Mod("Net.RingRider").rivals(isCrewKey) end -- rings
	local n = 0
	local me = W.Key(W.Me())
	for key, d in pairs(W.drivers or {}) do
		if type(d) == "table" and key ~= me and not isCrewKey(key) then n = n + 1 end
	end
	return n
end

local lastMinute -- now() of the last minute counted

local function minute()
	local l = log()
	if not l then return end
	local k = hourKey(now())
	l.seen[k] = (tonumber(l.seen[k]) or 0) + 1
	if isOpen() then l.open[k] = (tonumber(l.open[k]) or 0) + 1 end
	DR.LogRivals(DR.Rivals())
	changed()
end

-- Called once a second by DR.Tick (and every few seconds by our own ticker, in case the
-- engine's tick isn't running): a minute is counted once 60 s have passed.
function DR.LogTick()
	-- (the engine's tick and our own ticker both call this; a minute is counted once)
	if DR.ShiftCheck then DR.ShiftCheck() end
	if not active() then
		lastMinute = nil
		return
	end
	local t = now()
	if not lastMinute or t < lastMinute then
		lastMinute = t
		return
	end
	if t - lastMinute < MINUTE then return end
	lastMinute = lastMinute + MINUTE
	if t - lastMinute >= MINUTE then lastMinute = t end -- a long freeze: one minute, not many
	minute()
end

---------------------------------------------------------------------------
-- Stats from the engine's events
---------------------------------------------------------------------------

local function findCustomer(name)
	if not (DR.Find and name) then return nil end
	local ok, c = pcall(DR.Find, name)
	if ok and type(c) == "table" then return c end
	return nil
end

local THANK_REQUEST_WORDS = {
	wtb = true, lf = true, lfs = true, lfg = true, need = true, want = true,
	buying = true, pay = true, paying = true, pls = true, plz = true, please = true,
	can = true, could = true, anyone = true, anybody = true, someone = true, somebody = true,
	inv = true, invite = true,
}
local THANK_WORDS = {
	ty = true, thx = true, thanks = true, thank = true, tyvm = true, tysm = true, tysvm = true,
	cheers = true, appreciate = true, appreciated = true,
	fast = true, quick = true, quickie = true, great = true, best = true, awesome = true,
	amazing = true, nice = true, good = true, smooth = true, clean = true, clutch = true,
	legend = true, lifesaver = true, saved = true, love = true, loved = true,
}

local function looksLikeThank(text)
	if type(DR.WuberLine) == "function" and DR.WuberLine(text) then return false end
	local cleaned = cleanThank(text)
	if cleaned == "" or cleaned:find("?", 1, true) then return false end
	local praised = false
	for w in cleaned:lower():gmatch("%a+") do
		if THANK_REQUEST_WORDS[w] then return false end
		if THANK_WORDS[w] then praised = true end
	end
	return praised
end

function DR.HearThank(text, sender)
	if locked() then return false end
	local s, raw = W.Str(sender), W.Str(text)
	if not s or not raw then return false end
	local key = W.Key(s)
	local me = W.myKey or W.Key(W.Me())
	if not key or key == me then return false end
	local paid = recentPaid[key]
	local okWindow = false
	if paid then
		local dt = now() - paid
		okWindow = dt >= 0 and dt <= THANKS_WINDOW
	else
		local c = findCustomer(s)
		local cPaid = c and tonumber(c.paidAt)
		if cPaid then
			local payee = DR.PayeeKey and DR.PayeeKey(c) or nil
			local isMine = (c.cashier == nil or c.cashier == me) and (payee == nil or payee == me)
			if isMine then
				local gt = type(W.Now) == "function" and W.Now() or GetTime()
				local dt = gt - cPaid
				okWindow = dt >= 0 and dt <= THANKS_WINDOW
			end
		end
	end
	if not okWindow then return false end
	if type(DR.Classify) == "function" and DR.Classify(raw) == "request" and not looksLikeThank(raw) then return false end
	return DR.LogThankYou(s, raw)
end

-- gold counted from a hand mark, per ride row, still to be covered by a later trade (HUNT-45)
local handPaid = setmetatable({}, { __mode = "k" })

-- DRIVE_PAID: name, copper, tip, cashierKey, mine, how ("t" traded | "m" by hand), price
-- (A keeps DR.session; D keeps the lifetime stats and the log lines)
W.Listen("DRIVE_PAID", function(name, copper, tip, cashierKey, mine, how, price)
	if locked() then return end
	copper = copperOf(copper)
	tip = copperOf(tip)
	local c = findCustomer(name)
	if price == nil and c then price = c.price end
	local byHand = how == "m"
	local payee = c and DR.PayeeKey and DR.PayeeKey(c) or nil
	local me = W.myKey or W.Key(W.Me())
	-- marked paid for the summoner who got the gold (no Wuber there): their ride and their gold, not mine
	local theirs = mine and byHand and payee and payee ~= me
	local st = stats()
	if mine and st and not theirs then
		local pk = W.Key(name)
		if pk then recentPaid[pk] = now() end
		-- a ride marked paid by hand counts its gold too; a later trade for the same ride only counts
		-- what the hand mark did not already cover (HUNT-45)
		local credit = copper
		if c and byHand then
			handPaid[c] = (handPaid[c] or 0) + copper
		elseif c and handPaid[c] then
			local cover = math.min(handPaid[c], copper)
			handPaid[c] = handPaid[c] - cover
			credit = copper - cover
			if handPaid[c] <= 0 then handPaid[c] = nil end
		end
		st.copper = st.copper + credit
		if not byHand then st.tips = st.tips + tip end
	end
	if theirs then
		DR.LogTeamRide(copper > 0 and copper or copperOf(price), (c and c.name) or name, payee, payee)
	elseif mine then
		DR.LogRide(copper, (c and c.name) or name, byHand and "m" or "t", price)
	else
		DR.LogTeamRide(copper, (c and c.name) or name, cashierKey, payee)
	end
end)

-- a ride counts once, when its rider reaches "paid" (on the cashier's account for the lifetime),
-- or, for a rider who left the group a moment ago and then paid in full (a row that never reaches
-- "paid"), when Drive.Queue counts it in the session (DR.CountRide)
local counted = setmetatable({}, { __mode = "k" })
local function countRide(c)
	if type(c) ~= "table" or counted[c] or locked() then return end
	counted[c] = true
	local me = W.Key(W.Me())
	local cashier = c.cashier and W.Key(c.cashier)
	if cashier == nil or cashier == me then
		local st = stats()
		if st then st.rides = st.rides + 1 end
	end
	changed()
end
function DR.CountRide(c) countRide(c) end
W.Listen("DRIVE_STATE", function(c, was)
	if type(c) ~= "table" then return end
	-- the same row back below paid is a new ride (a repeat rider): it counts again
	if counted[c] and DR.Rank and DR.Rank(c.state) < DR.Rank("paid") then counted[c] = nil handPaid[c] = nil end
	if c.state ~= "paid" then return end
	countRide(c)
end)

-- "Reset counts" (Earnings): the lifetime and session counts, not the log.
-- (decisions N) Returns what it took away, { ever = { rides, copper, tips }, session = { ... }, n = how many of the six
-- were not zero }, for DR.RestoreStats (Earnings' Undo).
function DR.ResetStats()
	local st = stats()
	local s = session()
	local removed = { ever = { rides = 0, copper = 0, tips = 0 }, session = { rides = s.rides, copper = s.copper, tips = s.tips }, n = 0 }
	if st then
		removed.ever = { rides = st.rides, copper = st.copper, tips = st.tips }
		st.rides, st.copper, st.tips = 0, 0, 0
	end
	for _, part in ipairs({ removed.ever, removed.session }) do
		for _, k in ipairs({ "rides", "copper", "tips" }) do if part[k] ~= 0 then removed.n = removed.n + 1 end end
	end
	s.rides, s.copper, s.tips = 0, 0, 0
	changed()
	return removed
end

-- (decisions N) Undo of DR.ResetStats: adds back exactly what it took away (a ride counted since stays counted).
function DR.RestoreStats(removed)
	if type(removed) ~= "table" then return false end
	local st, s = stats(), session()
	for _, k in ipairs({ "rides", "copper", "tips" }) do
		if st and type(removed.ever) == "table" then st[k] = st[k] + (tonumber(removed.ever[k]) or 0) end
		if type(removed.session) == "table" then s[k] = s[k] + (tonumber(removed.session[k]) or 0) end
	end
	changed()
	return true
end

function DR.Stats()
	local st, s = stats() or { rides = 0, copper = 0, tips = 0 }, session()
	return { rides = st.rides, copper = st.copper, tips = st.tips }, { rides = s.rides, copper = s.copper, tips = s.tips }
end

---------------------------------------------------------------------------
-- The summon time (FEAT-01): how long a ready driver's summon takes, request to arrival
---------------------------------------------------------------------------
-- W.db.drive.summons = { { total = s, cast = s }, ... }, newest last, at most 20: whole seconds from
-- the rider's request to their arrival, and from the cast start to the arrival, of a ride this window
-- saw whole. The markers on the rider's row: c.sumAt = GetTime() at the DRIVE_STATE to "queued" (the
-- moment they asked; a lead listed earlier counts from then), set only while the driver was ready
-- (selling, not paused, no ride under way, nobody queued ahead); c.castAt (the CAST fact); c.sumArr =
-- c.arrivedAt when this window saw them arrive (DR.QueueTick sets it before the state; a crew window's
-- ST has none yet); c.sumHand = a payment marked by hand. A ride counts once, at "paid", when request
-- <= cast <= arrival, it was summoned (tries, not walked), paid by trade and still selling (raid
-- summons are no rides). A row back after a /reload has no c.sumAt (never saved): it gives nothing.
-- While the test addon's test mode is on (DR.SimHooks is set) the cast and the arrival are stood in
-- for: no request is marked and nothing is added, so a ride that crosses the mode gives nothing too.
local SUMMON = { KEEP = 20, MIN = 3, MAX = 900 }

local function summonReady(c)
	if DR.SimHooks ~= nil then return false end
	if not (DR.Selling and DR.Selling()) or type(DR.Busy) ~= "function" then return false end
	if DR.IsPaused and DR.IsPaused() then return false end
	if DR.Busy() then return false end
	for _, other in pairs(DR.customers or {}) do
		if other ~= c and other.state == "queued" then return false end
	end
	return true
end

local function addSummon(total, cast)
	total, cast = math.floor(total + 0.5), math.floor(cast + 0.5)
	if total < 1 or total > SUMMON.MAX or cast < 0 or cast > total then return end
	local d = driveDB()
	if not d then return end
	if type(d.summons) ~= "table" then d.summons = {} end
	local list = d.summons
	list[#list + 1] = { total = total, cast = cast }
	while #list > SUMMON.KEEP do table.remove(list, 1) end
	changed()
end

W.Listen("DRIVE_PAID", function(name, copper, tip, cashierKey, mine, how)
	if how ~= "m" then return end
	local c = findCustomer(name)
	if c then c.sumHand = true end
end)

W.Listen("DRIVE_STATE", function(c, was)
	if type(c) ~= "table" or not DR.Rank then return end
	local rank, wasRank, paid = DR.Rank(c.state), DR.Rank(was), DR.Rank("paid")
	-- a new row, a lead, or the row back for another ride: no marks from before
	if was == nil or was == "lead" or was == "done" or (wasRank >= paid and rank < paid) then
		c.sumAt, c.sumArr, c.sumHand = nil, nil, nil
	end
	if c.state == "queued" then
		c.sumAt, c.sumArr, c.sumHand = nil, nil, nil
		if W.loggedIn and not locked() and summonReady(c) then c.sumAt = GetTime() end
	elseif c.state == "arrived" then
		local at = tonumber(c.arrivedAt)
		c.sumArr = (at and not c.walked and wasRank < rank) and at or nil
	elseif c.state == "paid" and c.sumAt then
		local req, cast, arr = c.sumAt, tonumber(c.castAt), c.sumArr
		c.sumAt = nil
		if DR.SimHooks ~= nil then return end
		if not (cast and arr) or c.sumHand or c.walked or (tonumber(c.tries) or 0) < 1 then return end
		if req > cast or cast > arr or locked() or not (DR.Selling and DR.Selling()) then return end
		addSummon(arr - req, arr - cast)
	end
end)

-- The middle value of a list of numbers (sorted in place); with an even count the mean of the two middle ones.
local function median(list)
	table.sort(list)
	local n = #list
	if n % 2 == 1 then return list[(n + 1) / 2] end
	return (list[n / 2] + list[n / 2 + 1]) / 2
end

-- The usual summon of the kept rides (the last 20), whole seconds: total (request to arrival), cast (cast start to
-- arrival), count; total and cast are nil until there are 3. (2.6.0) The median of each, not the mean: one slow
-- ride no longer drags "Usually about 45 sec" up. The name and D field 21 stay as they were. Never a made-up number.
function DR.SummonAvg()
	local d = driveDB()
	local list = (d and type(d.summons) == "table") and d.summons or {}
	local totals, casts = {}, {}
	for i = math.max(1, #list - SUMMON.KEEP + 1), #list do
		local s = list[i]
		local t = type(s) == "table" and tonumber(s.total) or nil
		local k = type(s) == "table" and tonumber(s.cast) or nil
		if t and k and t >= 1 and t <= SUMMON.MAX and k >= 0 and k <= t then
			totals[#totals + 1], casts[#casts + 1] = t, k
		end
	end
	local n = #totals
	if n < SUMMON.MIN then return nil, nil, n end
	return math.floor(median(totals) + 0.5), math.floor(median(casts) + 0.5), n
end

---------------------------------------------------------------------------
-- The careful record (2.4, p2): auto-invites sent and those marked wrong
---------------------------------------------------------------------------

local function careful(write)
	local d = driveDB()
	if not d then return nil end
	local k = d.careful
	if type(k) ~= "table" then
		if not write then return nil end
		k = { auto = 0, wrong = 0 }
		d.careful = k
	end
	local a = math.max(0, math.floor(tonumber(k.auto) or 0))
	local w = math.max(0, math.floor(tonumber(k.wrong) or 0))
	if write then k.auto, k.wrong = a, w end
	return k, a, w
end

local function bumpCareful(field)
	if DR.SimHooks ~= nil then return end -- the test addon's pretend rides are no part of the record
	local k = careful(true)
	if not k then return end
	k[field] = k[field] + 1
	changed()
end

function DR.CountAuto(c) bumpCareful("auto") end
function DR.CountWrong(c) bumpCareful("wrong") end

function DR.AutoRecord()
	local k, a, w = careful(false)
	if not k then return 0, 0 end
	return a, w
end

function DR.AutoRecordText()
	local auto, wrong = DR.AutoRecord()
	if auto <= 0 then return nil end
	-- (one whole key for each count form: "1 auto-invite · 0 wrong", "2 auto-invites · 1 wrong")
	return W.Plural(auto, "%d auto-invite · %d wrong", "%d auto-invites · %d wrong", wrong)
end

---------------------------------------------------------------------------
-- Reading
---------------------------------------------------------------------------

-- local midnight of today
local function midnight(t)
	local d = date("*t", t)
	return t - (d.hour * 3600 + d.min * 60 + d.sec)
end

-- `days`: "today" (or 0, or 1) = since local midnight; else the last N days.
local function sinceOf(days)
	local t = now()
	if days == nil or days == "today" or tonumber(days) == nil or tonumber(days) <= 1 then return midnight(t) end
	return t - math.floor(tonumber(days)) * 86400
end
DR.LogSince = sinceOf

-- each ride line: at, copper, name, dest, how, price (price 0 when an old line has none)
local function eachRide(list, since, fn)
	for _, line in ipairs(list) do
		local at, copper, rest = tostring(line):match("^(%d+),(%d+),(.*)$")
		at = tonumber(at)
		if at and at >= since then
			local parts = {}
			for f in (rest .. ","):gmatch("([^,]*),") do parts[#parts + 1] = f end
			fn(at, tonumber(copper) or 0, parts)
		end
	end
end

local function tipOf(copper, parts)
	local price = tonumber(parts[4] or "")
	if not price or price <= 0 then return 0 end
	return math.max(0, copper - price)
end

-- Totals since `since` (epoch seconds). scope "me" (default): this account's payments;
-- "crew": the crew's payments too (team lines).
function DR.LogTotals(since, scope)
	local l = log()
	local t = { copper = 0, tips = 0, rides = 0, asks = 0, match = 0, open = 0, wreq = 0, wdec = 0, rivals = 0 }
	if not l then return t end
	since = tonumber(since) or 0
	eachRide(l.rides, since, function(_, copper, parts)
		t.copper, t.rides = t.copper + copper, t.rides + 1
		t.tips = t.tips + tipOf(copper, parts)
	end)
	if scope == "crew" then
		eachRide(l.team, since, function(_, copper)
			t.copper, t.rides = t.copper + copper, t.rides + 1
		end)
	end
	for _, line in ipairs(l.asks) do
		local at, want = tostring(line):match("^(%d+),(%a+),")
		if at and tonumber(at) >= since then
			t.asks = t.asks + 1
			if want == "match" then t.match = t.match + 1 end
		end
	end
	local from = hourKey(since)
	for _, k in ipairs({ "open", "wreq", "wdec" }) do
		for hk, m in pairs(l[k]) do
			if tostring(hk) >= from then t[k] = t[k] + (tonumber(m) or 0) end
		end
	end
	for hk, m in pairs(l.rivals) do
		if tostring(hk) >= from then t.rivals = math.max(t.rivals, tonumber(m) or 0) end
	end
	return t
end

local function hourOf(at) return tonumber(date("%H", at)) end
local function wdayOf(at) return tonumber(date("%w", at)) end -- 0 = Sunday

-- By hour of day (0..23, local) over the period: gold, rides, open minutes, asks.
function DR.Hours(days, scope)
	local out = {}
	for h = 0, 23 do out[h] = { copper = 0, rides = 0, open = 0, asks = 0 } end
	local l = log()
	if not l then return out end
	local since = sinceOf(days)
	local function ride(at, copper)
		local b = out[hourOf(at)]
		b.copper, b.rides = b.copper + copper, b.rides + 1
	end
	eachRide(l.rides, since, ride)
	if scope == "crew" then eachRide(l.team, since, ride) end
	for _, line in ipairs(l.asks) do
		local at = tonumber(tostring(line):match("^(%d+),"))
		if at and at >= since then
			local b = out[hourOf(at)]
			b.asks = b.asks + 1
		end
	end
	local from = hourKey(since)
	for hk, m in pairs(l.open) do
		hk = tostring(hk)
		if hk >= from then
			local h = tonumber(hk:sub(9, 10))
			if out[h] then out[h].open = out[h].open + (tonumber(m) or 0) end
		end
	end
	return out
end

-- weekday+hour slots over the period: { [wday*24+hour] = { wday, hour, copper, rides, open, asks } }
local function slots(days, scope)
	local l = log()
	local out = {}
	if not l then return out end
	local since = sinceOf(days)
	local function slot(wday, hour)
		local i = wday * 24 + hour
		local s = out[i]
		if not s then
			s = { wday = wday, hour = hour, copper = 0, rides = 0, open = 0, asks = 0, closedAsks = 0 }
			out[i] = s
		end
		return s
	end
	local function ride(at, copper)
		local s = slot(wdayOf(at), hourOf(at))
		s.copper, s.rides = s.copper + copper, s.rides + 1
	end
	eachRide(l.rides, since, ride)
	if scope == "crew" then eachRide(l.team, since, ride) end
	for _, line in ipairs(l.asks) do
		local at = tonumber(tostring(line):match("^(%d+),"))
		if at and at >= since then
			local s = slot(wdayOf(at), hourOf(at))
			s.asks = s.asks + 1
			if (tonumber(l.open[hourKey(at)]) or 0) <= 0 then s.closedAsks = s.closedAsks + 1 end -- nobody open that hour
		end
	end
	local from = hourKey(since)
	for hk, m in pairs(l.open) do
		local at = tostring(hk) >= from and keyTime(hk)
		if at then
			local s = slot(wdayOf(at), hourOf(at))
			s.open = s.open + (tonumber(m) or 0)
		end
	end
	return out
end

local ENOUGH = 30 -- open minutes a slot needs before its rate means anything
local BUSY_SOON_DAYS = 28
local BUSY_SOON_MIN_DAYS = 3
local BUSY_SOON_MIN_RATE = 2
local BUSY_SOON_RATIO = 1.5

local function isWeekend(wday) return wday == 0 or wday == 6 end

-- (2.6.3, 263-D11) Minutes until the coming hour when the driver's own log shows it gets busy:
-- same coming hour and weekday/weekend in the last 28 days with >=3 days of >=30 min watched,
-- >=2 asks or requests per watched hour, and >=1.5x the current hour's rate. Returns nil otherwise.
function DR.BusySoon()
	local l = log()
	if not l then return nil end
	local t = now()
	local curH, curW = hourOf(t), wdayOf(t)
	local curM = tonumber(date("%M", t)) or 0
	local tNext = t + 3600
	local nextH, nextW = hourOf(tNext), wdayOf(tNext)
	local curWk, nextWk = isWeekend(curW), isWeekend(nextW)
	local since = t - BUSY_SOON_DAYS * 86400
	local from = hourKey(since)

	local asksByHk = {}
	for _, line in ipairs(l.asks or {}) do
		local at = tonumber(tostring(line):match("^(%d+),"))
		if at and at >= since then
			local hk = hourKey(at)
			asksByHk[hk] = (asksByHk[hk] or 0) + 1
		end
	end

	local seenKeys = {}
	for hk in pairs(l.seen or {}) do
		hk = tostring(hk)
		if hk >= from then seenKeys[hk] = true end
	end
	for hk in pairs(l.open or {}) do
		hk = tostring(hk)
		if hk >= from then seenKeys[hk] = true end
	end

	local nextDays, nextMin, nextEvents = 0, 0, 0
	local curMin, curEvents = 0, 0
	for hk in pairs(seenKeys) do
		local at = keyTime(hk)
		if at and at >= since then
			local h, w = hourOf(at), wdayOf(at)
			local wk = isWeekend(w)
			local watched = math.max(tonumber(l.seen and l.seen[hk]) or 0, tonumber(l.open and l.open[hk]) or 0)
			local ev = (asksByHk[hk] or 0) + (tonumber(l.wreq and l.wreq[hk]) or 0)
			if h == nextH and wk == nextWk and watched >= ENOUGH then
				nextDays = nextDays + 1
				nextMin = nextMin + watched
				nextEvents = nextEvents + ev
			end
			if h == curH and wk == curWk and watched > 0 then
				curMin = curMin + watched
				curEvents = curEvents + ev
			end
		end
	end

	if nextDays < BUSY_SOON_MIN_DAYS or nextMin <= 0 then return nil end
	local nextRate = nextEvents / (nextMin / 60)
	if nextRate < BUSY_SOON_MIN_RATE then return nil end
	local curRate = curMin > 0 and (curEvents / (curMin / 60)) or 0
	if nextRate + 1e-9 < BUSY_SOON_RATIO * curRate then return nil end
	local mins = 60 - curM
	if mins < 1 then mins = 1 elseif mins > 60 then mins = 60 end
	return mins
end

local srvFn, srvAt, srvVal
local function serverNow()
	local fn = rawget(_G, "GetServerTime")
	if type(fn) == "function" then
		local t
		if type(time) == "function" then
			local ok, v = pcall(time)
			if ok and type(v) == "number" then t = v end
		end
		if t and srvFn == fn and srvAt and t >= srvAt and t - srvAt < 60 then
			return srvVal + (t - srvAt)
		end
		local ok, v = pcall(fn)
		if ok and type(v) == "number" then
			if t then srvFn, srvAt, srvVal = fn, t, v end
			return v
		end
	end
	return now()
end

local function serverDayNum(sec)
	return math.floor((tonumber(sec) or serverNow()) / 86400)
end

-- (2.6.3, 263-D12) Current server day index (server epoch day), or the day of `sec`.
function DR.ServerDay(sec)
	return serverDayNum(sec)
end

-- (2.6.3, 263-D12) Consecutive server days with at least one paid fare (copper > 0).
-- Returns streakDays, hasToday (true when today has a paid fare; false when the streak
-- ended yesterday and one fare today keeps it; 0, false when yesterday was missed).
local streakCache
function DR.Streak(atSec)
	local l = log()
	if not l then return 0, false end
	local today = serverDayNum(atSec)
	local nr, nt = #l.rides, #l.team
	local lr, lt = l.rides[nr], l.team[nt]
	local c = streakCache
	if c and c.l == l and c.today == today and c.nr == nr and c.nt == nt and c.lr == lr and c.lt == lt then
		return c.n, c.hasToday
	end
	local paidDays = {}
	local function mark(at, copper)
		if copper > 0 then
			local d = serverDayNum(at)
			if d <= today then paidDays[d] = true end
		end
	end
	eachRide(l.rides, 0, mark)
	eachRide(l.team, 0, mark)
	local hasToday = paidDays[today] == true
	local start = hasToday and today or (today - 1)
	local n = 0
	if paidDays[start] then
		local d = start
		while paidDays[d] do
			n = n + 1
			d = d - 1
		end
	end
	streakCache = { l = l, today = today, nr = nr, nt = nt, lr = lr, lt = lt, n = n, hasToday = hasToday }
	return n, hasToday
end

-- (2.6.3, 263-D12) Paid rides logged on the current server day (this account and crew).
local tonightCache
function DR.TonightRides(atSec)
	local l = log()
	if not l then return 0 end
	local today = serverDayNum(atSec)
	local nr, nt = #l.rides, #l.team
	local lr, lt = l.rides[nr], l.team[nt]
	local c = tonightCache
	if c and c.l == l and c.today == today and c.nr == nr and c.nt == nt and c.lr == lr and c.lt == lt then
		return c.n
	end
	local n = 0
	local since = today * 86400
	local function count(at, copper)
		if copper > 0 and serverDayNum(at) == today then n = n + 1 end
	end
	eachRide(l.rides, since, count)
	eachRide(l.team, since, count)
	tonightCache = { l = l, today = today, nr = nr, nt = nt, lr = lr, lt = lt, n = n }
	return n
end

-- (2.6.4, 06b) All-time and current-shift paid rides from this account's own log (account-wide, like trips).
local helpedCache
function DR.RidersHelped()
	local l = log()
	if not l then return 0, 0 end
	local sh = l.shift
	local openShift = type(sh) == "table" and tonumber(sh.start) and not sh.stop
	local shiftStart = openShift and tonumber(sh.start) or nil
	local nr = #l.rides
	local lr = l.rides[nr]
	local c = helpedCache
	if c and c.l == l and c.nr == nr and c.lr == lr and c.shiftStart == shiftStart then
		return c.total, c.tonight
	end
	local total, tonight = 0, 0
	for i = 1, nr do
		local line = l.rides[i]
		local at, copper = tostring(line):match("^(%d+),(%d+),")
		copper = tonumber(copper) or 0
		if copper > 0 then
			total = total + 1
			if shiftStart then
				at = tonumber(at)
				if at and at >= shiftStart then tonight = tonight + 1 end
			end
		end
	end
	helpedCache = { l = l, nr = nr, lr = lr, shiftStart = shiftStart, total = total, tonight = tonight }
	return total, tonight
end

-- (2.6.3, 263-D12) True when tonight's paid total strictly beats every earlier server day
-- in the log (requires at least one earlier paid day in the log).
function DR.IsBestNight(sum)
	local l = log()
	if not l then return false end
	local refSec = (type(sum) == "table" and tonumber(sum.stop)) or serverNow()
	local today = serverDayNum(refSec)
	local byDay = {}
	local function add(at, copper)
		if copper > 0 then
			local d = serverDayNum(at)
			if d <= today then byDay[d] = (byDay[d] or 0) + copper end
		end
	end
	eachRide(l.rides, 0, add)
	eachRide(l.team, 0, add)
	local todayCopper = byDay[today] or 0
	if type(sum) == "table" then
		local sc = (tonumber(sum.copper) or 0) + (tonumber(sum.crewCopper) or 0)
		if sc > todayCopper then todayCopper = sc end
	end
	if todayCopper <= 0 then return false end
	local prevBest, hasPrev = 0, false
	for d, c in pairs(byDay) do
		if d ~= today and c > 0 then
			hasPrev = true
			if c > prevBest then prevBest = c end
		end
	end
	return hasPrev and todayCopper > prevBest
end

-- (2.6.3, 08c) All-time totals and best shift (highest-earning calendar day) from the log.
-- scope "me" (default): this account's rides; "crew": includes team lines.
-- Returns { copper, rides, bestCopper, bestAt } (bestCopper = 0, bestAt = nil when no paid rides).
function DR.EarningsRecords(scope)
	local l = log()
	local out = { copper = 0, rides = 0, bestCopper = 0, bestAt = nil }
	if not l then return out end
	local byDay = {}
	local function add(at, copper)
		out.copper = out.copper + copper
		out.rides = out.rides + 1
		if copper > 0 then
			local dk
			if type(date) == "function" then
				local ok, k = pcall(date, "%Y%m%d", at)
				if ok and type(k) == "string" then dk = k end
			end
			dk = dk or tostring(math.floor(at / 86400))
			local d = byDay[dk]
			if not d then
				d = { copper = 0, at = at }
				byDay[dk] = d
			end
			d.copper = d.copper + copper
			if at > d.at then d.at = at end
		end
	end
	eachRide(l.rides, 0, add)
	if scope == "crew" then eachRide(l.team, 0, add) end
	for _, d in pairs(byDay) do
		if d.copper > out.bestCopper or (d.copper == out.bestCopper and out.bestAt and d.at > out.bestAt) then
			out.bestCopper = d.copper
			out.bestAt = d.at
		end
	end
	return out
end

-- The best weekday+hour slots by gold per open hour (at least 30 open minutes):
-- { { wday, hour, perHour, rides, open } }, best first.
function DR.BestHours(days, n)
	local list = {}
	for _, s in pairs(slots(days)) do
		if s.open >= ENOUGH then
			list[#list + 1] = { wday = s.wday, hour = s.hour, perHour = math.floor(s.copper / (s.open / 60) + 0.5), rides = s.rides, open = s.open }
		end
	end
	table.sort(list, function(a, b)
		if a.perHour ~= b.perHour then return a.perHour > b.perHour end
		if a.wday ~= b.wday then return a.wday < b.wday end
		return a.hour < b.hour
	end)
	local out = {}
	for i = 1, math.min(n or 3, #list) do out[i] = list[i] end
	return out
end

-- Slots where buyers asked while you were closed (asks in an hour with no open minutes) and
-- you were open under 30 minutes in all ("try these"): { { wday, hour, asks, open } }, most asks first.
function DR.TryHours(days, n)
	local list = {}
	for _, s in pairs(slots(days)) do
		if s.closedAsks > 0 and s.open < ENOUGH then
			list[#list + 1] = { wday = s.wday, hour = s.hour, asks = s.closedAsks, open = s.open, perHour = 0, rides = s.rides }
		end
	end
	table.sort(list, function(a, b)
		if a.asks ~= b.asks then return a.asks > b.asks end
		if a.wday ~= b.wday then return a.wday < b.wday end
		return a.hour < b.hour
	end)
	local out = {}
	for i = 1, math.min(n or 3, #list) do out[i] = list[i] end
	return out
end

DR.WDAYS = { [0] = "Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat" }

-- The in-game heatmap (2.2, review #28): a 7 x 24 grid over the last `days` days (default 28,
-- at most the 120 the log keeps). grid[wday][hour] (wday 0 = Sunday as DR.WDAYS, hour 0..23,
-- local time) = { wday, hour, copper, rides, open (minutes), asks, perHour (copper per open
-- hour, nil under 30 open minutes) }. Also grid.max (the best perHour), grid.days, grid.copper.
-- scope "crew" adds the crew's payments (team lines).
function DR.Heatmap(days, scope)
	days = math.max(1, math.min(MAX_DAYS, math.floor(tonumber(days) or 28)))
	local grid = { days = days, max = 0, copper = 0, rides = 0 }
	for wd = 0, 6 do
		grid[wd] = {}
		for h = 0, 23 do grid[wd][h] = { wday = wd, hour = h, copper = 0, rides = 0, open = 0, asks = 0 } end
	end
	for _, sl in pairs(slots(days, scope)) do
		local cell = grid[sl.wday] and grid[sl.wday][sl.hour]
		if cell then
			cell.copper, cell.rides, cell.open, cell.asks = sl.copper, sl.rides, sl.open, sl.asks
			grid.copper, grid.rides = grid.copper + sl.copper, grid.rides + sl.rides
			if sl.open >= ENOUGH then
				cell.perHour = math.floor(sl.copper / (sl.open / 60) + 0.5)
				if cell.perHour > grid.max then grid.max = cell.perHour end
			end
		end
	end
	return grid
end

-- How many rides `name` took with this window before (2.2, review #19: the queue row's "3rd
-- ride with you"). Paid rides in the log (this window's and, with a crew, the crew's lines),
-- by key; two payments of one ride (a short trade, then the rest) are one ride. The ride going
-- on now is not counted: lines from after the rider joined this queue are left out.
local rideIndex -- [key] = { sorted times }; rebuilt after the log changes
W.Listen("DRIVE_LOG", function()
	rideIndex = nil
	streakCache = nil
	tonightCache = nil
	helpedCache = nil
end)

local function indexRides()
	local l = log()
	local idx = {}
	if not l then return idx end
	for _, list in ipairs({ l.rides, l.team }) do
		for _, line in ipairs(list) do
			local at, name = tostring(line):match("^(%d+),%d+,([^,]*)")
			local k = name and name ~= "" and W.Key(name)
			if k then
				local t = idx[k]
				if not t then
					t = {}
					idx[k] = t
				end
				t[#t + 1] = tonumber(at)
			end
		end
	end
	for _, t in pairs(idx) do table.sort(t) end
	return idx
end

local ONE_RIDE = 1800 -- payments this close together are one ride

function DR.RideCount(name)
	local k = type(name) == "string" and W.Key(name)
	if not k then return 0 end
	rideIndex = rideIndex or indexRides()
	local times = rideIndex[k]
	if not times then return 0 end
	local c = DR.customers and DR.customers[k]
	local before = c and tonumber(c.since) or nil
	if c and not before then before = now() - ONE_RIDE end -- (restored after a /reload)
	local n, last = 0, nil
	for _, at in ipairs(times) do
		if before and at >= before then break end
		if not last or at - last > ONE_RIDE then n = n + 1 end
		last = at
	end
	return n, last
end

-- A rider's first sight in this window, in log time (RideCount leaves their ride out).
W.Listen("DRIVE_STATE", function(c, was)
	-- (not while logging in: a customer restored then keeps no stamp, so the /reload fallback applies)
	if type(c) == "table" and was == nil and not c.since and W.loggedIn then c.since = now() end
end)

-- The shift: from opening (selling) to closing. DR.ShiftSummary() (2.2, review #20: the
-- card when the driver closes) -> { start, stop, open (seconds), rides, copper, tips,
-- crewRides, crewCopper, bestHour (0..23 or nil), bestCopper }, or nil before any shift.
-- After closing it describes the shift that just ended; while open, the shift so far.
local function shiftDB()
	local l = log()
	if not l then return nil end
	if type(l.shift) ~= "table" then l.shift = {} end
	return l.shift
end

local function selling()
	local fn = DR.Selling or DR.IsOpen
	if not fn then return false end
	local ok, on = pcall(fn)
	return ok and on == true
end

local function pausedNow()
	local fn = DR.IsPaused
	if not fn then return false end
	local ok, p = pcall(fn)
	return ok and p == true
end

local function shiftCheck()
	local sh = shiftDB()
	if not sh or locked() then return end
	local on, t = selling(), now()
	if on and not (sh.start and not sh.stop) then
		sh.start, sh.stop, sh.seen = t, nil, t
		sh.pausedSecs, sh.pauseAt = 0, nil
	elseif on and t - (tonumber(sh.seen) or sh.start) > 120 then
		-- the game was shut while open and this is hours later: the old shift ended when it was
		-- last seen open; a fresh one starts now (the offline hours are not open time)
		sh.start, sh.stop, sh.seen = t, nil, t
		sh.pausedSecs, sh.pauseAt = 0, nil
	elseif on then
		sh.seen = t
		-- time spent paused inside the shift does not count as open
		if pausedNow() then
			sh.pauseAt = sh.pauseAt or t
		elseif sh.pauseAt then
			sh.pausedSecs = (tonumber(sh.pausedSecs) or 0) + math.max(0, t - sh.pauseAt)
			sh.pauseAt = nil
		end
	elseif sh.start and not sh.stop then
		-- closed: now, or when it was last seen open (the game was shut while open)
		local seen = tonumber(sh.seen) or sh.start
		sh.stop = (t - seen > 120) and seen or t
	end
end
DR.ShiftCheck = shiftCheck
W.Listen("SETTINGS", function(what)
	if what == nil or what == "drive" or what == "paused" then shiftCheck() end
end)

function DR.ShiftSummary()
	shiftCheck()
	local sh = shiftDB()
	local l = log()
	if not (sh and l and sh.start) then return nil end
	local start, stop = sh.start, sh.stop or now()
	local out = { start = start, stop = stop, open = 0, rides = 0, copper = 0, tips = 0,
		crewRides = 0, crewCopper = 0, bestCopper = 0 }
	local paused = tonumber(sh.pausedSecs) or 0
	if sh.pauseAt then paused = paused + math.max(0, stop - sh.pauseAt) end
	out.open = math.max(0, stop - start - paused)
	local byHour = {}
	local function inShift(at) return at >= start and at <= stop end
	eachRide(l.rides, start, function(at, copper, parts)
		if inShift(at) then
			out.rides, out.copper = out.rides + 1, out.copper + copper
			out.tips = out.tips + tipOf(copper, parts)
			local h = hourOf(at)
			byHour[h] = (byHour[h] or 0) + copper
		end
	end)
	eachRide(l.team, start, function(at, copper)
		if inShift(at) then
			out.crewRides, out.crewCopper = out.crewRides + 1, out.crewCopper + copper
			local h = hourOf(at)
			byHour[h] = (byHour[h] or 0) + copper
		end
	end)
	for h, copper in pairs(byHour) do
		if copper > out.bestCopper or (copper == out.bestCopper and out.bestHour and h < out.bestHour) then
			out.bestHour, out.bestCopper = h, copper
		end
	end
	return out
end

-- /wuber drive log: this account's takings today and over seven days.
function DR.LogReport()
	for _, row in ipairs({ { "today", "today" }, { W.L["last 7 days"], 7 } }) do
		local s = DR.LogTotals(sinceOf(row[2]))
		local hours = s.open / 60
		-- no takings read 0c, never W.Money's "free"
		local function pay(c) return math.floor((tonumber(c) or 0) + 0.5) > 0 and W.Money(c) or "0c" end
		local rate = hours >= 0.1 and (" = " .. W.Lf("%s per open hour", pay(s.copper / hours))) or ""
		W.Print(W.Lf("%s, this window: %d rides, %s in %.1f open hours%s; %d riders seen (%d for %s).", row[1], s.rides,
			pay(s.copper), hours, rate, s.asks, s.match, destNow() ~= "" and destNow() or W.L["your place"]))
	end
	W.Print(W.L["The heatmap (gold per open hour, by weekday and hour) is in the Drive tab: Earnings."])
end

---------------------------------------------------------------------------
-- Login: prune, and a ticker in case the engine's own tick isn't running
---------------------------------------------------------------------------

-- An hourly map keeps its last MAX_DAYS days, and never more than MAX_HOURS keys.
local function prune(map)
	local oldest = hourKey(now() - MAX_DAYS * 86400)
	local keys = {}
	for k in pairs(map) do
		local hk = tostring(k)
		if hk < oldest or not hk:match("^%d%d%d%d%d%d%d%d%d%d$") then map[k] = nil else keys[#keys + 1] = hk end
	end
	if #keys <= MAX_HOURS then return end
	table.sort(keys)
	for i = 1, #keys - MAX_HOURS do map[keys[i]] = nil end
end

local function serverTzOffset()
	local fn = rawget(_G, "GetGameTime")
	if type(fn) ~= "function" or type(date) ~= "function" then return 0 end
	local ok, sh, sm = pcall(fn)
	sh, sm = tonumber(sh), tonumber(sm)
	if not (ok and sh and sm) then return 0 end
	local t = now()
	local lh, lm = tonumber(date("%H", t)), tonumber(date("%M", t))
	if not (lh and lm) then return 0 end
	local diff = ((sh * 60 + sm) - (lh * 60 + lm)) % 1440
	if diff > 720 then diff = diff - 1440 end
	return diff * 60
end

local function openCount(open)
	if type(open) ~= "table" then return 0 end
	local n = 0
	for _, v in pairs(open) do if (tonumber(v) or 0) > 0 then n = n + 1 end end
	return n
end

-- (2.6.4, step 06a) Driver medal stats read from the account's own log (nothing sent).
function DR.MedalStats()
	local l = log()
	if not l then
		return { paidRides = 0, hasShift = false, maxShift = 0, hasTip = false, fiveStars = false,
			riders = 0, nightShift = false, farPost = false, places = 0, rushHour = false }
	end
	local rides = type(l.rides) == "table" and l.rides or {}
	local ratings = type(l.ratings) == "table" and l.ratings or {}
	local sh = type(l.shift) == "table" and l.shift or nil
	local shStart = sh and tonumber(sh.start) or nil
	local shStop = shStart and tonumber(sh.stop) or nil
	local offset = serverTzOffset()
	local ridesN, lastRide = #rides, rides[#rides]
	local ratingsN, lastRating = #ratings, ratings[#ratings]
	local c = medalCache
	if c and c.l == l and c.ver == medalVer and c.ridesN == ridesN and c.lastRide == lastRide
		and c.ratingsN == ratingsN and c.lastRating == lastRating
		and c.sh == sh and c.shStart == shStart and c.shStop == shStop and c.offset == offset
		and (c.out.hasShift or c.openN == openCount(l.open)) then
		return c.out
	end
	local out = { paidRides = 0, hasShift = false, maxShift = 0, hasTip = false, fiveStars = false,
		riders = 0, nightShift = false, farPost = false, places = 0, rushHour = false }
	local shEnd = shStart and (shStop or now()) or nil
	local shiftPaid, openHourPaid = 0, false
	local riders, places, times = {}, {}, {}
	eachRide(rides, 0, function(at, copper, parts)
		if copper <= 0 then return end
		out.paidRides = out.paidRides + 1
		times[#times + 1] = at
		if not out.hasTip and tipOf(copper, parts) > 0 then out.hasTip = true end
		local rname = parts[1]
		if rname and rname ~= "" and W.Key then
			local rk = W.Key(rname)
			if rk and rk ~= "" and not riders[rk] then
				riders[rk] = true
				out.riders = out.riders + 1
			end
		end
		local place = parts[2]
		if place and place ~= "" then
			if not out.farPost and W.PlaceFamily then
				local fam = W.PlaceFamily(place)
				if fam ~= nil and fam ~= "city" then out.farPost = true end
			end
			if W.PlaceKey then
				local pk = W.PlaceKey(place)
				if pk and pk ~= "" and not places[pk] then
					places[pk] = true
					out.places = out.places + 1
				end
			end
		end
		if not out.nightShift and type(date) == "function" then
			local h = hourOf(at + offset)
			if h and h >= 0 and h < 5 then out.nightShift = true end
		end
		if shStart and at >= shStart and at <= shEnd then
			shiftPaid = shiftPaid + 1
		elseif not openHourPaid and type(l.open) == "table" and type(date) == "function"
			and (tonumber(l.open[hourKey(at)]) or 0) > 0 then
			openHourPaid = true
		end
	end)
	out.maxShift = shiftPaid
	out.hasShift = shiftPaid >= 1 or openHourPaid
	if #times >= 3 then
		table.sort(times)
		for i = 1, #times - 2 do
			if times[i + 2] - times[i] <= 1200 then out.rushHour = true break end
		end
	end
	for _, line in ipairs(ratings) do
		if type(line) == "string" then
			local s = tonumber(line:match("^[^,]+,([^,]+),"))
			if s and s >= 5 then out.fiveStars = true break end
		end
	end
	medalCache = {
		l = l, ver = medalVer, ridesN = ridesN, lastRide = lastRide,
		ratingsN = ratingsN, lastRating = lastRating,
		sh = sh, shStart = shStart, shStop = shStop, offset = offset,
		openN = out.hasShift and -1 or openCount(l.open), out = out,
	}
	return out
end

-- What login does to the log (also for tests): old hours and lines over the caps go.
function DR.LogPrune()
	local l = log()
	if not l then return end
	for _, k in ipairs(MAPS) do prune(l[k]) end
	for _, k in ipairs(LISTS) do trim(l[k], MAX_LINES[k]) end
	pruneThanks(l.thanks)
end

W.OnLogin(function()
	DR.LogPrune()
	W.Every(5, DR.LogTick)
	W.After(1, function()
		local db = W.db
		if type(db) == "table" and db.driveMedalsFor ~= "2.6.4" then
			db.driveMedalsFor = "2.6.4"
			if W.CheckMilestones then W.Safe("milestones", W.CheckMilestones, true) end
		end
	end)
end)
