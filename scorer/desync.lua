-- scorer/desync.lua: goal 3 (desync). Plays whole rides between two Wuber windows in Wuber's own fake game, with a
-- seeded fault mix on the addon-message path, and counts the sessions that end badly. Wuber is never edited.
-- Run from the root of a Wuber tree:
--   lua5.1 <garage>/scorer/desync.lua --mix NAME --sessions N [--first K] --out FILE [--trace]
-- Each session: a rider (Mage, Orgrimmar) and one open Warlock driver (Ratchet), built by the tree's own bug-hunt core
-- (tests/hunt/lib.lua, role=rider, net=one: the same login and opening a player does). Then the ride, as players do it
-- (tests/hunt/dials/ride.lua's steps): Request (+ the whisper), the invite, the summon (big button, two helpers click),
-- the summon box, the trade (the whole fare), the thank click. Each step waits a while for its state and the script
-- goes on whatever happened (a player keeps clicking what is there). Then the clock runs SETTLE seconds.
-- Faults (seeded per session: mix name + session number, so two trees see the same choices for the same messages):
--   drop     the message never arrives          dup      it arrives twice (the copy 0.05 to 1.5 s later)
--   late     it arrives 2 to 9 s late (after later ones)   swap  it arrives right after the sender's next message
--   reload   one /reload or logout+login (5 to 40 s offline) of the rider or the driver at a seeded step
-- A session ends badly ("bad") when, after the settle time:
--   error      a Lua error in either window (the fake game's w.errors)
--   stuck      both windows still hold the ride (the rider's ride not ended and the driver's queue still has the rider)
--   rider_only the rider's ride is still open but the driver's queue no longer has the rider (they disagree)
--   driver_only the driver's queue still has the rider, the rider's ride has ended (they disagree)
--   paid_lost  the whole fare went by trade but the driver's earnings log has no new fare from the rider, or the
--              rider's Wuber has the ride as unpaid (or lost it)
--   unending   a ride still held on either side that the end buttons (rider: Done, W.ClearRide, and leaving the
--              group; driver: Remove) plus a /reload of both windows still do not clear
-- Report lines: mix=, sessions_total=, sessions_built=, bad_total=, bad_<kind>= (the six kinds), faults_<fault>=,
-- "wire PREFIX:KIND:FIELDS=N" (every message shape sent while the faults were on), then one "session MIX N ..." line each.
-- A session that could not be built (the hunt core's own setup failed) is counted apart ("unbuilt"), never as bad.
local opts = { mix = "mixed", sessions = 10, first = 1 }
do
	local i = 1
	while arg[i] do
		local a, v = arg[i], arg[i + 1]
		if a == "--out" then opts.out = v i = i + 1
		elseif a == "--mix" then opts.mix = v i = i + 1
		elseif a == "--sessions" then opts.sessions = tonumber(v) i = i + 1
		elseif a == "--first" then opts.first = tonumber(v) i = i + 1
		elseif a == "--settle" then opts.settle = tonumber(v) i = i + 1
		elseif a == "--trace" then opts.trace = true
		else error("desync.lua: unknown argument " .. tostring(a), 0) end
		i = i + 1
	end
end
assert(opts.out, "desync.lua: --out FILE is required")

-- the fault mixes: chance per addon message, and the chance of one reload or logout in the session
local MIXES = {
	drop = { drop = 0.12 },
	dup = { dup = 0.25 },
	late = { late = 0.25 },
	swap = { swap = 0.25 },
	reload = { reload = 1 },
	mixed = { drop = 0.05, dup = 0.08, late = 0.08, swap = 0.08, reload = 0.5 },
}
local mix = MIXES[opts.mix]
if not mix then error("desync.lua: unknown mix " .. tostring(opts.mix), 0) end
local SETTLE = opts.settle or 660 -- longer than every ride-state limit of Net/Base.lua (600 s) and the queue's

local Hunt = dofile("tests/hunt/lib.lua")
Hunt.init()
local H = Hunt.H

local function key(n) return (tostring(n):lower():gsub("[%s%-]+", " ")) end

local function waitFor(ctx, pred, max, step)
	step = step or 0.25
	local t = 0
	while true do
		local ok, v = pcall(pred)
		if ok and v then return true end
		if t >= max then return false end
		ctx:advance(step)
		t = t + step
	end
end

---------------------------------------------------------------------------
-- the faulty wire
---------------------------------------------------------------------------
-- Each message's fate comes from a hash of the session seed, its sender, its kind and how many of that sender's messages
-- of that kind came before it: a tree that sends the same messages gets the same faults on the same messages, even if
-- other messages around them change.
local wireShapes = {}
local function wire(ctx, seed, stats)
	local w = ctx.w
	local send = w.sendAddon
	local held = {} -- sender name -> { fn, client, where } waiting for the sender's next message (swap)
	local seen = {}
	-- (the hash alone changes little from one message to the next: the generator spreads it)
	local function chance(label) return Hunt.rng(Hunt.hash(label, seed)):next() end
	w.sendAddon = function(self, client, prefix, text, chatType, target)
		if not (client and client.W ~= nil) or not self.faultsOn then return send(self, client, prefix, text, chatType, target) end
		local from = client.player and client.player.name or "?"
		local kindOf = tostring(prefix) .. ":" .. tostring(text):match("^([^~]*)")
		-- the shape of every message sent (prefix, kind, number of ~ fields): a variant may not send a new one
		local _, tildes = tostring(text):gsub("~", "")
		local shape = kindOf .. ":" .. (tildes + 1)
		wireShapes[shape] = (wireShapes[shape] or 0) + 1
		local id = from .. "|" .. kindOf
		seen[id] = (seen[id] or 0) + 1
		id = id .. "|" .. seen[id]
		local roll = chance(id)
		local fault
		local p = 0
		for _, f in ipairs({ "drop", "dup", "late", "swap" }) do
			p = p + (mix[f] or 0)
			if not fault and roll < p then fault = f end
		end
		local realAfter = self.after
		local scheduled = {}
		self.after = function(selfw, delay, fn, cl, where)
			if where and where:find("^addon ") then
				scheduled[#scheduled + 1] = { delay = delay, fn = fn, client = cl, where = where }
				return { cancelled = false }
			end
			return realAfter(selfw, delay, fn, cl, where)
		end
		local okS, a, b, c = pcall(send, self, client, prefix, text, chatType, target)
		self.after = realAfter
		if not okS then error(a, 0) end
		-- a message held back for swapping goes right after this one
		local before = held[from]
		held[from] = nil
		for _, s in ipairs(scheduled) do
			if fault == "drop" then
				-- lost
			elseif fault == "dup" then
				realAfter(self, s.delay, s.fn, s.client, s.where)
				realAfter(self, s.delay + 0.05 + math.floor(chance(id .. "|d") * 30) * 0.05, s.fn, s.client, s.where)
			elseif fault == "late" then
				realAfter(self, s.delay + 2 + math.floor(chance(id .. "|d") * 70) * 0.1, s.fn, s.client, s.where)
			elseif fault == "swap" then
				held[from] = s
				-- nothing follows within 4 s: it goes anyway
				realAfter(self, s.delay + 4, function() if held[from] == s then held[from] = nil s.fn() end end, s.client, s.where)
			else
				realAfter(self, s.delay, s.fn, s.client, s.where)
			end
		end
		if before then realAfter(self, (scheduled[1] and scheduled[1].delay or self.latency) + 0.01, before.fn, before.client, before.where) end
		if fault and #scheduled > 0 then
			stats.faults[fault] = (stats.faults[fault] or 0) + 1
			stats.kinds[#stats.kinds + 1] = fault .. ":" .. kindOf
		end
		return a, b, c
	end
end

---------------------------------------------------------------------------
-- the ride (tests/hunt/dials/ride.lua's steps, without giving up)
---------------------------------------------------------------------------
local BOT_NAMES = { "Kim Ford", "Lou Grey" }

local function sess(ctx)
	local t = { riderName = ctx.name, driverName = ctx.facts.drivers[1].name }
	t.riderKey, t.driverKey = key(t.riderName), key(t.driverName)
	return t
end
local function rider(ctx, t) return ctx.w:clientOf(t.riderName) end
local function driver(ctx, t) return ctx.w:clientOf(t.driverName) end
local function ride(ctx, t) local c = rider(ctx, t) return c and c.W and c.W.ride end
local function rstate(ctx, t) local r = ride(ctx, t) return r and r.state end
local function rank(ctx, t) local c = rider(ctx, t) local s = rstate(ctx, t) return s and c.W.RIDE_RANK[s] or 0 end
local function cust(ctx, t) local c = driver(ctx, t) return c and c.W and c.W.Drive and c.W.Drive.customers[t.riderKey] end
local function dstate(ctx, t) local c = cust(ctx, t) return c and c.state end

local function hw(ctx, c, fn, ...)
	ctx.w.hardware = c
	local ok, e = pcall(fn, ...)
	ctx.w.hardware = nil
	return ok, e
end

local function active(ctx, t) local c = rider(ctx, t) return c and c.W and c.W.RideActive and c.W.RideActive() and true or false end
local function inGroupWith(ctx, t)
	local rp, dp = ctx.w:player(t.riderName), ctx.w:player(t.driverName)
	return rp and dp and rp.group ~= nil and rp.group == dp.group
end

-- Each step is a player's action, done only when a player could do it (the button or box is there); a step that
-- cannot happen is "skip", one that happened but did not reach its state is "no".
local steps = {}
steps[#steps + 1] = { "request", function(ctx, t)
	local c = rider(ctx, t)
	waitFor(ctx, function() return c.W.drivers[t.driverKey] ~= nil end, 30)
	local r = c.W.RequestRide(t.driverKey)
	if not r then return "skip" end
	local text = c.W.RequestWhisper(t.driverKey)
	if text then ctx.w:whisper(c, t.driverName, text, "macro") end
	t.rideId = r.id
	t.fare = r.price
	return true
end }
steps[#steps + 1] = { "group", function(ctx, t)
	-- the invite box (taken when it shows; Wuber's auto-accept usually takes it first)
	return waitFor(ctx, function()
		local c = rider(ctx, t)
		local p = c.player
		if not p.group and p.pendingInvite then
			hw(ctx, c, c.env.AcceptGroup)
			c.popups.PARTY_INVITE = nil
		end
		return inGroupWith(ctx, t)
	end, 25)
end }
steps[#steps + 1] = { "summon", function(ctx, t)
	if not inGroupWith(ctx, t) then return "skip" end
	local w = ctx.w
	local d = driver(ctx, t)
	local cp = d.player
	t.bots = t.bots or {}
	for _, n in ipairs(BOT_NAMES) do
		if not w:player(n) then
			w:addBot(n, { spot = "Ratchet", class = "PRIEST" })
			t.bots[#t.bots + 1] = n
		end
		local g = cp.group
		local bp = w:player(n)
		if g and bp.group ~= g then w:join(w:player(g.leader) or cp, bp) end
	end
	ctx:advance(0.5)
	-- the driver's big button (it shows when Wuber has someone to summon)
	local b
	waitFor(ctx, function() d = driver(ctx, t) b = d.env.WuberDriveButton return b and H.visible(b) end, 8)
	if not (b and H.visible(b)) then return "skip" end
	local cast = false
	for _ = 1, 4 do
		d = driver(ctx, t)
		b = d.env.WuberDriveButton
		if b and H.visible(b) then d:click(b) end
		if waitFor(ctx, function() local r = w.rituals and w.rituals[cp.name] return r and r.stage == "channel" end, 3) then cast = true break end
	end
	if not cast then return false end
	ctx:advance(2.5)
	for _, n in ipairs(t.bots) do pcall(w.clickPortal, w, n) end
	return waitFor(ctx, function() local p = w:player(t.riderName) return p and p.pendingSummon ~= nil or rstate(ctx, t) == "portal" end, 8)
end }
steps[#steps + 1] = { "land", function(ctx, t)
	-- the summon box: the game's (the player takes it whatever Wuber shows)
	local w = ctx.w
	local p = w:player(t.riderName)
	local c = rider(ctx, t)
	if not (rstate(ctx, t) == "portal" or (p and p.pendingSummon)) then return "skip" end
	if rstate(ctx, t) == "portal" then hw(ctx, c, c.W.AcceptSummon) else pcall(w.answerSummon, w, t.riderName, true) end
	t.landed = waitFor(ctx, function()
		local q = w:player(t.riderName)
		local dp = w:player(t.driverName)
		return q and dp and q.mapID == dp.mapID and q.zone == dp.zone
	end, 12)
	waitFor(ctx, function() return rank(ctx, t) >= rider(ctx, t).W.RIDE_RANK.arrived end, 4)
	return t.landed
end }
steps[#steps + 1] = { "pay", function(ctx, t)
	-- a rider who was summoned pays the fare by trade (Wuber never puts the gold in: the player types it)
	if not (t.landed and t.fare) then return "skip" end
	local w = ctx.w
	local c = rider(ctx, t)
	waitFor(ctx, function() return dstate(ctx, t) == "arrived" end, 4)
	local rp, pp = c.player, w:player(t.driverName)
	local tr = rp.trade
	if tr and not (tr.a == pp or tr.b == pp) then pcall(w.tradeCancel, w, rp) tr = nil end
	if not tr and not pcall(w.openTrade, w, pp, rp) then return false end
	local before = rp.money
	pcall(w.tradeMoney, w, rp, t.fare)
	pcall(w.tradeAccept, w, pp)
	pcall(w.tradeAccept, w, rp)
	ctx:advance(1)
	t.moneyMoved = (before or 0) - (rp.money or 0) >= t.fare
	waitFor(ctx, function() local x = rider(ctx, t).W.ride return x and (x.paid or 0) >= t.fare end, 4)
	return t.moneyMoved
end }
steps[#steps + 1] = { "thank", function(ctx, t)
	-- the driver's big button thanks and uninvites a paid rider
	if cust(ctx, t) == nil then return "skip" end
	waitFor(ctx, function() return dstate(ctx, t) == "paid" or cust(ctx, t) == nil end, 8)
	for _ = 1, 3 do
		local d = driver(ctx, t)
		local b = d.env.WuberDriveButton
		if cust(ctx, t) == nil then break end
		if b and H.visible(b) then d:click(b) end
		waitFor(ctx, function() return cust(ctx, t) == nil end, 2)
	end
	return cust(ctx, t) == nil
end }
steps[#steps + 1] = { "leave", function(ctx, t)
	-- the helpers go; a rider still in the driver's group leaves it once the ride is over for him (Wuber says so,
	-- or he stands at the driver's place), as players do
	for _, n in ipairs(t.bots or {}) do pcall(ctx.w.leave, ctx.w, n) end
	ctx:advance(2)
	if inGroupWith(ctx, t) and (not active(ctx, t) or t.landed) then
		pcall(ctx.w.leave, ctx.w, t.riderName)
		ctx:advance(2)
		return true
	end
	return "skip"
end }

---------------------------------------------------------------------------
-- reload / logout of one side
---------------------------------------------------------------------------
local function reloadSide(ctx, t, who, how, gap)
	local w = ctx.w
	if who == "rider" then
		if how == "reload" then ctx:reload() else ctx:relog(gap) end
		return
	end
	local c = driver(ctx, t)
	if how == "reload" then
		w:reload(c)
	else
		local saved = w:logout(c)
		w:advance(gap)
		w:addClient(t.driverName, { saved = saved, class = c.player.class, shards = 10, money = c.player.money })
	end
	ctx:advance(2)
end

---------------------------------------------------------------------------
-- judging
---------------------------------------------------------------------------
-- the fares from this rider in the driver's earnings log (W.db.drive.log.rides: "time,copper,name,dest,how,price",
-- one line per payment the driver's window took; Drive.Log writes it on DRIVE_PAID)
local function rideCount(ctx, t)
	local d = driver(ctx, t)
	local db = d and d.W and d.W.db
	local l = db and db.drive and db.drive.log
	if type(l) ~= "table" or type(l.rides) ~= "table" then return 0 end
	local n = 0
	for _, line in ipairs(l.rides) do
		local name = tostring(line):match("^[^,]*,[^,]*,([^,]*),")
		if name and key(name) == t.riderKey then n = n + 1 end
	end
	return n
end

local function riderOpen(ctx, t)
	local c = rider(ctx, t)
	return c and c.W and c.W.RideActive and c.W.RideActive() and true or false
end

local function judge(ctx, t)
	local kinds = {}
	local w = ctx.w
	if #w.errors > 0 then kinds[#kinds + 1] = "error" end
	local ro, dr = riderOpen(ctx, t), cust(ctx, t) ~= nil
	if ro and dr then kinds[#kinds + 1] = "stuck"
	elseif ro then kinds[#kinds + 1] = "rider_only"
	elseif dr then kinds[#kinds + 1] = "driver_only" end
	if t.moneyMoved ~= nil then
		-- the fare went by trade: both windows must know it (the driver's earnings log; the rider's ride or trip)
		local driverSaw = rideCount(ctx, t) > (t.countBefore or 0)
		local c = rider(ctx, t)
		local riderSaw = false
		local r = c and c.W and c.W.ride
		if r and r.id == t.rideId and (r.paid or 0) >= t.fare then riderSaw = true end
		local trips = c and c.W and c.W.db and c.W.db.rides
		for _, trip in ipairs(type(trips) == "table" and trips or {}) do
			if trip.id == t.rideId and not trip.unpaid then riderSaw = true end
		end
		if t.moneyMoved and not (driverSaw and riderSaw) then kinds[#kinds + 1] = "paid_lost" end
	end
	if ro or dr then
		-- the end buttons, then a /reload of both: does it go away?
		local c = rider(ctx, t)
		if ro then hw(ctx, c, c.W.ClearRide) end
		pcall(w.leave, w, t.riderName) -- the rider leaves the group too (a player who gives up does)
		local d = driver(ctx, t)
		local cu = cust(ctx, t)
		if cu then pcall(d.W.Drive.Remove, cu, "drop") end
		ctx:advance(5)
		pcall(ctx.reload, ctx)
		pcall(function() w:reload(driver(ctx, t)) end)
		ctx:advance(30)
		if riderOpen(ctx, t) or cust(ctx, t) ~= nil then kinds[#kinds + 1] = "unending" end
	end
	return kinds
end

---------------------------------------------------------------------------
-- the sessions
---------------------------------------------------------------------------
local totals = { sessions = 0, built = 0, bad = 0, faults = {}, kinds = {} }
local lines = {}
local function seedOf(i) return Hunt.hash(opts.mix .. "|" .. i, 7919) % 2147483646 + 1 end

for i = opts.first, opts.first + opts.sessions - 1 do
	totals.sessions = totals.sessions + 1
	local seed = seedOf(i)
	local rng = Hunt.rng(seed + 17)
	local stats = { faults = {}, kinds = {} }
	local ctx
	local okB, errB = pcall(function() ctx = Hunt.build(Hunt.full({ role = "rider", net = "one" }), seed) end)
	if not okB or not ctx or not ctx.facts.drivers or not ctx.facts.drivers[1] then
		lines[#lines + 1] = ("session %s %d unbuilt %s"):format(opts.mix, i, tostring(errB):gsub("[\r\n]", " "):sub(1, 160))
	else
		totals.built = totals.built + 1
		local t = sess(ctx)
		local w = ctx.w
		w.errors = {} -- only errors from here on count (the build is the hunt core's)
		wire(ctx, seed, stats)
		w.faultsOn = true
		t.countBefore = rideCount(ctx, t)
		-- one reload or logout, at a seeded step, of a seeded side
		local rl
		if mix.reload and rng:chance(mix.reload) then
			rl = { at = rng:int(#steps), who = rng:chance(0.5) and "rider" or "driver",
				how = rng:chance(0.5) and "reload" or "logout", gap = 5 + rng:int(36), wait = rng:int(8) - 1 }
			stats.kinds[#stats.kinds + 1] = ("%s:%s@%s"):format(rl.how, rl.who, steps[rl.at][1])
		end
		local reached = {}
		local okR, errR = pcall(function()
			for n, s in ipairs(steps) do
				local ok, got = pcall(s[2], ctx, t)
				reached[#reached + 1] = s[1] .. "=" .. (ok and (got == "skip" and "skip" or got and "ok" or "no") or "err")
				if not ok then w.errors[#w.errors + 1] = "script " .. s[1] .. ": " .. tostring(got) end
				if opts.trace then io.stderr:write(("  %s: rider %s/%s driver %s rc=%s\n"):format(s[1], tostring(rstate(ctx, t)), tostring(ride(ctx, t) and ride(ctx, t).paid), tostring(dstate(ctx, t)), tostring(rideCount(ctx, t)))) end
				if rl and rl.at == n then
					ctx:advance(rl.wait)
					reloadSide(ctx, t, rl.who, rl.how, rl.gap)
					if opts.trace then io.stderr:write(("  after %s %s: rider %s driver %s\n"):format(rl.how, rl.who, tostring(rstate(ctx, t)), tostring(dstate(ctx, t)))) end
				end
			end
			-- the settle: a frame every 5 s (timers still fire on time), so 11 minutes cost little
			w.frameStep = 5
			ctx:advance(SETTLE)
			w.frameStep = 0.1
		end)
		if not okR then w.errors[#w.errors + 1] = "session: " .. tostring(errR) end
		local okJ, kinds = pcall(judge, ctx, t)
		if not okJ then kinds = { "error" } w.errors[#w.errors + 1] = "judge: " .. tostring(kinds) end
		if #kinds > 0 then
			totals.bad = totals.bad + 1
			for _, k in ipairs(kinds) do totals.kinds[k] = (totals.kinds[k] or 0) + 1 end
		end
		for f, n in pairs(stats.faults) do totals.faults[f] = (totals.faults[f] or 0) + n end
		local errText = w.errors[1] and tostring(w.errors[1]):gsub("[\r\n]+", " / "):sub(1, 300) or ""
		lines[#lines + 1] = ("session %s %d %s | rider=%s driver=%s | %s | %s | %s"):format(opts.mix, i,
			#kinds > 0 and table.concat(kinds, ",") or "ok", tostring(rstate(ctx, t)), tostring(dstate(ctx, t)),
			table.concat(reached, " "), table.concat(stats.kinds, " "), errText)
	end
	Hunt.release()
end

local out = {
	"mix=" .. opts.mix,
	"sessions_total=" .. totals.sessions,
	"sessions_built=" .. totals.built,
	"bad_total=" .. totals.bad,
}
for _, k in ipairs({ "error", "stuck", "rider_only", "driver_only", "paid_lost", "unending" }) do
	out[#out + 1] = "bad_" .. k .. "=" .. (totals.kinds[k] or 0)
end
for _, f in ipairs({ "drop", "dup", "late", "swap" }) do out[#out + 1] = "faults_" .. f .. "=" .. (totals.faults[f] or 0) end
do
	local shapes = {}
	for k in pairs(wireShapes) do shapes[#shapes + 1] = k end
	table.sort(shapes)
	for _, k in ipairs(shapes) do out[#out + 1] = "wire " .. k .. "=" .. wireShapes[k] end
end
for _, l in ipairs(lines) do out[#out + 1] = l end
local f = assert(io.open(opts.out, "wb"))
f:write(table.concat(out, "\n"), "\n")
f:close()
