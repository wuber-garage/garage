-- Module: UI.Driver.Draw
-- Purpose: Drawing the console each refresh: status, slot, controls, ready list, filter, queue, crew
--   names line ("You · Mia · Vex", "Taking turns") and chips, community strip, the "Your business" list at the page's end, drawConsole/drawProvider.
-- API: D.RaidTonight, D.HERO_LOOK, D.SlotWords, D.FuelInfo, D.PaintFuel, D.ChipCount, D.WhisperWord, D.OpenHeaderState, D.PaintOpenHeader
-- (2.6.0 look) the queue's card, the Group Finder card and the provider's request cards are flat (T.FlatCard with
--   UI.Driver.Build's FLAT: see-through on the window's art, a 1 px "line" edge); the gold-edged cards keep their look.
-- Internals: drawConsole, drawLeftEarly, drawFilter, drawNames/takingTurns (the Crew names line and its turn rule), queueCard/layCards (the queue's one card and its dividers), drawProvider, layChips, slotWords, crewLocks, drawDanger, drawBusiness
-- Uses: UI.Driver.State, UI.Driver.Build
-- Later: UI.Driver.Console (D.Refresh), UI.Driver.Raid (drawRaid, hideRaid), UI.Driver.Demand (drawLine, hideLine, List, D.DemandCard,
--   drawBusy, hideBusy)
-- Events: listens Listen SETTINGS; fires -
-- Standalone: no
-- Test: tests/ui/driver/draw_test.lua
-- From: Driver.lua 1489-1979; Driver.lua 2266-2454 (Wuber 2.2.1)
--
local _, W = ...
local Mod = W.Module("UI.Driver.Draw", { "UI.Driver.State", "UI.Driver.Build" })
local StateMod = W.Mod("UI.Driver.State")
local BuildMod = W.Mod("UI.Driver.Build")
local RaidMod = W.Mod("UI.Driver.Raid")
local DemandMod = W.Mod("UI.Driver.Demand")
local Char, Crew, Dest = StateMod.Char, StateMod.Crew, StateMod.Dest
local IsOpen, IsPaused, IsWarlock, List = StateMod.IsOpen, StateMod.IsPaused, StateMod.IsWarlock, StateMod.List
local MAX_ROWS, N, PAD, PILL_H = StateMod.MAX_ROWS, StateMod.N, StateMod.PAD, StateMod.PILL_H
local Price, Provider, QROW_GAP, QROW_H = StateMod.Price, StateMod.Provider, StateMod.QROW_GAP, StateMod.QROW_H
local Queue, ROW_GAP, ROW_H, RaidMode = StateMod.Queue, StateMod.ROW_GAP, StateMod.ROW_H, StateMod.RaidMode
local S, SLOT_W, TOP_FIXED, call = StateMod.S, StateMod.SLOT_W, StateMod.TOP_FIXED, StateMod.call
local dr, inCombat, money, now = StateMod.dr, StateMod.inCombat, StateMod.money, StateMod.now
local safeScript, setShown, short = StateMod.safeScript, StateMod.setShown, StateMod.short
local crewChip, layStatus, FLAT = BuildMod.crewChip, BuildMod.layStatus, BuildMod.FLAT
local T = W.Theme
local A = T.Animate

local DR = W.Drive

local D = W.Driver

local function adv()
	return type(W.Advanced) ~= "function" or W.Advanced() == true
end

local function inRaid()
	if type(IsInRaid) ~= "function" then return false end
	local r = W.Plain(call(IsInRaid))
	return r == true or r == 1
end

---------------------------------------------------------------------------
-- Drawing the console
---------------------------------------------------------------------------

local STATUS = W.LWords(function() return {
	open = { W.L["Open"], "glow" }, paused = { W.L["Paused"], "amber" }, closed = { W.L["Closed"], "off" }, combat = { W.L["In combat"], "red" },
	-- raid summons
	ropen = { W.L["Running"], "glow" }, rpaused = { W.L["Paused"], "amber" }, rclosed = { W.L["Stopped"], "off" },
} end)

-- raiders summoned "tonight": the last six hours (Drive_Log's raid count)
function D.RaidTonight()
	local t = N(call(time))
	local n = N(dr("RaidCount", t and (t - 6 * 3600) or nil))
	return n and math.max(0, math.floor(n)) or 0
end

-- (2.3) The fuel gauge's number, colour, tip and fill (0..1). The number is my own
-- Soul Shards when I'm a Warlock selling, else the summoners' total (a runner who isn't a
-- Warlock; raid summons). Violet above 2 x lowShards, amber at or below it, red at or below
-- lowShards, grey "?" when nobody's count is known.
local function crewLocks()
	local out = {}
	for _, m in ipairs(Crew()) do
		if type(m) == "table" and m.role == "lock" and not m.me and m.key ~= W.myKey then out[#out + 1] = m end
	end
	return out
end

local function shardList(list)
	local total, known, parts = 0, false, {}
	for _, m in ipairs(list) do
		local n = N(m.shards)
		if n and n >= 0 then
			total, known = total + n, true
			parts[#parts + 1] = short(m.name) .. " " .. math.floor(n)
		elseif m.app ~= false then
			parts[#parts + 1] = short(m.name) .. " ?"
		end
	end
	return known and math.floor(total) or nil, parts
end

function D.FuelInfo()
	local o = dr("opts")
	local low = N(type(o) == "table" and o.lowShards) or 3
	local n, tip
	local each = W.L[" Each summon uses one."]
	if RaidMode() or not IsWarlock() then
		local list = RaidMode() and (D.RaidSummoners and D.RaidSummoners() or {}) or crewLocks()
		local parts
		n, parts = shardList(list)
		if n then
			if #parts > 1 then
				tip = W.Lf("Soul Shards: your summoners %s (%s).", n, table.concat(parts, ", ")) .. each
			else
				tip = W.Lf("Soul Shards: your summoners %s.", n) .. each
			end
		end
	else
		local mine = N(dr("Shards"))
		n = mine and mine >= 0 and math.floor(mine) or nil
		local crewN, parts = shardList(crewLocks())
		if n then
			if crewN then
				tip = W.Lf("Soul Shards: you %s · crew %s (%s).", n, crewN, table.concat(parts, ", ")) .. each
			else
				tip = W.Lf("Soul Shards: you %s.", n) .. each
			end
		end
	end
	if not n then return nil, "off", W.L["Soul Shards: not known yet."] .. each, 0 end
	local colour = (n <= low and "red") or (n <= 2 * low and "amber") or "accent"
	return n, colour, tip, math.min(1, n / 20)
end

function D.PaintFuel(g)
	if type(g) ~= "table" or not g.num then return end
	local n, colour = D.FuelInfo()
	-- (2.6.0) the soul shard picture is the count's label, in every state (open, paused, fighting, any role) and at every
	-- effects setting: the number and the picture, no word "shards" in the strip. The words ("12 shards") are the gauge's
	-- tooltip, and the strip's text when the picture cannot be made. An unknown count shows nothing.
	if type(g.SetCrystal) == "function" then g:SetCrystal(n ~= nil) end
	-- the count white; red only when it warns
	g:SetShards(n and W.Plural(n, "%d shard", "%d shards") or "", colour == "red" and "red" or "white", n and tostring(n) or nil)
	g.colour = n and colour or "off"
end

local function drawStatus(v)
	local s = v.status
	D.PaintFuel(s.fuel)
	local key = inCombat() and "combat" or (IsOpen() and ((IsPaused() or dr("AutoPauseReason") ~= nil) and "paused" or "open") or "closed") -- (2.4.9) the automatic pause counts as a pause, as on the fuel
	local helper = D.Role() == "helper"
	if helper and key == "closed" then key = "open" end
	local raid = RaidMode()
	if raid and key ~= "combat" then key = "r" .. key end
	local st = STATUS[key]
	local pb = T.ShowPioneer(s, "pioneer", T.PioneerLook(W.myKey), 16, nil, true, W.myKey) -- mine, left of the dot
	if pb then pb:ClearAllPoints() pb:SetPoint("LEFT", s, "LEFT", 0, 0) end
	if (s.pioneerShift or 0) ~= (pb and 20 or 0) then
		s.pioneerShift = pb and 20 or 0
		s.dot:ClearAllPoints()
		s.dot:SetPoint("LEFT", s, "LEFT", 4 + s.pioneerShift, 0)
	end
	s.dot:SetVertexColor(T.RGB(st[2]))
	s.halo:SetVertexColor(T.RGB(st[2], 0.45))
	s.halo:SetShown(key ~= "closed" and key ~= "rclosed") -- hidden when closed, never an alpha change
	-- (arcane fx) the wisp swarm circling the status dot while the service is open: a light accent drawn on Full only
	-- (W.FX hides it on Light / Off / Reduce motion), a plain click-through frame with no text; made on first use
	local wantWisps = key == "open" or key == "ropen"
	if wantWisps and not s.wisps and W.FX and type(W.FX.Flipbook) == "function" then
		-- inside a box that clips it round the dot (4 either side, the strip's height), so it never hangs past the strip
		-- or over a Pioneer's badge or the status word; placed below, with the dot
		local box = type(W.FX.Clip) == "function" and W.FX.Clip(s) or s
		if box ~= s then
			box:SetWidth(18)
			s.wispBox = box
		end
		local okW, wisps = pcall(W.FX.Flipbook, box, "wisp_swarm", 28)
		if okW and wisps then
			wisps:SetPoint("CENTER", s.dot, "CENTER", 0, 0)
			wisps:SetAlpha(0.7)
			s.wisps = wisps
		end
	end
	if s.wispBox then
		s.wispBox:ClearAllPoints()
		s.wispBox:SetPoint("TOPLEFT", s, "TOPLEFT", s.pioneerShift or 0, 0)
		s.wispBox:SetPoint("BOTTOMLEFT", s, "BOTTOMLEFT", s.pioneerShift or 0, 0)
	end
	if s.wisps then setShown(s.wisps, wantWisps) end
	local c = Char()
	local cap = c and S(c.captain) or nil
	local lastRide = not helper and not raid and key ~= "combat" and dr("LastRide") == true
	local word
	if helper then
		word = W.Lf("%s's crew", cap and cap ~= "" and short(cap) or W.L["Your captain"])
	elseif lastRide then
		local left = N(dr("UnfinishedCount")) or 0
		word = W.Plural(left, "Last ride: %d rider to go", "Last ride: %d riders to go")
	else
		word = st[1]
	end
	s.word:SetText(word)
	s.word:SetTextColor(T.RGB((key == "closed" or key == "rclosed") and "muted" or "white"))
	-- (round 9) no "· " before the fare: the pill and its chevron set it apart (and the room is tight)
	if raid then
		if not helper then s.word:SetText(st[1]) end
		v.fare.text:SetText(T.Code("glow") .. W.L["No charge"] .. "|r")
		setShown(v.fare, not helper)
		s.gold:SetText(tostring(D.RaidTonight()))
		s.rides:SetText(W.L["summoned tonight"])
		s.todayRides = nil
		layStatus(v)
		return
	end
	-- 2+ stations: one price, each Warlock summons where they stand
	local nst = #D.Stations()
	v.fare.text:SetText(nst >= 2 and W.Plural(nst, "%2$s to %1$d place", "%2$s to %1$d places", T.Code("gold") .. money(Price()) .. "|r") or W.Lf("%s to %s", T.Code("gold") .. money(Price()) .. "|r", W.PlaceLabel(Dest())))
	setShown(v.fare, not helper)
	local rides, copper = D.Today()
	s.gold:SetText(copper > 0 and money(copper) or "0g")
	s.rides:SetText(W.Lf("today (%s)", rides))
	s.todayRides = rides
	layStatus(v)
end

-- the hero card follows the plan: lit violet for a click, an amber or red rim while waiting
-- or for the portal, dimmer while idle ({ glow, glow alpha, rim, rim alpha, how lit })
local HERO = {
	go = { "accent", 0.5, "glow", 0.95, 1 }, wait = { "amber", 0.22, "amber", 0.6, 0.75 },
	alert = { "red", 0.4, "red", 0.85, 0.7 }, off = { "accent", 0.16, "glow", 0.3, 0.42 },
}
D.HERO_LOOK = HERO -- (the floating button's face reads the same table)

-- one sweep of light across the card (position only, 0.65 s)
local function sweep(hero)
	if T.FxLevel and T.FxLevel() == "off" then return end
	local t0 = now()
	local travel = SLOT_W - 90
	hero.shine:SetVertexColor(T.RGB("white"))
	hero.shine:Show()
	safeScript(hero, "OnUpdate", function(self)
		local p = (now() - t0) / 0.65
		if p >= 1 then
			self.shine:SetAlpha(0)
			self.shine:Hide()
			self:SetScript("OnUpdate", nil)
			return
		end
		self.shine:SetPoint("LEFT", self, "LEFT", travel * p, 0)
		self.shine:SetAlpha(0.25 * math.sin(math.pi * p))
	end)
end

-- the slot's own words show only while no big button is docked over it
local function slotWords(v, docked)
	local slot = v.slot
	setShown(slot.title, not docked)
	setShown(slot.sub, not docked)
	setShown(slot.bar, not docked)
end
D.SlotWords = slotWords

local function drawSlot(v)
	local plan = dr("Plan")
	plan = type(plan) == "table" and plan or {}
	local slot, hero = v.slot, v.hero
	slot.title:SetText(S(plan.title) or (IsOpen() and W.L["Open · waiting for riders"] or W.L["Closed"]))
	local T = W.Theme
	if T and T.SIZE and T.SetFont then
		local sizeName = (plan.titleSize and T.SIZE[plan.titleSize]) and plan.titleSize or "display"
		local px = T.SIZE[sizeName]
		if slot.title.wuberBase ~= px then
			pcall(T.SetFont, slot.title, sizeName, "bold")
		end
		if T.Fit then pcall(T.Fit, slot.title) end
	end
	slot.sub:SetText(S(plan.here) or S(plan.sub) or "") -- (the slot is in the Drive tab)
	local pc = S(plan.color) or "off"
	local colour = ({ go = "gold", wait = "amber", alert = "red", off = "off", idle = "off" })[pc] or "accent"
	slot.barFill:SetColor(colour)
	local look = HERO[pc] or HERO.off
	-- the colours keep alpha 1; how strong each is, is the region's alpha
	hero.glow:SetColor(look[1])
	hero.glow:SetAlpha(look[2])
	hero.rim:SetColor(look[3])
	hero.rim:SetAlpha(look[4])
	hero.fill:Paint(look[5])
	local B = DR.Button
	slotWords(v, type(B) == "table" and call(B.Docked) == true and DR.button ~= nil and DR.button:IsShown())
	if colour == "off" then setShown(slot.bar, false) end -- S3: no line while idle or closed
	-- Skip in the card's top band (not secure: it may come and go in a fight)
	setShown(v.skip, adv() and type(dr("SkipTarget")) == "table")
	-- a new click is due: one sweep of light
	local due = plan.type ~= nil
	if due and not hero.wasDue and hero:IsVisible() then sweep(hero) end
	hero.wasDue = due
end

local function drawControls(v)
	local open, paused = IsOpen(), IsPaused()
	local helper = D.Role() == "helper"
	local raid = RaidMode()
	setShown(v.open, not helper)
	setShown(v.clock, not helper and not raid)
	setShown(v.pause, not helper)
	setShown(v.advert, not helper and not raid)
	setShown(v.pick, not helper and raid)
	-- the Sell / Raid header: for the character that runs the service
	local runs = D.Role() == "driver" and (type(DR.SetMode) == "function" or raid)
	local bar = runs and (adv() or raid or inRaid())
	setShown(v.modeBar, bar)
	if bar and v.modeBar.value ~= (raid and "raid" or "sell") then v.modeBar:SetValue(raid and "raid" or "sell") end
	-- (design 2, P2) the switch is in the header zone, left of the window's buttons (D.PlaceModeBar, looked at on
	-- every draw: the fold button comes and goes): it takes 2 more than the buttons do. Only when its words do not
	-- fit there is it a row of its own under them (36).
	local hdr = 0
	-- (#23) in Simple a driver keeps the 2 the switch takes in Advanced (the switch itself is only hidden there), so the
	-- Drive tab, and the big summon button docked in its slot, do not move when the mode is switched in a fight.
	-- The one case that still moves: Advanced needing the row of its own (36, its words do not fit the header zone):
	-- a switch to Simple in a fight then moves the slot, and the button follows it when the fight ends.
	if bar then hdr = D.PlaceModeBar(v) and 2 or 36 elseif runs then hdr = 2 end
	-- (design 2, C) the status strip is full width: it starts under the window's buttons (UI.HEAD_ROW)
	local head = N(W.UI.HEAD_ROW) or 44
	-- (text fit group 6) v.stripExtra: the fare's own row under the status strip (Build.lua layStatus); 0 else
	local extra = N(v.stripExtra) or 0
	if v.hdr ~= hdr or v.upExtra ~= extra then
		v.hdr, v.upExtra = hdr, extra
		v.up:ClearAllPoints()
		v.up:SetPoint("TOPLEFT", v, "TOPLEFT", 0, -(hdr + head + extra))
		v.up:SetPoint("TOPRIGHT", v, "TOPRIGHT", 0, -(hdr + head + extra))
	end
	-- (text fit) v.rowExtra: the Drive row laid on two lines when its words do not fit one (Build.lua buildControls); nil else
	local top = (helper and (TOP_FIXED - PILL_H - 12) or (TOP_FIXED + (v.rowExtra or 0))) + hdr + head + extra
	if v.scrollTop ~= top then
		v.scrollTop = top
		v.scroll:ClearAllPoints()
		v.scroll:SetPoint("TOPLEFT", v, "TOPLEFT", 0, -top)
		v.scroll:SetPoint("BOTTOMRIGHT", v, "BOTTOMRIGHT", 0, 0)
	end
	if helper then return end
	if raid then
		v.open:SetActive(true)
		v.open:SetLabel(open and W.L["Close"] or W.L["Start"])
		v.open:SetStyle(open and "dark" or "primary")
		if open then v.open.label:SetTextColor(T.RGB("white")) end
		v.pause:SetLabel(paused and W.L["Resume"] or W.L["Pause"])
		v.pause:SetStyle(paused and "violet" or "dark")
		v.pause:SetActive(open)
		v.pause:SetAlpha(open and 1 or 0.5) -- (round 13, I24) dimmed while stopped
		local n = #List("Summoners")
		v.pick:SetLabel(W.L["Warlocks"]) -- (round 13, I17: whole in its pill; the chips below list them)
		v.pick:SetStyle(n > 0 and "dark" or "violet")
		return
	end
	local shiftMins = D.ShiftMinutes()
	v.clock.label:SetText(shiftMins == 0 and "--" or W.Lf("%dm", shiftMins))
	v.clock.fill:SetColor(shiftMins > 0 and "accent" or "white", shiftMins > 0 and 0.35 or 0.12)
	v.open:SetLabel(open and W.L["Close"] or W.LC("button", "Open"))
	-- (2.4.8) closed and the crew not in the group: Open shows disabled (its tip and a click say why)
	v.open:SetActive(open or not (dr("IsCaptain") ~= false and dr("CrewStops") == true))
	v.open:SetStyle(open and "dark" or "primary")
	if open then v.open.label:SetTextColor(T.RGB("white")) end
	v.pause:SetLabel(paused and W.L["Resume"] or W.L["Pause"])
	v.pause:SetStyle(paused and "violet" or "dark")
	v.pause:SetActive(open)
	D.PaintAdvert(v, open)
	-- (round 13, I24) closed: Pause and Advertise do nothing, so they look dimmed (alpha only)
	v.pause:SetAlpha(open and 1 or 0.5)
	v.advert:SetAlpha(open and 1 or 0.5)
end

-- (round 9) the first whisper word riders can use ("summon" when none is set)
function D.WhisperWord()
	local kw = (dr("opts") or {}).keywords
	return type(kw) == "table" and S(kw[1]) or (S(kw) or ""):match("%S+") or "summon"
end

-- (round 9) a summoner chip's count, the same words folded and unfolded: "10 shards" (red at 0),
-- "no Wuber" for a Warlock without the app (nobody sees their shards), else "".
-- D.ChipCount(m) -> words, colour
function D.ChipCount(m)
	local sh = N(m.shards)
	if m.role == "lock" and m.app == false then return W.L["no Wuber"], "muted" end
	-- (design 1) a shard count is not a price: white, never gold (red at 0)
	if m.role == "lock" and sh and sh >= 0 then return W.Lf("%d shards", math.floor(sh)), sh == 0 and "red" or "white" end
	return "", "white"
end

-- the Ready card: DR.Readiness() lines that are not ok, each with its fix pill. (Round 9, S7) In
-- raid mode it is "Ready to summon?"; while raid summons run it shows only "You need lead or
-- assist" (DR.CanRunRaid false), else it hides.
local function drawReady(v, y)
	local card = v.ready
	local runner, raid = D.Role() == "driver", RaidMode()
	local running = raid and IsOpen()
	local list = not running and dr("Readiness") or nil
	local bad = {}
	if type(list) == "table" then
		for _, l in ipairs(list) do
			if type(l) == "table" and l.ok == false then bad[#bad + 1] = l end
		end
	end
	-- lines only the UI knows to add (the engine's own come first; same words are not repeated)
	local function addBad(text, fix)
		for _, l in ipairs(bad) do if (S(l.text) or ""):lower() == text:lower() then return end end
		bad[#bad + 1] = { ok = false, text = text, fix = fix }
	end
	if runner and raid then
		local can, why = dr("CanRunRaid")
		if can == false then addBad(S(why) or W.L["You need lead or assist"], nil) end
		-- (round 9, S7/S10) one way to pick: the Warlocks pill beside Start (no second button here)
		if not running and #List("Summoners") == 0 then addBad(W.L["Pick who summons: tap Warlocks"], nil) end
	elseif runner and not IsWarlock() and #List("Summoners") == 0 then
		-- a runner who isn't a Warlock needs a Warlock to cast
		addBad(W.L["Choose who summons"], { label = W.L["Choose"], run = function() D.ShowScreen("wizard", 3) end, tip = W.L["Pick the Warlock (a friend or your own) who casts the summons."] })
	end
	local c = Char()
	if c and c.wizard ~= true and runner and not raid then
		local seen = false
		for _, l in ipairs(bad) do
			local f = D.Fix(l.fix)
			if f and f.label == W.L["Set up my crew"] then seen = true end
		end
		if not seen then
			bad[#bad + 1] = { ok = false, text = W.L["Your crew isn't set up yet"], fix = { label = W.L["Set up my crew"], run = function() D.ShowScreen("wizard") end } }
		end
	end
	local ticks = (runner and not raid and not running and not BuildMod.hasActiveAlertOrQueue()) and dr("FirstShiftTicks") or nil
	if #bad == 0 and not (type(ticks) == "table" and #ticks > 0) then
		BuildMod.hideFirstShift(card)
		card:Hide()
		return y
	end
	local ly = BuildMod.readyTitle(card, #bad > 0, raid)
	local function makeReadyFixPill(line)
		local pill = T.Pill(line, W.L["Fix"], "primary", 104, 26)
		safeScript(pill, "OnClick", function(self)
			local fix = self.fixData
			if type(fix) == "table" and type(fix.run) == "function" then
				local ok, err = pcall(fix.run)
				if not ok then W.Error("ready fix", err) end
			end
			D.Refresh()
		end)
		T.Tip(pill, function(self) return S(self.fixData and self.fixData.label) or W.L["Fix"] end,
			function(self) return S(self.fixData and self.fixData.tip) or W.L["Puts this right in one click."] end)
		return pill
	end
	for i, l in ipairs(bad) do
		local line = card.lines[i]
		if not line then
			line = CreateFrame("Frame", nil, card)
			line:SetSize(SLOT_W - 28, 30)
			line.icon = T.Icon(line, "close", 11, "red", "OVERLAY")
			line.icon:SetPoint("LEFT", line, "LEFT", 0, 0)
			line.text = T.Text(line, "caption", "white", "LEFT", "medium")
			line.text:SetPoint("LEFT", line, "LEFT", 18, 0)
			line.text:SetPoint("RIGHT", line, "RIGHT", -112, 0)
			T.Lines(line.text, 2)
			line.fix = makeReadyFixPill(line)
			line.fix:SetPoint("RIGHT", line, "RIGHT", 0, 0)
			line.extraFixes = {}
			line:EnableMouse(true)
			T.Tip(line, function() return RaidMode() and W.L["Ready to summon"] or W.L["Ready to drive"] end, function(self) return self.tipText end)
			card.lines[i] = line
		end
		line.tipText = S(l.text) or ""
		line.text:SetText(S(l.text) or "")
		line:ClearAllPoints()
		line:SetPoint("TOPLEFT", card, "TOPLEFT", 14, -ly)
		local fixes = {}
		if type(l.fixes) == "table" then
			for _, f in ipairs(l.fixes) do
				local df = D.Fix(f)
				if df then fixes[#fixes + 1] = df end
			end
		end
		if #fixes == 0 then
			local df = D.Fix(l.fix)
			if df then fixes[1] = df end
		end
		for _, p in ipairs(line.extraFixes or {}) do p:Hide() end
		if #fixes <= 1 then
			local fix = fixes[1]
			-- (round 9) a line with no Fix button gets its room for the words
			-- (2.4 fix round, HUNT-134) the Fix pill is as wide as its label needs (never under 104, the kit's box): "Set up my
			-- crew" was cut. The words first, then the line's room off the pill's width.
			local fixW = 104
			line.fix.fixData = fix
			line.fix:ClearAllPoints()
			line.fix:SetPoint("RIGHT", line, "RIGHT", 0, 0)
			if fix then
				line.fix:SetLabel(fix.label)
				fixW = N(line.fix:GetWidth()) or 104
				line.fix:Show()
			else
				line.fix:Hide()
			end
			line.icon:ClearAllPoints()
			line.icon:SetPoint("LEFT", line, "LEFT", 0, 0)
			line.text:ClearAllPoints()
			line.text:SetPoint("LEFT", line, "LEFT", 18, 0)
			line.text:SetPoint("RIGHT", line, "RIGHT", fix and -(fixW + 8) or -4, 0)
			T.Fit(line.text)
			line:SetHeight(30)
			line:Show()
			ly = ly + 32
		else
			line.icon:ClearAllPoints()
			line.icon:SetPoint("TOPLEFT", line, "TOPLEFT", 0, -4)
			line.text:ClearAllPoints()
			line.text:SetPoint("TOPLEFT", line, "TOPLEFT", 18, -2)
			line.text:SetPoint("TOPRIGHT", line, "TOPRIGHT", -4, -2)
			T.Fit(line.text)
			local textH = math.max(16, N(T.Try(line.text, "GetStringHeight")) or 16)
			local bx, by = 18, textH + 6
			local maxW = SLOT_W - 28
			line.extraFixes = line.extraFixes or {}
			for j, fix in ipairs(fixes) do
				local pill = j == 1 and line.fix or line.extraFixes[j - 1]
				if not pill then
					pill = makeReadyFixPill(line)
					line.extraFixes[j - 1] = pill
				end
				pill.fixData = fix
				pill:SetLabel(fix.label)
				local pw = N(pill:GetWidth()) or 104
				if bx > 18 and bx + pw > maxW then
					bx = 18
					by = by + 30
				end
				pill:ClearAllPoints()
				pill:SetPoint("TOPLEFT", line, "TOPLEFT", bx, -by)
				pill:Show()
				bx = bx + pw + 8
			end
			local rowH = by + 28
			line:SetHeight(rowH)
			line:Show()
			ly = ly + rowH + 6
		end
	end
	for i = #bad + 1, #card.lines do card.lines[i]:Hide() end
	ly = BuildMod.drawFirstShift(card, ticks, #bad > 0, ly)
	card:SetHeight(ly + 8)
	card:ClearAllPoints()
	card:SetPoint("TOPLEFT", v.scroll.content, "TOPLEFT", PAD, -y)
	card:Show()
	return y + ly + 8 + 12
end

local OWING_ROW_H = 66
-- Draft card for riders who left within 30s after the summon cast finished without paying (unaccepted).
local function drawOwing(v, y)
	local list = dr("LeftUnpaidList")
	if type(list) ~= "table" or #list == 0 then
		if v.owing then v.owing:Hide() end
		return y
	end
	local card = v.owing
	if not card then
		card = T.Card(v.scroll.content, SLOT_W, 80, { colour = "card", radius = 14, border = "gold" })
		card.title = T.Text(card, "sub", "gold", "LEFT", "bold")
		card.title:SetPoint("TOPLEFT", card, "TOPLEFT", 14, -12)
		card.title:SetWidth(SLOT_W - 28)
		card.title:SetText(W.L["Left after the summon"])
		card.rows = {}
		v.owing = card
	end
	local ly = 36
	for i, e in ipairs(list) do
		local row = card.rows[i]
		if not row then
			row = CreateFrame("Frame", nil, card)
			row:SetSize(SLOT_W - 28, OWING_ROW_H)
			row.title = T.Text(row, "body", "white", "LEFT", "bold")
			row.title:SetPoint("TOPLEFT", row, "TOPLEFT", 0, -2)
			row.title:SetWidth(SLOT_W - 28)
			row.sub = T.Text(row, "caption", "gold", "LEFT", "medium")
			row.sub:SetPoint("TOPLEFT", row, "TOPLEFT", 0, -20)
			row.sub:SetWidth(SLOT_W - 28)
			row.block = T.Pill(row, W.L["Block"], "danger", 76, 26)
			row.block:SetPoint("BOTTOMLEFT", row, "BOTTOMLEFT", 0, 2)
			-- (text fit group 6) a longer word grows the pill (what stands beside it follows its edge)
			T.Box(row.block.label, row.block, { min = 76, max = 130, pad = 26, flow = true })
			safeScript(row.block, "OnClick", function(self)
				local p = self:GetParent()
				if p and p.key then dr("BlockLeftUnpaid", p.key) end
				D.Refresh()
			end)
			T.Tip(row.block, W.L["Block"], W.L["Won't be served again. Undo it in Blocked."])
			row.dismiss = T.Pill(row, W.L["Dismiss"], "ghost", 82, 26)
			row.dismiss:SetPoint("LEFT", row.block, "RIGHT", 8, 0)
			safeScript(row.dismiss, "OnClick", function(self)
				local p = self:GetParent()
				if p and p.key then dr("DismissLeftUnpaid", p.key) end
				D.Refresh()
			end)
			T.Tip(row.dismiss, W.L["Dismiss"], W.L["Hide this card without blocking."])
			card.rows[i] = row
		end
		row.key = e.key
		row.title:SetText(short(e.name) .. " · " .. money(e.due or 0))
		row.sub:SetText(W.Lf("left after the summon, unpaid · owes %s", money(e.due or 0)))
		row:ClearAllPoints()
		row:SetPoint("TOPLEFT", card, "TOPLEFT", 14, -ly)
		row:Show()
		ly = ly + OWING_ROW_H + 6
	end
	for i = #list + 1, #card.rows do card.rows[i]:Hide() end
	card:SetHeight(ly + 6)
	card:ClearAllPoints()
	card:SetPoint("TOPLEFT", v.scroll.content, "TOPLEFT", PAD, -y)
	card:Show()
	return y + ly + 6 + 12
end

-- (2.6.1) Scroll of Liminal Passage anti-abuse & early-arrival banners (Driver Console)
function D.DecideScrollBanner(ev)
	if type(ev) ~= "table" then return nil end
	local who = short(ev.name or ev.key or "?")
	local feeStr = money(tonumber(ev.fee) or 5000)
	if ev.seenCast == true then
		if ev.arrived == true then
			return { kind = "hopped", border = "red", feeStr = feeStr, buttons = { "ask_fee", "block", "dismiss" },
				eyebrow = W.L["Hopped with a scroll"], -- drawn by a T.Para line (wraps; the card grows)
				title = who, sub = W.Lf("Hopped with a scroll · Ask hop fee (%s) by trade", feeStr) }
		elseif ev.autoKicked == true then
			local when = ""
			if N(ev.at) then
				local ok, d = pcall(date, "%d %b", N(ev.at))
				when = (W.Locale and W.Locale.ShortDate and W.Locale.ShortDate(N(ev.at))) or (ok and d or "") or ""
			end
			local reason = W.L["Cast Scroll of Liminal Passage during a summon"] -- drawn by a T.Para line (wraps; the card grows)
			return { kind = "autokick", border = "red", buttons = { "unblock", "dismiss" },
				eyebrow = W.L["Scroll abuse blocked"], -- drawn by a T.Para line (wraps; the card grows)
				title = W.Lf("%s · Mage (Auto-kicked & blocked)", who),
				sub = when ~= "" and (reason .. " · " .. when) or reason }
		end
		return { kind = "casting", border = "red", buttons = { "kick_block", "dismiss" },
			eyebrow = W.L["Scroll cast detected"], -- drawn by a T.Para line (wraps; the card grows)
			title = W.Lf("%s · Mage is casting Scroll of Liminal Passage", who),
			sub = W.L["Booked for a summon, not a scroll hop."] } -- drawn by a T.Para line (wraps; the card grows)
	elseif ev.arrivedBeforeSummon == true then
		return { kind = "early", border = "amber", buttons = { "block", "dismiss" },
			eyebrow = W.L["Arrived early (warn only)"], -- drawn by a T.Para line (wraps; the card grows)
			title = who, sub = W.L["This Mage arrived without a summon (could be a flight or city portal)."] } -- drawn by a T.Para line (wraps; the card grows)
	end
	return nil
end

local activeScrollKickPill, activeScrollKickName

function D.ScrollKickTarget()
	local v = D.ui and D.ui.console
	if not (v and v:IsVisible()) or D.sub or D.pageMoving or D.SheetOpen() or Provider() or inCombat() then return nil end
	if not (activeScrollKickPill and activeScrollKickPill:IsVisible()) then return nil end
	local clip = v.scroll
	if clip then
		local top, bottom = N(clip:GetTop()), N(clip:GetBottom())
		local pt, pb = N(activeScrollKickPill:GetTop()), N(activeScrollKickPill:GetBottom())
		if top and bottom and pt and pb and (pt > top + 0.5 or pb < bottom - 0.5) then return nil end
	end
	return activeScrollKickPill, activeScrollKickName
end

function D.OnScrollKicked(name)
	local key = W.Key and W.Key(name)
	if not key then return end
	if DR.scrollAbuse and DR.scrollAbuse[key] then
		DR.scrollAbuse[key].kickPending = false
	end
	local c = DR.customers and DR.customers[key]
	if type(c) == "table" then
		c.scrollKickPending = false
	end
	if not (DR.BlockEntry and DR.BlockEntry(key)) then
		dr("Blacklist", name, W.Lf("abused Scroll of Liminal Passage"), false, nil, false)
	end
	D.Refresh(true)
end

local function onScrollBtnClick(self)
	local p = self:GetParent()
	if not p then return end
	local k = self._scrollKind
	if k == "kick_block" then
		-- Hardware-required /uninvite runs via WuberScrollKickButton overlay; direct pill clicks only happen in combat or without overlay.
		local combat = inCombat() or (type(InCombatLockdown) == "function" and InCombatLockdown() == true)
		if W.UI and type(W.UI.Toast) == "function" then
			W.UI.Toast(combat and W.L["Not in combat."] or W.L["not the group's leader"], "warn")
		end
	elseif k == "ask_fee" then
		if not p.itemKey then return end
		local u = DR.units and DR.units[p.itemKey]
		if u and type(InitiateTrade) == "function" and not (type(W.IsBlocked) == "function" and W.IsBlocked("trade-open")) then
			W.Try("trade-open", InitiateTrade, u)
		elseif W.UI and type(W.UI.Toast) == "function" then
			W.UI.Toast(W.Lf("Ask hop fee (%s) by trade", money(p.itemFee or 5000)), "info")
		end
	elseif k == "block" then
		if not p.itemName then return end
		dr("Blacklist", p.itemName, W.Lf("abused Scroll of Liminal Passage"), false, nil, false)
		if DR.scrollAbuse and DR.scrollAbuse[p.itemKey] then DR.scrollAbuse[p.itemKey].dismissed = true end
		local c = DR.customers and DR.customers[p.itemKey]
		if type(c) == "table" then c.arrivedWarnDismissed = true end
		D.Refresh(true)
	elseif k == "unblock" then
		if not p.itemName then return end
		if type(DR.Unblock) == "function" then dr("Unblock", p.itemName) else dr("Unblacklist", p.itemName) end
		D.Refresh(true)
	elseif k == "dismiss" then
		if not p.itemKey then return end
		if DR.scrollAbuse and DR.scrollAbuse[p.itemKey] then DR.scrollAbuse[p.itemKey].dismissed = true end
		local c = DR.customers and DR.customers[p.itemKey]
		if type(c) == "table" then c.arrivedWarnDismissed = true end
		D.Refresh(true)
	end
end

local function makeBannerBtn(card, kind, label, style, minW)
	local b = T.Pill(card, label, style, minW, 26)
	T.Box(b.label, b, { min = minW, max = 220, pad = 22, flow = true })
	b._scrollKind = kind
	safeScript(b, "OnClick", onScrollBtnClick)
	return b
end

local function ensureScrollSync(v)
	local sc = v and v.scroll
	if not sc or sc._scrollKickSyncHooked then return end
	sc._scrollKickSyncHooked = true
	sc._scrollKickSyncOff = sc.offset
	local function syncIfMoved(self)
		if self.offset ~= self._scrollKickSyncOff then
			self._scrollKickSyncOff = self.offset
			if v.scrollKickPill and not inCombat() and W.UI and type(W.UI.SyncSecure) == "function" then
				call(W.UI.SyncSecure)
			end
		end
	end
	if type(sc.ScrollTo) == "function" then
		local orig = sc.ScrollTo
		sc.ScrollTo = function(self, y, instant)
			orig(self, y, instant)
			syncIfMoved(self)
		end
	end
	if type(sc.HookScript) == "function" then
		call(sc.HookScript, sc, "OnUpdate", syncIfMoved)
		call(sc.HookScript, sc, "OnSizeChanged", function()
			if v.scrollKickPill and not inCombat() and W.UI and type(W.UI.SyncSecure) == "function" then
				call(W.UI.SyncSecure)
			end
		end)
	end
end

local function drawScrollBanners(v, y)
	ensureScrollSync(v)
	local hadKick = activeScrollKickPill ~= nil
	activeScrollKickPill = nil
	activeScrollKickName = nil
	v.scrollKickPill = nil
	v.scrollKickName = nil
	local items = {}
	if type(DR.scrollAbuse) == "table" then
		for key, a in pairs(DR.scrollAbuse) do
			if type(a) == "table" and not a.dismissed then
				local arrived = (a.status == "hopped with a scroll")
				local autoKicked = (not arrived) and (a.kickPending == false)
				local blk = type(DR.BlockEntry) == "function" and DR.BlockEntry(key) or nil
				local atEpoch = (type(blk) == "table" and N(blk.at)) or N(call(time)) or nil
				local spec = D.DecideScrollBanner({
					seenCast = true,
					autoKicked = autoKicked,
					arrived = arrived,
					name = a.name or key,
					fee = a.hopFeeDue or 5000,
					at = atEpoch,
				})
				if spec then
					items[#items + 1] = { key = key, name = a.name or key, spec = spec, fee = a.hopFeeDue or 5000 }
				end
			end
		end
	end
	if type(DR.customers) == "table" then
		for key, c in pairs(DR.customers) do
			if type(c) == "table" and c.arrivedWithoutSummon and not c.arrivedWarnDismissed and not c.scrollCastSeen
				and not (DR.scrollAbuse and DR.scrollAbuse[key]) then
				local spec = D.DecideScrollBanner({
					seenCast = false,
					arrivedBeforeSummon = true,
					name = c.name or key,
					at = c.at,
				})
				if spec then
					items[#items + 1] = { key = key, name = c.name or key, spec = spec }
				end
			end
		end
	end
	v.scrollCards = v.scrollCards or {}
	if #items == 0 then
		for _, card in ipairs(v.scrollCards) do card:Hide() end
		if hadKick and W.UI and type(W.UI.SyncSecure) == "function" then
			call(W.UI.SyncSecure)
		end
		return y
	end
	table.sort(items, function(a, b) return tostring(a.key) < tostring(b.key) end)
	local innerW = SLOT_W - 28
	for i, item in ipairs(items) do
		local card = v.scrollCards[i]
		if not card then
			card = T.Card(v.scroll.content, SLOT_W, 90, { colour = "card", radius = 14, border = "red" })
			card.eyebrow = T.Para(card, "caption", "red", innerW, "bold")
			card.eyebrow:SetPoint("TOPLEFT", card, "TOPLEFT", 14, -12)
			card.title = T.Para(card, "body", "white", innerW, "bold")
			card.sub = T.Para(card, "caption", "muted", innerW, "medium")
			local kb = T.Pill(card, W.L["Kick & Block"], "danger", 96, 26) -- Tip + T.Box self-sizes
			T.Box(kb.label, kb, { min = 96, max = 220, pad = 22, flow = true })
			T.Tip(kb, W.L["Kick & Block"])
			kb._scrollKind = "kick_block"
			safeScript(kb, "OnClick", onScrollBtnClick)
			card.btns = {
				kick_block = kb,
				ask_fee = makeBannerBtn(card, "ask_fee", W.Lf("Ask hop fee (%s)", money(5000)), "primary", 110),
				block = makeBannerBtn(card, "block", W.L["Block"], "danger", 76),
				unblock = makeBannerBtn(card, "unblock", W.L["Unblock"], "dark", 82),
				dismiss = makeBannerBtn(card, "dismiss", W.L["Dismiss"], "ghost", 76),
			}
			v.scrollCards[i] = card
		end
		local spec = item.spec
		card.itemKey = item.key
		card.itemName = item.name
		card.itemFee = item.fee
		if card.border and card.border.SetColor then card.border:SetColor(spec.border) end
		card.eyebrow:SetTextColor(T.RGB(spec.border))
		card.eyebrow:SetText(spec.eyebrow or "")
		card.title:SetText(spec.title or "")
		card.title:ClearAllPoints()
		card.title:SetPoint("TOPLEFT", card, "TOPLEFT", 14, -(12 + (card.eyebrow.paraH or 14) + 4))
		card.sub:SetText(spec.sub or "")
		local subY = 12 + (card.eyebrow.paraH or 14) + 4 + (card.title.paraH or 16) + 4
		card.sub:ClearAllPoints()
		card.sub:SetPoint("TOPLEFT", card, "TOPLEFT", 14, -subY)
		if spec.feeStr then
			card.btns.ask_fee.label:SetText(W.Lf("Ask hop fee (%s)", spec.feeStr))
			T.Box(card.btns.ask_fee.label, card.btns.ask_fee, { min = 110, max = innerW, pad = 22, flow = true })
		end
		for _, b in pairs(card.btns) do b:Hide() end
		local btnY = subY + (card.sub.paraH or 14) + 10
		local bx = 14
		for _, bk in ipairs(spec.buttons) do
			local b = card.btns[bk]
			if b then
				local bw = N(b:GetWidth()) or 76
				if bx + bw > SLOT_W - 14 then
					bx = 14
					btnY = btnY + 32
				end
				b:ClearAllPoints()
				b:SetPoint("TOPLEFT", card, "TOPLEFT", bx, -btnY)
				b:Show()
				bx = bx + bw + 8
				if bk == "kick_block" and not v.scrollKickPill then
					v.scrollKickPill = b
					v.scrollKickName = item.name
					activeScrollKickPill = b
					activeScrollKickName = item.name
				end
			end
		end
		local ch = btnY + 26 + 12
		card:SetHeight(ch)
		card:ClearAllPoints()
		card:SetPoint("TOPLEFT", v.scroll.content, "TOPLEFT", PAD, -y)
		card:Show()
		y = y + ch + 10
	end
	for i = #items + 1, #v.scrollCards do v.scrollCards[i]:Hide() end
	if (hadKick or activeScrollKickPill) and W.UI and type(W.UI.SyncSecure) == "function" then
		call(W.UI.SyncSecure)
	end
	return y
end

-- (2.3) "PvP nearby · riders are warned": a chip while Drive.Danger's level is 1 or
-- 2 (made the first time it shows; no setting hides it)
local function drawDanger(v, y)
	local level, ago = dr("DangerLevel")
	level = N(level) or 0
	if level < 1 then
		if v.pvp then v.pvp:Hide() end
		return y
	end
	if not v.pvp then
		v.pvp = T.Chip(v.scroll.content, "", "amber")
		v.pvp:EnableMouse(true)
		T.Tip(v.pvp, W.L["PvP nearby"], function(self)
			local mins = self.ago and math.max(1, math.floor(self.ago / 60 + 0.5))
			if self.level >= 2 then
				return (mins and W.Lf("Your crew fought enemy players %d min ago.", mins) or W.L["Your crew fought enemy players a few minutes ago."])
					.. " " .. W.L["Riders booking you see a warning that they may land in a fight. It clears after 5 quiet minutes."]
					.. " " .. W.L["Wuber only sees enemy players whose nameplates show."]
			end
			return W.L["An enemy player who can attack you showed near your summon spot."]
				.. " " .. W.L["Riders booking you see a warning. Wuber can't see players without nameplates, and never stops a booking for it."]
		end)
	end
	v.pvp.level, v.pvp.ago = level, N(ago)
	v.pvp:SetChip(W.L["PvP nearby · riders are warned"], level >= 2 and "red" or "amber")
	v.pvp:ClearAllPoints()
	v.pvp:SetPoint("TOPLEFT", v.scroll.content, "TOPLEFT", PAD, -y)
	v.pvp:Show()
	return y + 20 + 10
end

-- 2+ stations: filter chips over the queue, "All · Undercity · Orgrimmar"
local function filterChip(parent)
	local b = CreateFrame("Button", nil, parent)
	b:SetSize(60, 24)
	b:RegisterForClicks("LeftButtonUp")
	b.fill = T.PillFill(b, "card", 24, "BACKGROUND", 0)
	b.dot = T.Circle(b, 6, "glow", "ARTWORK")
	b.dot:SetPoint("LEFT", b, "LEFT", 10, 0)
	b.label = T.Text(b, "caption", "muted", "LEFT", "medium")
	b.label:SetPoint("LEFT", b, "LEFT", 21, 0)
	T.Press(b, { fill = b.fill })
	safeScript(b, "OnClick", function(self)
		local ui2 = D.ui and D.ui.console
		if ui2 then ui2.stationFilter = self.place end
		D.Refresh(true)
	end)
	T.Tip(b, function(self) return W.PlaceLabel(self.place) or W.L["All places"] end, function(self)
		if not self.place then return W.L["Show the riders for every place your crew summons to."] end
		return self.ready and W.Lf("Show only riders summoned at %s.", W.PlaceLabel(self.place)) or W.Lf("Show only riders summoned at %s (not enough people there to click the portal yet).", W.PlaceLabel(self.place))
	end)
	return b
end

local function drawFilter(v, y, stations)
	v.fchips = v.fchips or {}
	if #stations < 2 then
		for _, b in ipairs(v.fchips) do b:Hide() end
		v.stationFilter = nil
		return y
	end
	local items = { { label = W.L["All"] } }
	local seen = false
	for _, st in ipairs(stations) do
		items[#items + 1] = { label = W.Clean(W.PlaceLabel(S(st.place)), 16), place = S(st.place), ready = D.StationReady(st), off = st.open == false }
		if S(st.place) == v.stationFilter then seen = true end
	end
	if not seen then v.stationFilter = nil end
	local x, c = PAD, v.scroll.content
	for i, it in ipairs(items) do
		local b = v.fchips[i]
		if not b then
			b = filterChip(c)
			v.fchips[i] = b
		end
		b.place, b.ready = it.place, it.ready
		local on = v.stationFilter == it.place
		b.label:SetText(it.label)
		b.label:SetTextColor(T.RGB(on and "ink" or (it.off and "off" or "white")))
		b.fill:SetColor(on and "gold" or "card")
		setShown(b.dot, it.place ~= nil)
		b.dot:SetVertexColor(T.RGB(it.off and "off" or (it.ready and "glow" or "amber")))
		b.label:ClearAllPoints()
		b.label:SetPoint("LEFT", b, "LEFT", it.place and 21 or 12, 0)
		local wdt = math.floor(T.TextWidth(b.label, it.label) + (it.place and 33 or 24))
		b:SetWidth(wdt)
		if x + wdt > PAD + SLOT_W then
			x = PAD
			y = y + 30
		end
		b:ClearAllPoints()
		b:SetPoint("TOPLEFT", c, "TOPLEFT", x, -y)
		b:Show()
		x = x + wdt + 6
	end
	for i = #items + 1, #v.fchips do v.fchips[i]:Hide() end
	return y + 32
end

-- (r18) the riders, their place filter and the empty state are always the left column's, folded or
-- unfolded, right under the buttons; the side pane has the crew, today's takings and the best hours
-- (D.DrawConsoleSide), so each rider is still listed once

-- (2.5.1) a hosting driver may close the window: the big button stays on screen (Drive.Button wanted()) and keeps
-- hosting, unless "Big button on screen" is "Only in Wuber" (W.db.drive.button.shown == false): then the window is needed
local function closeWords()
	local db = W.db and W.db.drive
	local b = type(db) == "table" and type(db.button) == "table" and db.button or {}
	if b.shown == false then return W.L["Keep this window open to summon. The big button is set to show only in Wuber."] end
	return W.L["You can close this window. The big button stays on screen and keeps hosting."]
end

-- (look 2.6) The queue's rows sit in one card (v.qcards[1], made in Build), with a 1 px "line" divider between
-- two rows and no gap. A row that jumps below the list's bottom (drawQueue) starts a new card: more are made here.
local function queueCard(v, k)
	local card = v.qcards[k]
	if not card then
		card = CreateFrame("Frame", nil, v.scroll.content)
		card.bg = T.Rounded(card, "card", 14, "BACKGROUND", 0)
		T.FlatCard(card, card.bg, FLAT)
		card.lines = {}
		v.qcards[k] = card
	end
	return card
end

-- (look 2.6) A line that would straddle the bottom of the page's view starts below it instead (the fade says there is
-- more, a scroll brings it in whole), as a rider row does (drawQueue): y where it starts, h its height.
local function belowEdge(v, y, h)
	local view = N(v.scroll:GetHeight()) or 0
	if view > 0 and y < view - 0.5 and y + h > view + 0.5 then return view end
	return y
end

local function hideCards(v, from)
	for k = from, #v.qcards do v.qcards[k]:Hide() end
end

-- segs: { { top, bottom, rows = { row, ... } }, ... } in content units; one card round each, dividers between its rows
local function layCards(v, segs)
	local c = v.scroll.content
	for k, sg in ipairs(segs) do
		local card = queueCard(v, k)
		local lvl = N(sg.rows[1]:GetFrameLevel()) or 1
		card:SetFrameLevel(math.max(0, lvl - 1)) -- under the rows (they take the mouse; the card does not)
		card:ClearAllPoints()
		card:SetPoint("TOPLEFT", c, "TOPLEFT", PAD, -sg.top)
		card:SetSize(SLOT_W, math.max(1, sg.bottom - sg.top))
		for j = 2, #sg.rows do
			local ln = card.lines[j - 1]
			if not ln then
				ln = T.Line(card, "line", nil, "ARTWORK")
				card.lines[j - 1] = ln
			end
			ln:ClearAllPoints()
			ln:SetPoint("TOPLEFT", sg.rows[j], "TOPLEFT", 12, 0)
			ln:SetPoint("TOPRIGHT", sg.rows[j], "TOPRIGHT", -12, 0)
			ln:SetHeight(1)
			ln:Show()
		end
		for j = #sg.rows, #card.lines do card.lines[j]:Hide() end
		card:Show()
	end
	hideCards(v, #segs + 1)
end

local function drawQueue(v, y, t)
	local c = v.scroll.content
	local all = Queue()
	local helper = D.Role() == "helper"
	if v._qheadY ~= y then v._qheadY = y v.qhead:ClearAllPoints() v.qhead:SetPoint("TOPLEFT", c, "TOPLEFT", PAD + 4, -y) end
	local qheadText = W.L["Riders"]
	if v._qheadText ~= qheadText then v._qheadText = qheadText v.qhead:SetText(qheadText) end
	if not v._qheadShown then v.qhead:Show() v._qheadShown = true end
	if not v._qcountShown then v.qcount:Show() v._qcountShown = true end
	local waiting, asking = 0, 0
	for _, x in ipairs(all) do
		if x.state == "lead" then asking = asking + 1
		elseif x.state ~= "paid" and x.state ~= "done" then waiting = waiting + 1 end
	end
	local countText = #all == 0 and "" or (waiting > 0 and W.Lf("%d in progress", waiting) or (asking > 0 and W.Plural(asking, "%d asking", "%d asking") or ""))
	if v._qcountText ~= countText then v.qcount:SetText(countText) end
	local countRoom, extraY = 200, 0
	if type(D.PlaceReplyChip) == "function" then countRoom, extraY = D.PlaceReplyChip(v, c, y, PAD, SLOT_W) end
	if v._qcountText ~= countText or v._qcountRoom ~= countRoom then
		v._qcountText, v._qcountRoom = countText, countRoom
		T.Fit(v.qcount)
	end
	-- (arcane fx) the hourglass of stars after the count while a rider waits for their summon (queued, invited, in the
	-- group): a plain click-through frame, still on Light / Off / Reduce motion; made on first use
	local queued = false
	for _, x in ipairs(all) do
		if x.state == "queued" or x.state == "invited" or x.state == "joined" then queued = true break end
	end
	if queued and not v.qglass and W.FX and type(W.FX.Flipbook) == "function" then
		local okG, glass = pcall(W.FX.Flipbook, c, "hourglass", 22)
		if okG and glass then v.qglass = glass end
	end
	if v.qglass then
		local cw = N(T.Try(v.qcount, "GetStringWidth")) or 0
		local glassX = math.min(190, math.ceil(cw) + 6)
		local glassFits = not v.replyChip or not v.replyChip:IsShown() or (extraY or 0) > 0 or (glassX + 22 <= countRoom)
		if queued and glassFits and v._qglassX ~= glassX then
			v._qglassX = glassX
			v.qglass:ClearAllPoints()
			v.qglass:SetPoint("LEFT", v.qcount, "LEFT", glassX, 0)
		end
		setShown(v.qglass, queued and glassFits and not D.SheetOpen())
	end
	y = y + 24 + (extraY or 0)
	local stations = D.Stations()
	D.multiStation = #stations >= 2
	y = drawFilter(v, y, stations)
	local list = all
	if v.stationFilter then
		list = {}
		for _, x in ipairs(all) do if S(x.station) == v.stationFilter then list[#list + 1] = x end end
	end
	if #list == 0 then
		for _, r in ipairs(v.rows) do if r._qRowShown ~= false then r:Hide() r._qRowShown = false end r.c = nil end
		hideCards(v, 1)
		if v._moreShown ~= false then v.more:Hide() v._moreShown = false end
		if v._coachShown ~= false then v.coach:Hide() v._coachShown = false end
		local open = IsOpen() or helper
		if #all > 0 and D.StayLine then D.StayLine(true, t) end
		local raidUp = v.raidCard and type(v.raidCard.IsShown) == "function" and call(v.raidCard.IsShown, v.raidCard) == true
		local stayText = (not raidUp and #all == 0 and not helper and not RaidMode() and D.StayLine) and D.StayLine(false, t) or nil
		if stayText then
			local tip = #all == 0 and IsOpen() and not IsPaused() and closeWords() or nil
			v._stayShown = true
			return BuildMod.drawStayCard(v, y, stayText, tip)
		end
		if v.stayCard and v._stayShown ~= false then v.stayCard:Hide() v._stayShown = false end
		if v._emptyY ~= y then v._emptyY = y v.empty:ClearAllPoints() v.empty:SetPoint("TOPLEFT", c, "TOPLEFT", PAD, -y) end
		if #all > 0 then
			v.empty.text:SetText(W.Lf("Nobody at %s right now", W.PlaceLabel(tostring(v.stationFilter))))
			v.empty.sub:SetText(W.L["Tap All to see every rider"])
			v.empty.sub:Show()
		elseif not open then
			v.empty.text:SetText(W.L["You're closed"])
			v.empty.sub:SetText("")
			v.empty.sub:Hide()
		elseif IsPaused() then
			v.empty.text:SetText(W.L["Paused"])
			v.empty.sub:SetText(W.L["No new invites until you resume"])
			v.empty.sub:Show()
		else
			v.empty.text:SetText(W.L["Waiting for riders"])
			v.empty.sub:SetText(W.Lf("Whisper word: %s · or the Wuber app", D.WhisperWord()))
			v.empty.sub:Show()
		end
		v.empty.icon:SetVertexColor(T.RGB(open and "glow" or "off"))
		if open and not IsPaused() then
			if not v.empty.pulse.running then v.empty.pulse:Start() end
			if not v.empty.spinning then
				v.empty.spinning = A.Spin(v.empty.icon, 6) -- (20 Nov hotfix, the author: too fast) one slow turn every 6 s
			elseif not v.empty.spinOn then
				v.empty.spinning:Start()
			end
			v.empty.spinOn = true
			v.empty.icon:Show()
		else
			if v.empty.pulse.running then v.empty.pulse:Stop() end
			if v.empty.spinning and v.empty.spinOn then v.empty.spinning:Stop() end
			v.empty.spinOn = false
		end
		if not v._emptyShown then v.empty:Show() v._emptyShown = true end
		local tip = not helper and #all == 0 and IsOpen() and not IsPaused() and closeWords() or nil
		if not tip then
			if v.closeTip and v._closeTipShown ~= false then v.closeTip:Hide() v._closeTipShown = false end
			return y + 64 + 14
		end
		if not v.closeTip then
			-- made on first use (two lines; D.WrapLines: also in the game's own font), so a console that never shows it builds nothing more
			v.closeTip = T.Text(c, "caption", "muted", "LEFT", "regular")
			D.WrapLines(v.closeTip, 2)
			v.closeTip:SetWidth(SLOT_W)
		end
		v.closeTip:SetText(tip)
		v.closeTip:ClearAllPoints()
		v.closeTip:SetPoint("TOPLEFT", c, "TOPLEFT", PAD + 4, -(y + 64 + 6))
		v.closeTip:Show()
		v._closeTipShown = true
		local th = math.max(14, math.ceil(N(T.Try(v.closeTip, "GetStringHeight")) or 14))
		return y + 64 + 6 + th + 14
	end
	if D.StayLine then D.StayLine(#all > 0, t) end
	if v.stayCard and v._stayShown ~= false then v.stayCard:Hide() v._stayShown = false end
	if v._emptyShown ~= false then v.empty:Hide() v._emptyShown = false end
	if v.closeTip and v._closeTipShown ~= false then v.closeTip:Hide() v._closeTipShown = false end
	if v.empty.pulse.running then v.empty.pulse:Stop() end
	-- the one-time coach tip: hold a name for options
	local db = W.db
	if db and not db.holdTip then
		if v._coachY ~= y then v._coachY = y v.coach:ClearAllPoints() v.coach:SetPoint("TOPLEFT", c, "TOPLEFT", PAD + 4, -y) end
		if not v._coachShown then v.coach:Show() v._coachShown = true end
		y = y + 18
		v.coachShown = (v.coachShown or 0) + 1
		if v.coachShown > 40 then db.holdTip = true end
	elseif v._coachShown ~= false then
		v.coach:Hide()
		v._coachShown = false
	end
	-- (decisions I, FAB-10) a row for every listed rider: rows past the first MAX_ROWS are made here, on demand
	-- (plain Buttons, nothing secure); the page's own scroll reaches them. "+N more" stays for a row that cannot be made.
	local n, made = #list, false
	for i = #v.rows + 1, n do
		local okMake, row = pcall(D.Row, c, SLOT_W)
		if not okMake or not row then n = i - 1 break end
		row:SetHeight(QROW_H)
		v.rows[i] = row
		made = true
	end
	if made and W.After then W.After(0.05, function() D.Refresh(true) end) end
	local view = N(v.scroll:GetHeight()) or 0
	local segs, seg = {}, nil
	for i = 1, #v.rows do
		local r = v.rows[i]
		if i <= n then
			D.FlatRow(r) -- (look 2.6) the card below is the rows' fill
			D.PaintRow(r, list[i], t)
			-- (2.3.2, S6; r19 tour 43) a row that would straddle the bottom of the list (cut in half by the tab bar) starts below it
			-- instead: the fade says there is more, a scroll brings it in. (look 2.6) Always now, not only under the demand line or
			-- the PvP warning: the rows touch in one card, so a cut row cut the card, and a sheet over the console lay over half a row.
			local rh = N(r:GetHeight()) or QROW_H -- (design 3) a row with a third line of chips is taller
			if i > 1 and view > 0 and y < view - 2 and y + rh > view - 2 then
				y = view
				seg = nil -- (look 2.6) a new card from here
			end
			if r._qRowY ~= y then
				r._qRowY = y
				r:ClearAllPoints()
				r:SetPoint("TOPLEFT", c, "TOPLEFT", PAD, -y)
			end
			r._qRowShown = true
			if not seg then
				seg = { top = y, rows = {} }
				segs[#segs + 1] = seg
			end
			seg.rows[#seg.rows + 1] = r
			y = y + rh -- (look 2.6) rows touch: a divider, not a gap, between them
			seg.bottom = y
		else
			if r._qRowShown ~= false then r:Hide() r._qRowShown = false end
			r.c = nil
		end
	end
	layCards(v, segs)
	if n > 0 then y = y + QROW_GAP end -- the gap under the card, as under the last row before
	if #list > n then
		if v._moreY ~= y then v._moreY = y v.more:ClearAllPoints() v.more:SetPoint("TOPLEFT", c, "TOPLEFT", PAD, -y) end
		local moreText = W.Lf("+%d more", #list - n)
		if v._moreText ~= moreText then v._moreText = moreText v.more:SetText(moreText) end
		if not v._moreShown then v.more:Show() v._moreShown = true end
		y = y + 20
	elseif v._moreShown ~= false then
		v.more:Hide()
		v._moreShown = false
	end
	return y + 8
end

-- a row of crew chips from y (wrapping); returns the y under them.
local function layChips(pool, parent, list, y, turn)
	local x, rowY = PAD, y
	for i, m in ipairs(list) do
		local b = pool[i]
		if not b then
			b = crewChip(parent)
			pool[i] = b
		end
		b.m = m
		b.turn = turn ~= nil and m.key == turn
		T.SetIcon(b.glyph, m.role == "lock" and "summon" or "ride")
		local silent = m.silent == true
		b.glyph:SetVertexColor(T.RGB(silent and "off" or (m.role == "lock" and "glow" or "gold")))
		local nm = m.key == W.myKey and W.L["You"] or short(m.name)
		b.name:SetText(nm)
		b.name:SetTextColor(T.RGB(silent and "off" or "white"))
		-- (round 9, S7) "You · 10 shards", never "You10"; "· no Wuber" (D.ChipCount)
		local words, colour = D.ChipCount(m)
		b.count:SetText(words ~= "" and ("· " .. words) or "")
		b.count:SetTextColor(T.RGB(colour))
		setShown(b.star, b.turn)
		local w = 10 + 14 + 6 + T.TextWidth(b.name, nm) + 5 + T.TextWidth(b.count, b.count.wuberText) + (b.turn and 24 or 12)
		w = math.floor(math.max(56, w))
		b:SetWidth(w)
		if x + w > PAD + SLOT_W then
			x = PAD
			rowY = rowY + 36
		end
		b:ClearAllPoints()
		b:SetPoint("TOPLEFT", parent, "TOPLEFT", x, -rowY)
		b:Show()
		x = x + w + 6
	end
	for i = #list + 1, #pool do pool[i]:Hide() end
	return rowY + 36
end

-- (look 2.6) Whether the crew's summoners take turns, for the "Taking turns" words on the Crew names line. The rule
-- (Drive.Service): with a main caster (DR.MainCaster: me, a named Warlock or the first ticked summoner) the next
-- summon goes down DR.CastOrder to the first summoner who can cast (DR.MayCast names that turn, the star on the
-- chips), so two or more summoners in that order (at my station when there are several) take turns. "Whoever clicks"
-- (no main caster) has no turn, and one summoner alone has nobody to take turns with.
local function takingTurns()
	if not dr("MainCaster") then return false end
	local _, turn = dr("MayCast")
	if turn == nil then return false end
	local place = dr("MultiStation") and dr("MyStation") or nil
	local order = dr("CastOrder", place)
	return type(order) == "table" and #order >= 2
end

-- (look 2.6) One line under the Crew heading: the crew's names, me first ("You · Mia · Vex"), and "Taking turns" at
-- its right when takingTurns(). The names wrap (never cut); when they do not fit beside "Taking turns" it moves
-- under them. Made on first use. Returns the y under the line.
local function drawNames(v, crew, y)
	local c = v.scroll.content
	if not v.crewNames then
		v.crewNames = T.Text(c, "caption", "muted", "LEFT", "regular")
		D.WrapLines(v.crewNames, 4)
		local b = CreateFrame("Frame", nil, c)
		b:SetHeight(16)
		b.label = T.Text(b, "caption", "glow", "RIGHT", "medium")
		b.label:SetPoint("RIGHT", b, "RIGHT", 0, 0)
		b.label:SetText(W.L["Taking turns"])
		b:EnableMouse(true)
		T.Tip(b, W.L["Taking turns"], W.L["Your summoners cast one after another: the star on a chip shows whose turn is next."])
		v.crewTurns = b
	end
	local names = {}
	for _, m in ipairs(crew) do names[#names + 1] = m.key == W.myKey and W.L["You"] or short(m.name) end
	local text = table.concat(names, " · ")
	local fs, b = v.crewNames, v.crewTurns
	local full = SLOT_W - 8
	local turns = takingTurns()
	local tw = turns and (math.ceil(T.TextWidth(b.label, W.L["Taking turns"]) * 1.07) + 2) or 0
	if turns then
		b:SetWidth(tw)
		b.label:SetWidth(tw)
	end
	fs:SetWidth(full)
	fs:SetText(text)
	local need = math.ceil(T.TextWidth(fs, text) * 1.07)
	local beside = turns and need <= full - tw - 12
	if beside then fs:SetWidth(full - tw - 12) end
	local h = math.max(14, math.ceil(N(T.Try(fs, "GetStringHeight")) or 14))
	-- never cut by the view's bottom edge: a line that would straddle it starts below it (belowEdge)
	y = belowEdge(v, y, h)
	fs:ClearAllPoints()
	fs:SetPoint("TOPLEFT", c, "TOPLEFT", PAD + 4, -y)
	fs:Show()
	if turns then
		b:ClearAllPoints()
		b:SetPoint("TOPRIGHT", c, "TOPRIGHT", -(PAD + 4), -(beside and y or (y + h + 2)))
		b:Show()
		if not beside then
			local y2 = belowEdge(v, y + h + 2, 16) -- (under the names: the same rule for its own line)
			b:ClearAllPoints()
			b:SetPoint("TOPRIGHT", c, "TOPRIGHT", -(PAD + 4), -y2)
			h = y2 + 16 - y
		end
	else
		b:Hide()
	end
	return y + h + 6
end

local function hideNames(v)
	if v.crewNames then
		v.crewNames:Hide()
		v.crewTurns:Hide()
	end
end

local function drawCrew(v, y)
	local c = v.scroll.content
	local crew = {}
	for _, m in ipairs(Crew()) do
		if type(m) == "table" and (m.here ~= false) and not m.me and m.key ~= W.myKey then crew[#crew + 1] = m end
	end
	local _, turn = dr("MayCast")
	if #crew == 0 then
		v.crewHead:Hide()
		v.shards:Hide()
		hideNames(v)
		for _, b in ipairs(v.chips) do b:Hide() end
		return y
	end
	v.crewHead:ClearAllPoints()
	v.crewHead:SetPoint("TOPLEFT", c, "TOPLEFT", PAD + 4, -y)
	v.crewHead:Show()
	v.shards:ClearAllPoints()
	v.shards:SetPoint("TOPRIGHT", c, "TOPRIGHT", -(PAD + 4), -y) -- (2.3.2, C8) it had no anchor and never showed
	-- me first, then the crew
	local me = { name = W.Me and W.Me() or W.L["Me"], key = W.myKey, role = IsWarlock() and "lock" or "helper", shards = dr("Shards"), app = true }
	table.insert(crew, 1, me)
	local total = D.CrewShards(crew) -- (round 13, I10) the chips' own counts added up
	v.shards:SetText(total and W.Plural(total, "%d shard in the team", "%d shards in the team") or "")
	v.shards:Show()
	y = drawNames(v, crew, y + 24)
	return layChips(v.chips, c, crew, y, turn) + 8
end

local function hideSell(v)
	for _, f in ipairs({ v.qhead, v.qcount, v.empty, v.coach, v.crewHead, v.shards }) do f:Hide() end
	v._qheadShown, v._qcountShown, v._emptyShown, v._coachShown = false, false, false, false
	if v.replyChip then v.replyChip:Hide() end
	hideCards(v, 1)
	hideNames(v)
	if v.closeTip then v.closeTip:Hide() v._closeTipShown = false end
	if v.stayCard then v.stayCard:Hide() v._stayShown = false end
	if v.empty.pulse.running then v.empty.pulse:Stop() end
	for _, b in ipairs(v.chips) do b:Hide() end
	for _, b in ipairs(v.fchips or {}) do b:Hide() end
	if v.comm then v.comm:Hide() end
	if v.commHint then v.commHint:Hide() end
	if v.pvp then v.pvp:Hide() end
	if v.streakLine then v.streakLine:Hide() end if v.goalBar then v.goalBar:SetShown(false) end
	if v.praiseLine then v.praiseLine:Hide() end
	if v.shiftLine then v.shiftLine:Hide() end
	if v.pioneerRace then v.pioneerRace:Hide() end
	if DemandMod.hideLine then DemandMod.hideLine(v) end
	if DemandMod.hideBusy then DemandMod.hideBusy(v) end
	if v.wanted then v.wanted:Hide() end
	D.multiStation = false
end

-- the Wuber community card at the foot of the scroll (a Join card when invited, else nothing)
local function drawCommunity(v, y)
	local avail = type(W.CommunityAvailable) == "function" and call(W.CommunityAvailable) == true
	local member = avail and type(W.CommunityMember) == "function" and call(W.CommunityMember) == true
	local clubId = (avail and not member and type(W.CommunityInvite) == "function") and call(W.CommunityInvite) or nil
	local card = v.comm
	-- not in the community yet and no invitation: one quiet line with a tip
	if not v.commHint then
		local h = CreateFrame("Frame", nil, v.scroll.content)
		h:SetSize(SLOT_W, 20)
		h.text = T.Text(h, "caption", "muted", "CENTER", "regular")
		h.text:SetAllPoints(h)
		h.text:SetText(W.L["Tip: join the Wuber community for more visibility"])
		h:EnableMouse(true)
		T.Tip(h, W.L["Wuber community"], W.L["The Wuber community's member list (Guild & Communities, J) helps riders on other realm copies find you. "]
			.. W.L["Ask the founder's team for an invitation. Wuber adds no channel and nothing shows in your chat."])
		v.commHint = h
	end
	-- (AUD-182) the tip talks of the founder's team: off the founder ruleset it is hidden
	local hinted = adv() and avail and not member and clubId == nil and call(W.OnFounderRuleset) == true
	setShown(v.commHint, hinted)
	if hinted then
		v.commHint:ClearAllPoints()
		v.commHint:SetPoint("TOPLEFT", v.scroll.content, "TOPLEFT", PAD, -(y + 2))
		y = y + 26
	end
	if clubId == nil then
		if card then card:Hide() end
		return y
	end
	if not card then
		card = T.Card(v.scroll.content, SLOT_W, 70, { colour = "card", radius = 14, shadow = false, border = "goldDeep" })
		local crown = T.Icon(card, "crown", 20, "gold", "OVERLAY")
		crown:SetPoint("LEFT", card, "LEFT", 14, 0)
		card.title = T.Text(card, "body", "white", "LEFT", "bold")
		card.title:SetPoint("TOPLEFT", card, "TOPLEFT", 44, -10)
		card.title:SetPoint("RIGHT", card, "RIGHT", -90, 0)
		card.title:SetText(W.L["Join the Wuber community"])
		card.text = T.Text(card, "caption", "muted", "LEFT", "regular")
		card.text:SetPoint("TOPLEFT", card.title, "BOTTOMLEFT", 0, -3)
		card.text:SetPoint("RIGHT", card, "RIGHT", -90, 0)
		T.Lines(card.text, 2) -- (r47 AUD-163) wraps to a second line before it is cut
		card.join = T.Pill(card, W.L["Join"], "primary", 70, 30)
		card.join:SetPoint("RIGHT", card, "RIGHT", -12, 0)
		safeScript(card.join, "OnClick", function()
			-- a hardware click on Join: the only place AcceptInvitation is called
			local fine = type(W.CommunityAccept) == "function" and call(W.CommunityAccept, card.clubId) == true
			card.failed = not fine
			D.Refresh()
		end)
		T.Tip(card.join, W.L["Join"], W.L["Accepts the invitation to the Wuber community. Its member list helps riders find you across realms."])
		card:EnableMouse(true)
		T.Tip(card, W.L["Wuber community"], W.L["The community's member list helps riders on other realm copies find you (Guild & Communities, J). No channel, nothing in your chat."])
		v.comm = card
	end
	if card.clubId ~= clubId then card.failed = nil end
	card.clubId = clubId
	setShown(card.join, not card.failed)
	card.text:SetText(card.failed and W.L["Open Guild & Communities (J) to accept"] or W.L["Its member list helps riders find you across realms."])
	card:ClearAllPoints()
	card:SetPoint("TOPLEFT", v.scroll.content, "TOPLEFT", PAD, -y)
	card:Show()
	return y + 70 + 10
end

-- (Group Finder, B1) with the setting on: one card, the driver's status in the Group Finder, "List me" (a sheet with the steps and
-- the note) and "Remove my listing" (his click calls GF.Delist). Built the first time it is wanted: with the setting off nothing
-- is built, nothing is drawn and no C_LFGList call is made. Its words are W.GroupFinder.DRAFT_WORDS (drafts).
local GF_PAD, GF_PILL_H = 14, 36
local function drawGroupFinder(v, y)
	local GF = W.GroupFinder
	local card = v.gf
	if type(GF) ~= "table" or not GF.On() then
		if card then card:Hide() end
		return y
	end
	local WD = GF.DRAFT_WORDS
	if not card then
		local w = SLOT_W - 2 * GF_PAD
		card = T.Card(v.scroll.content, SLOT_W, 100, { colour = "card", radius = 14, shadow = false })
		T.FlatCard(card, card.bg, FLAT)
		card.status = T.Para(card, "body", "white", w, "medium")
		card.status:SetPoint("TOPLEFT", card, "TOPLEFT", GF_PAD, -GF_PAD)
		card.list = T.Pill(card, WD.listButton, "dark", w, GF_PILL_H)
		card.list.fill:SetColor("raised")
		card.list:HookScript("OnLeave", function(self) self.fill:SetColor("raised") end)
		safeScript(card.list, "OnClick", function() D.ShowSheet("gflist") end)
		T.Tip(card.list, WD.listButton, WD.steps)
		card.remove = T.Pill(card, WD.removeButton, "dark", w, GF_PILL_H)
		card.remove.fill:SetColor("raised")
		card.remove:HookScript("OnLeave", function(self) self.fill:SetColor("raised") end)
		-- the driver's own click: the only place (besides the offline clicks) the listing is removed
		safeScript(card.remove, "OnClick", function()
			if type(GF.Delist) == "function" then GF.Delist() end
			D.Refresh(true)
		end)
		T.Tip(card.remove, WD.removeButton, WD.removeButton)
		v.gf = card
	end
	local mine = GF.MyListing() == true
	local still = GF.StillListed() == true
	local text = still and WD.stillListed or (mine and WD.listed or WD.notListed)
	local h = card.status:SetPara(text)
	local yy = GF_PAD + h + 10
	card.list:ClearAllPoints()
	card.remove:ClearAllPoints()
	setShown(card.list, not mine)
	setShown(card.remove, mine)
	local btn = mine and card.remove or card.list
	btn:SetPoint("TOPLEFT", card, "TOPLEFT", GF_PAD, -yy)
	yy = yy + GF_PILL_H + GF_PAD
	card:SetHeight(yy)
	card:ClearAllPoints()
	card:SetPoint("TOPLEFT", v.scroll.content, "TOPLEFT", PAD, -y)
	card:Show()
	return y + yy + 8
end

-- (design round 2, item 11) "Your business" at the end of the page, after the riders: the quiet heading, then the
-- one card of rows (built by UI.Driver.Build). "Blocked (2)" in the row's words; a helper has no Messages or Blocked.
local BUSINESS = { above = 16, head = 13, foot = 12, least = 8 } -- least: the smallest space above the heading (drawBusiness)
local function drawBusiness(v, y)
	local g, links = v.business, v.links
	local n = 0
	local bl = dr("BlockedList")
	if type(bl) == "table" then n = #bl end
	local blocked = links.blocked
	blocked.count = n
	blocked.badge:SetText(n > 99 and "99" or tostring(n))
	blocked:SetLabel(n > 0 and W.Lf("Blocked (%d)", n) or W.L["Blocked"])
	local isAdv = adv()
	local helper = D.Role() == "helper"
	local inCrew = helper or (type(D.CrewCount) == "function" and (N(D.CrewCount()) or 0) >= 1)
	local showCrew = isAdv or inCrew
	local showMessages = isAdv and not helper
	local showBlocked = not helper and (isAdv or n > 0)
	local showCustomers = isAdv
	local showAdvert = not isAdv and not helper -- (playtest) Simple: one "My advert line" row instead of Messages
	local key = (showCrew and "1" or "0") .. (showMessages and "1" or "0") .. (showBlocked and "1" or "0") .. (showCustomers and "1" or "0") .. (showAdvert and "1" or "0")
	if v.linksFor ~= key then
		v.linksFor = key
		links.crew:SetShown(showCrew)
		links.messages:SetShown(showMessages)
		links.advert:SetShown(showAdvert)
		links.blocked:SetShown(showBlocked)
		links.earnings:SetShown(true)
		links.customers:SetShown(showCustomers)
	end
	-- the page scrolls: what comes next simply follows, and the view's bottom edge may cut a row (the fade says more)
	local lead = BUSINESS.head + (N(v.businessHead.gap) or 8)
	local top = y + BUSINESS.above
	-- (look 2.6) the heading itself is never cut by the view's bottom edge (its rows may be, as before). It hangs from the
	-- list's top: its bottom at top + head, its own height above that (taller in some fonts). One that would straddle the
	-- edge is pulled up first, the space above it shrunk down to BUSINESS.least, so it sits whole inside the view; only when
	-- that is not enough does it start below the edge (belowEdge).
	local hh = math.max(BUSINESS.head, math.ceil(N(T.Try(v.businessHead, "GetStringHeight")) or 0), math.ceil(N(T.Try(v.businessHead, "GetHeight")) or 0))
	local hTop = top + BUSINESS.head - hh
	local moved = belowEdge(v, hTop, hh)
	if moved ~= hTop then
		local view = N(v.scroll:GetHeight()) or 0
		local need = hTop + hh - view + 1
		if need <= BUSINESS.above - BUSINESS.least then top = top - need else top = top + (moved - hTop) end
	end
	y = top + lead
	g:ClearAllPoints()
	g:SetPoint("TOPLEFT", v.scroll.content, "TOPLEFT", PAD, -y)
	return y + (N(g.height) or 0)
end

-- (left before the summon) Riders who left the group or declined the invite before the summon: a row with
-- Block (the same block as a rider row's, Drive.Queue DR.BlockLeftEarly) and Dismiss, for 30 minutes.
-- Nothing is sent to the rider.
local function pillW(text, min)
	local lw = N(T.MeasureText(S(text) or "", "sub", "medium")) or 0
	return math.max(min, math.ceil(lw * 1.15) + 26 + 4)
end

local function drawLeftEarly(v, y)
	local list = dr("LeftEarlyList")
	if type(list) ~= "table" or #list == 0 then
		if v.leftEarly then v.leftEarly:Hide() end
		return y
	end
	local card = v.leftEarly
	if not card then
		card = T.Card(v.scroll.content, SLOT_W, 80, { colour = "card", radius = 14, border = "gold" })
		card.title = T.Text(card, "sub", "gold", "LEFT", "bold")
		card.title:SetPoint("TOPLEFT", card, "TOPLEFT", 14, -12)
		card.title:SetWidth(SLOT_W - 28)
		card.title:SetText(W.L["Left before the summon"])
		card.rows = {}
		v.leftEarly = card
	end
	local ly = 36
	for i, e in ipairs(list) do
		local row = card.rows[i]
		if not row then
			row = CreateFrame("Frame", nil, card)
			row:SetSize(SLOT_W - 28, OWING_ROW_H)
			row.title = T.Text(row, "body", "white", "LEFT", "bold")
			row.title:SetPoint("TOPLEFT", row, "TOPLEFT", 0, -2)
			row.title:SetWidth(SLOT_W - 28)
			row.sub = T.Text(row, "caption", "gold", "LEFT", "medium")
			row.sub:SetPoint("TOPLEFT", row, "TOPLEFT", 0, -20)
			row.sub:SetWidth(SLOT_W - 28)
			-- (the two pills lean on each other, so the kit never grows them: each is as wide as its words need)
			row.block = T.Pill(row, W.L["Block"], "danger", pillW(W.L["Block"], 76), 26)
			row.block:SetPoint("BOTTOMLEFT", row, "BOTTOMLEFT", 0, 2)
			T.Box(row.block.label, row.block, { min = 76, max = 130, pad = 26, flow = true })
			safeScript(row.block, "OnClick", function(self)
				local p = self:GetParent()
				if p and p.key and dr("BlockLeftEarly", p.key) == true then
					StateMod.toast(W.Lf("%s won't be served again. Undo it in Blocked.", short(p.name)), "info")
				end
				D.Refresh()
			end)
			T.Tip(row.block, W.L["Block"], W.L["Won't be served again. Undo it in Blocked."])
			row.dismiss = T.Pill(row, W.L["Dismiss"], "ghost", pillW(W.L["Dismiss"], 82), 26)
			row.dismiss:SetPoint("LEFT", row.block, "RIGHT", 8, 0)
			safeScript(row.dismiss, "OnClick", function(self)
				local p = self:GetParent()
				if p and p.key then dr("DismissLeftEarly", p.key) end
				D.Refresh()
			end)
			T.Tip(row.dismiss, W.L["Dismiss"], W.L["Hide this card without blocking."])
			card.rows[i] = row
		end
		row.key, row.name = e.key, e.name
		row.title:SetText(dr("CleanName", e.name) or S(e.name) or "?")
		row.sub:SetText(e.why == "declined" and W.L["declined the invite before the summon"] or W.L["left the group before the summon"])
		row:ClearAllPoints()
		row:SetPoint("TOPLEFT", card, "TOPLEFT", 14, -ly)
		row:Show()
		ly = ly + OWING_ROW_H + 6
	end
	for i = #list + 1, #card.rows do card.rows[i]:Hide() end
	card:SetHeight(ly + 6)
	card:ClearAllPoints()
	card:SetPoint("TOPLEFT", v.scroll.content, "TOPLEFT", PAD, -y)
	card:Show()
	return y + ly + 6 + 12
end

local OPEN_GREEN = { 0.24, 0.82, 0.48 }

function D.OpenHeaderState()
	if not IsOpen() or RaidMode() or D.Role() ~= "driver" then return nil end
	if D.SheetOpen and D.SheetOpen() then return nil end
	local reason = dr("AutoPauseReason")
	if reason == "crew" then
		return {
			kind = "crew",
			colour = "red",
			border = "red",
			title = W.L["RIDERS CANNOT SEE YOU: crew not complete."],
			invite = true,
			find = true,
		}
	end
	if IsPaused() or reason ~= nil then return nil end
	if dr("CrewOnCall") == true then
		return {
			kind = "oncall",
			colour = "amber",
			border = "amber",
			title = W.L["RIDERS SEE YOU AS BUSY: crew on call"],
			invite = true,
			find = false,
		}
	end
	if dr("CrewParked") == true or dr("LastRide") == true then return nil end
	if not IsWarlock() and #List("Summoners") == 0 then return nil end
	local sub
	local BZ = W.BusyZones
	local s = type(BZ) == "table" and call(BZ.Summary, "asking") or nil -- (the asking count is all this header shows)
	local asking = type(s) == "table" and N(s.asking) or nil
	if asking and asking >= 1 then
		sub = W.Plural(math.floor(asking), "Heard by riders: %d asked in the last 10 minutes", "Heard by riders: %d asked in the last 10 minutes")
	end
	return {
		kind = "open",
		colour = OPEN_GREEN,
		border = OPEN_GREEN,
		title = W.Lf("YOU ARE OPEN · riders see you in %s for %s", W.PlaceLabel(Dest()), money(Price())),
		sub = sub,
		invite = false,
		find = false,
	}
end

function D.PaintOpenHeader(card, width, small)
	if not card then return false, 0 end
	local spec = D.OpenHeaderState()
	if not spec then
		card:Hide()
		return false, 0
	end
	local w = width or SLOT_W
	card:SetWidth(w)
	if card.border and card.border.SetColor then card.border:SetColor(spec.border) end
	local oneLine = spec.kind ~= "open"
	local slimOpen = spec.kind == "open" and not small and not spec.sub
	if T and T.SetFont then
		local titleFont = oneLine and "heading" or (slimOpen and "caption" or (small and "sub" or "body"))
		pcall(T.SetFont, card.title, titleFont, "bold")
	end
	if not oneLine or T.poppins == false then
		D.WrapLines(card.title, 2)
	else
		T.Lines(card.title, 1)
		card.title.wuberLines = nil
		pcall(card.title.SetWordWrap, card.title, false)
	end
	card.title.wuberMin = T.SIZE.caption
	card.title:SetWidth(math.max(40, w - 24))
	card.title:ClearAllPoints()
	local padY = slimOpen and 2 or ((spec.kind == "open" and not spec.sub) and 4 or 8)
	card.title:SetPoint("TOPLEFT", card, "TOPLEFT", 12, -padY)
	card.title:SetPoint("TOPRIGHT", card, "TOPRIGHT", -12, -padY)
	card.title:SetText(spec.title)
	card.title:SetTextColor(T.RGB(spec.colour))
	if T.Fit then pcall(T.Fit, card.title) end
	local titleH = math.max(oneLine and 18 or 14, math.ceil(N(T.Try(card.title, "GetStringHeight")) or (oneLine and 18 or 14)))
	local hy = padY + titleH
	if spec.sub then
		card.sub:SetWidth(math.max(40, w - 24))
		card.sub:SetText(spec.sub)
		if T.Fit then pcall(T.Fit, card.sub) end
		setShown(card.sub, true)
		local subH = math.max(14, math.ceil(N(T.Try(card.sub, "GetStringHeight")) or 14))
		hy = hy + 4 + subH
	else
		card.sub:SetText("")
		card.sub:Hide()
	end
	setShown(card.invite, spec.invite == true)
	setShown(card.find, spec.find == true)
	if spec.invite or spec.find then
		hy = hy + 8
		local bx = 12
		if spec.invite then
			card.invite:ClearAllPoints()
			card.invite:SetPoint("TOPLEFT", card, "TOPLEFT", bx, -hy)
			bx = bx + (N(card.invite:GetWidth()) or 132) + 8
		end
		if spec.find then
			local fw = N(card.find:GetWidth()) or 120
			if spec.invite and bx + fw > w - 12 then
				bx = 12
				hy = hy + 30
			end
			card.find:ClearAllPoints()
			card.find:SetPoint("TOPLEFT", card, "TOPLEFT", bx, -hy)
		end
		hy = hy + 26
	end
	hy = hy + padY
	card:SetHeight(hy)
	setShown(card, true)
	return true, hy
end

local function drawOpenHeader(v, y)
	local card = v.openHeader
	if not card then return y end
	local shown, h = D.PaintOpenHeader(card, SLOT_W)
	if not shown then return y end
	card:ClearAllPoints()
	card:SetPoint("TOPLEFT", v.scroll.content, "TOPLEFT", PAD, -y)
	return y + h + (h <= 22 and 4 or 8)
end

local function drawConsoleNote(v, field, y, text, tone)
	if not text then
		if v[field] then v[field]:Hide() end
		return y
	end
	local fs = v[field]
	if not fs then
		fs = T.Text(v.scroll.content, "caption", tone or "gold", "LEFT", "bold")
		fs:SetWidth(SLOT_W)
		T.Lines(fs, 2)
		v[field] = fs
	end
	fs:SetTextColor(T.RGB(tone or "gold"))
	fs:SetText(text)
	fs:ClearAllPoints()
	fs:SetPoint("TOPLEFT", v.scroll.content, "TOPLEFT", PAD + 2, -y)
	fs:Show()
	return y + math.max(16, math.ceil(N(fs:GetStringHeight()) or 16)) + 6
end

local function drawShiftTimer(v, y)
	local text, tone = D.ShiftTimerText()
	if not text then
		if v.shiftLine then v.shiftLine:Hide() end
		return y
	end
	local fs = v.shiftLine
	if not fs then
		fs = T.Text(v.scroll.content, "caption", "muted", "LEFT", "regular")
		fs:SetWidth(SLOT_W)
		T.Lines(fs, 2)
		v.shiftLine = fs
	end
	fs:SetTextColor(T.RGB(tone or "muted"))
	fs:SetText(text)
	fs:ClearAllPoints()
	fs:SetPoint("TOPLEFT", v.scroll.content, "TOPLEFT", PAD + 2, -y)
	fs:Show()
	local h = math.max(16, math.ceil(N(fs:GetStringHeight()) or 16))
	return y + h + 6
end

local function drawRaidCard(v, y)
	if not D.ShowRaidCard() then
		if v.raidCard then setShown(v.raidCard, false) end
		return y
	end
	local card = v.raidCard
	if not card then
		card = T.Card(v.scroll.content, SLOT_W, 86, { colour = "card", radius = 14, border = "gold" })
		card.text = T.Text(card, "body", "white", "LEFT", "medium")
		card.text:SetPoint("TOPLEFT", card, "TOPLEFT", 14, -12)
		card.text:SetWidth(SLOT_W - 28)
		T.Lines(card.text, 3)
		card.text:SetText(W.L["Raid summons are done. Open to everyone for 15 minutes?"])
		card.openBtn = T.Pill(card, W.L["Open for 15 minutes"], "primary", 164, 26)
		T.Box(card.openBtn.label, card.openBtn, { min = 130, max = 196, pad = 26, flow = true })
		safeScript(card.openBtn, "OnClick", function() D.OpenFromRaidCard() end)
		card.skipBtn = T.Pill(card, W.L["Not now"], "ghost", 96, 26)
		T.Box(card.skipBtn.label, card.skipBtn, { min = 76, max = 108, pad = 26, flow = true })
		safeScript(card.skipBtn, "OnClick", function() D.DismissRaidCard() end)
		card.openBtn:SetPoint("BOTTOMLEFT", card, "BOTTOMLEFT", 14, 12)
		card.skipBtn:SetPoint("LEFT", card.openBtn, "RIGHT", 8, 0)
		v.raidCard = card
	end
	card.text:SetText(W.L["Raid summons are done. Open to everyone for 15 minutes?"])
	local th = math.max(20, math.ceil(N(card.text:GetStringHeight()) or 20))
	local h = 12 + th + 10 + 26 + 12
	card:SetHeight(h)
	card:ClearAllPoints()
	card:SetPoint("TOPLEFT", v.scroll.content, "TOPLEFT", PAD, -y)
	setShown(card, true)
	return y + h + 12
end

local function drawConsole(v)
	local t = now()
	drawStatus(v)
	drawSlot(v)
	drawControls(v)
	local y = 2
	local pioNo = T.PioneerLook(W.myKey) == "driver" and type(W.PioneerNo) == "function" and W.PioneerNo(W.myKey) or nil
	y = drawConsoleNote(v, "pioneerLine", y, pioNo and W.Lf("Pioneer Driver No. %d", pioNo) or nil, "teal")
	y = drawOpenHeader(v, y)
	y = BuildMod.drawTenMore(v, y, t)
	y = drawGroupFinder(v, y) -- (Group Finder, B1) nothing at all with the setting off
	y = drawReady(v, y)
	y = drawOwing(v, y)
	y = drawLeftEarly(v, y)
	y = drawScrollBanners(v, y)
	if RaidMode() then
		hideSell(v)
		y = drawRaidCard(v, y)
		y = RaidMod.drawRaid(v, y, t)
	else
		RaidMod.hideRaid(v)
		y = drawDanger(v, y)
		local sText, sTone = D.StreakLine()
		y = drawConsoleNote(v, "streakLine", y, sText, sTone)
		y = BuildMod.drawGoalBar(v, y)
		y = drawShiftTimer(v, y)
		y = drawRaidCard(v, y)
		local pText = (not D.ConsoleHasCard(v, t)) and D.PraiseLine(t) or nil
		y = drawConsoleNote(v, "praiseLine", y, pText, "gold")
		-- (2.3; r18) unfolded: the riders stay on the left under the buttons; the crew, today's takings
		-- and the best hours are in the side pane
		local wide = D.Wide("console")
		-- (round 13, I9) what riders want: folded, a line above the riders; unfolded, a card at the top of the side pane
		if wide then
			if DemandMod.hideLine then DemandMod.hideLine(v) end
		else
			if v.wanted then v.wanted:Hide() end
			if adv() then
				if DemandMod.drawLine then y = DemandMod.drawLine(v, y) end
			elseif DemandMod.hideLine then
				DemandMod.hideLine(v)
			end
		end
		-- (2.6.0) the busy-zone hint: riders heard asking in the last 10 minutes, folded or unfolded
		if DemandMod.drawBusy then y = DemandMod.drawBusy(v, y) end
		y = drawQueue(v, y, t)
		if wide then
			v.crewHead:Hide()
			v.shards:Hide()
			hideNames(v)
			for _, b in ipairs(v.chips) do b:Hide() end
			if D.DrawConsoleSide then call(D.DrawConsoleSide, v, t) end
		else
			y = drawCrew(v, y)
		end
		y = drawCommunity(v, y)
		y = BuildMod.drawPioneerRace(v, y)
	end
	y = BuildMod.drawFirstShiftCard(v, y, (not RaidMode() and D.Role() == "driver" and BuildMod.hasActiveAlertOrQueue()) and dr("FirstShiftTicks") or nil)
	y = drawBusiness(v, y)
	v.scroll:SetContentHeight(y + BUSINESS.foot)
	-- (look 2.6, whole rows) the page ends on a whole row and rests at the top of one (the raid page too: its cue reads the clip's height)
	v.scroll:Snap()
end

local function drawProvider(v)
	-- (never the old addon's own name on screen: "your old summoning addon")
	if dr("Lock") == "rr" then
		v.title:SetText(W.L["Your old addon is driving"])
		v.sub:SetText(W.L["Your old addon answers Wuber requests until you switch it off."])
	else
		local name = Provider() or W.L["another addon"]
		v.title:SetText(W.Lf("Driving with %s", name))
		v.sub:SetText(W.Lf("%s answers your Wuber requests. Use its window to drive.", name))
	end
	local top = v.top
	-- the retire card (the old addon, once its data is copied in): UI_Drive.lua
	local retire = D.retire
	if not retire and type(D.screens.retire) == "function" then
		local ok, card = pcall(D.screens.retire, v)
		if ok and type(card) == "table" then
			retire = card
			D.retire = card
		end
	end
	if retire then
		local shown = false
		if type(retire.update) == "function" then shown = call(retire.update) == true end
		if shown then
			retire:ClearAllPoints()
			retire:SetPoint("TOPLEFT", v, "TOPLEFT", PAD, -top)
			top = top + (N(retire:GetHeight()) or 150) + 14
		end
	end
	v.head:ClearAllPoints()
	v.head:SetPoint("TOPLEFT", v, "TOPLEFT", PAD + 4, -top)
	top = top + 24
	local list = {}
	if type(W.incoming) == "table" then
		for _, r in pairs(W.incoming) do
			if type(r) == "table" and r.id then list[#list + 1] = r end
		end
	end
	table.sort(list, function(a, b) return (N(a.at) or 0) > (N(b.at) or 0) end)
	local n = math.min(#list, 6)
	-- (only as many cards as fit under the retire card and the heading: the rest stay out of the list, never below the window)
	local room = N(v:GetHeight()) or 0
	if room > 0 then n = math.min(n, math.max(1, math.floor((room - top) / (ROW_H + ROW_GAP)))) end
	for i = 1, n do
		local r = list[i]
		local card = v.cards[i]
		if not card then
			card = CreateFrame("Frame", nil, v)
			card:SetSize(SLOT_W, ROW_H)
			card.bg = T.Rounded(card, "card", 12, "BACKGROUND", 0)
			T.FlatCard(card, card.bg, FLAT)
			card.name = T.Text(card, "body", "white", "LEFT", "bold")
			card.name:SetPoint("TOPLEFT", card, "TOPLEFT", 14, -7)
			card.name:SetWidth(200)
			card.info = T.Text(card, "caption", "muted", "LEFT", "regular")
			card.info:SetPoint("TOPLEFT", card, "TOPLEFT", 14, -24)
			card.info:SetWidth(220)
			card.state = T.Text(card, "caption", "glow", "RIGHT", "bold")
			card.state:SetPoint("RIGHT", card, "RIGHT", -14, 0)
			card.state:SetWidth(90)
			v.cards[i] = card
		end
		card.name:SetText(short(r.buyer))
		card.info:SetText(W.Lf("to %s", W.PlaceLabel(S(r.dest)) or "?") .. "  ·  " .. money(r.price))
		local st = S(r.stage) or S(r.state) or ""
		card.state:SetText((st:gsub("^%l", string.upper)))
		card:ClearAllPoints()
		card:SetPoint("TOPLEFT", v, "TOPLEFT", PAD, -top)
		card:Show()
		top = top + ROW_H + ROW_GAP
	end
	for i = n + 1, #v.cards do v.cards[i]:Hide() end
	v.empty:ClearAllPoints()
	v.empty:SetPoint("TOPLEFT", v, "TOPLEFT", PAD, -(top + 12))
	setShown(v.empty, #list == 0)
end

W.Listen("SETTINGS", function(key)
	if (key == "advanced" or key == "groupFinder") and type(D.Refresh) == "function" then D.Refresh(true)
	elseif (key == "drive.autoReply" or key == "drive.autoInvite" or key == "drive.watchPublic" or key == "drive.whisperMode" or key == "drive.goal") and type(D.RefreshNow) == "function" then D.RefreshNow() end
end)
-- (Group Finder, B1) the driver's listing changed (a post, a removal, a search)
W.Listen("GROUPFINDER", function() if type(D.Refresh) == "function" then D.Refresh(true) end end)

-- for other modules (REFACTOR-MAP section 2): set at the end, when every local holds its final value
Mod.drawConsole = drawConsole
Mod.drawFilter = drawFilter
Mod.drawProvider = drawProvider
Mod.layChips = layChips
Mod.slotWords = slotWords
