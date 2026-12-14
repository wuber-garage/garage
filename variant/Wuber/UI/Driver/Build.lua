-- Module: UI.Driver.Build
-- Purpose: Building the console: status strip, the big-button slot, controls, middle list (the queue's card, v.qcards), crew chips,
--   (2.6.0 look) its cards flat (FLAT, T.FlatCard: see-through on the window's art, a 1 px "line" edge; Mod.FLAT for UI.Driver.Draw),
--   the "Your business" list (v.business, v.links: the five pages as rows at the end of the page), mode bar,
--   welcome and provider views.
-- API: D.SetMode, D.CalmSegmented, D.FuelGauge, D.PlaceModeBar, D.BuildOpenHeader
-- Internals: buildConsole, buildProvider, buildWelcome, crewChip, layStatus, planStatus, paintWelcome, FLAT
-- Uses: UI.Driver.State, UI.Driver.Rows
-- Later: UI.Driver.Console (D.Refresh, when the header's buttons change beside the switch)
-- Events: (none)
-- Standalone: no
-- Test: tests/ui/driver/build_test.lua
-- From: Driver.lua 856-1488 (Wuber 2.2.1)
--
local _, W = ...
local Mod = W.Module("UI.Driver.Build", { "UI.Driver.State", "UI.Driver.Rows" })

local StateMod = W.Mod("UI.Driver.State")
local RowsMod = W.Mod("UI.Driver.Rows")
local Char, HERO_H, IsOpen = StateMod.Char, StateMod.HERO_H, StateMod.IsOpen
local IsPaused, IsWarlock, MAX_ROWS, N = StateMod.IsPaused, StateMod.IsWarlock, StateMod.MAX_ROWS, StateMod.N
local PAD, PILL_H, QROW_H, RaidMode = StateMod.PAD, StateMod.PILL_H, StateMod.QROW_H, StateMod.RaidMode
local S, SLOT_H, SLOT_W, STRIP_H = StateMod.S, StateMod.SLOT_H, StateMod.SLOT_W, StateMod.STRIP_H
local TOP_FIXED, advertOn, call, dr = StateMod.TOP_FIXED, StateMod.advertOn, StateMod.call, StateMod.dr
local inCombat, money, safeScript, short = StateMod.inCombat, StateMod.money, StateMod.safeScript, StateMod.short
local toast = StateMod.toast
local textW = RowsMod.textW
local T = W.Theme
local noGlow = T.NoGlow -- (design round 1) the shared no-op glow, Theme.Widgets
local A = T.Animate
local Try = T.Try

local DR = W.Drive

local D = W.Driver
local GOLD_STEPS = { "heading", "body", "sub", "caption" } -- the take gives up size down the scale (round 30)
local CRYSTAL_GAP = 5 -- (arcane fx) clear space between the shard count and its crystal

---------------------------------------------------------------------------
-- Building the console
---------------------------------------------------------------------------

-- (2.6.0 look) the console's flat cards (T.FlatCard). The scroll content lies straight on the window's own art (UI.Window's
-- winbg on Classic; on the other themes a black-to-nightTop gradient, T.RegisterBackdrop), which no one token matches: a
-- token fill would show as a lighter or darker panel somewhere on that gradient. So the fill is see-through (alpha 0):
-- the card is exactly the surface behind it, and its 1 px "line" edge draws it. (The red, gold and goldDeep bordered
-- alert cards keep their own look.)
local FLAT = { surface = "panel", alpha = 0 }

-- (2.3; design 1 J, 2.6.0) The fuel gauge: the Soul Shard count and the soul shard picture (Media/soulshard, the
-- maintainer's design C, still at every effects setting): "12" and the shard, white (red when it warns). The picture is
-- the label, so no word "shards" stands in the strip; the tooltip has the words ("12 shards", "1 shard"), and so do
-- the strip's words when the picture cannot be made. D.PaintFuel sets them; g:SetShards(words, colour, count) fits the
-- gauge's width to what it shows (g.w is that width), so a row's layout reads the real room. w, h and px are the first
-- size and the type size, a T.SIZE name (the mini console passes "caption" too: nothing is smaller).
function D.FuelGauge(parent, w, h, px)
	local g = CreateFrame("Frame", nil, parent)
	g:SetSize(w, h)
	g.w = w
	g.num = T.Text(g, px or "caption", "white", "CENTER", "medium", "OVERLAY")
	g.num:SetPoint("LEFT", g, "LEFT", 0, 0)
	g.num:SetWidth(w)
	g.num:SetText("")
	g.ch = h
	-- g:SetShards(words, colour, count): words is the count in words ("12 shards"), count its number ("12"). With the
	-- picture on (g:SetCrystal) the gauge shows the number and the picture after it; with no picture, or no number to go
	-- with the words, it shows the words, so a bare number is never what stands there. No words: nothing (an unknown count).
	function g:SetShards(words, colour, count)
		self.shardText, self.shardColour, self.shardCount = words, colour, count
		local picture = self.crystalOn == true and words ~= "" and count ~= nil
		local text = picture and tostring(count) or words
		self.num:SetWidth(200) -- room first, so the text is fitted at its own size
		self.num:SetText(text)
		self.num:SetTextColor(T.RGB(colour))
		local tw = text == "" and 1 or math.ceil(textW(self.num) * 1.06) + 2
		self.textW = tw -- the number's (or the words') own room, without the picture
		-- the picture right after the number, inside the gauge: the gauge grows by its room (a gap, the picture, a spare 3),
		-- so every layout that reads g.w keeps it clear of the next thing
		if picture then tw = tw + CRYSTAL_GAP + self.ch + 3 end
		self.w = tw
		self.picShown = picture
		if self.crystal then self.crystal:SetShown(picture) end
		self.num:SetWidth(text == "" and 1 or math.ceil(textW(self.num) * 1.06) + 2)
		self:SetWidth(tw)
	end
	-- g:SetCrystal(on): the soul shard picture as the gauge's label, a plain texture made on first use. It does not need
	-- W.FX and never turns. If it cannot be made (no texture), the gauge keeps its words. Call it before SetShards, which
	-- makes the room.
	function g:SetCrystal(on)
		on = on == true
		if on and not self.crystal then
			local okT, tex = pcall(T.Tex, self, "soulshard", "OVERLAY")
			if okT and tex then
				pcall(tex.SetSize, tex, self.ch, self.ch)
				pcall(tex.SetPoint, tex, "RIGHT", self, "RIGHT", -3, 0)
				self.crystal = tex
			end
		end
		self.crystalOn = on and self.crystal ~= nil
		if self.crystal and not self.crystalOn then self.crystal:Hide() end
	end
	g:EnableMouse(true)
	-- the one tooltip of the gauge (never a second): the count in words as its title, the translated count words
	-- D.PaintFuel puts on the strip when there is no picture ("12 shards"), then what the count is made of
	local function shardTip() return W.L["Soul Shards"] end -- (a tooltip's title: the kind the text fit coverage counts as self-sizing)
	T.Tip(g, function()
		local words = g.shardText
		return type(words) == "string" and words ~= "" and words or shardTip()
	end, function()
		local _, _, tip = D.FuelInfo()
		return tip
	end)
	return g
end

-- the status strip, one line: the dot and word, "· 50s to Undercity" (a button: the sheet),
-- and today's take on the right, "8g today (16)" (a click: Earnings)
local function buildStatus(v)
	local s = CreateFrame("Frame", nil, v)
	s:SetPoint("TOPLEFT", v.up, "TOPLEFT", PAD, -2)
	s:SetPoint("TOPRIGHT", v.up, "TOPRIGHT", -PAD, -2)
	s:SetHeight(STRIP_H)
	v.statusBox = s
	s.dot = T.Circle(s, 10, "off", "ARTWORK")
	s.dot:SetPoint("LEFT", s, "LEFT", 4, 0)
	s.halo = noGlow() -- (design 1) no halo round the status dot; Draw.lua still colours and shows it
	s.word = T.Text(s, "body", "white", "LEFT", "bold")
	s.word:SetPoint("LEFT", s.dot, "RIGHT", 8, 0)
	s.word:SetWidth(60)
	-- (2.3) the Soul Shard gauge right of the words, the number on it
	s.fuel = D.FuelGauge(s, 34, 16, "caption")
	s.fuel:SetPoint("LEFT", s.word, "RIGHT", 6, 0)
	-- "· 50s to Undercity  ›": opens the price and place sheet
	local fare = CreateFrame("Button", nil, s)
	fare:SetPoint("LEFT", s.fuel, "RIGHT", 2, 0)
	fare:SetSize(160, 26)
	fare:RegisterForClicks("LeftButtonUp")
	fare.fill = T.PillFill(fare, "card", 26, "BACKGROUND", 0)
	fare.fill:SetColor("card") -- (design 1 J) a row with its chevron at the end, not a lone ">"
	fare.text = T.Text(fare, "body", "white", "LEFT", "regular")
	fare.text:SetPoint("LEFT", fare, "LEFT", 5, 0)
	fare.text:SetPoint("RIGHT", fare, "RIGHT", -16, 0)
	fare.text.wuberMin = T.SIZE.caption -- (round 9) a long place name fits by size (down to 11), not "..."
	fare.chev = T.Icon(fare, "back", 9, "muted", "OVERLAY")
	fare.chev:SetPoint("RIGHT", fare, "RIGHT", -5, 0)
	Try(fare.chev, "SetRotation", math.pi)
	safeScript(fare, "OnEnter", function(self) self.fill:SetColor("hover") end)
	safeScript(fare, "OnLeave", function(self) self.fill:SetColor("card") end)
	T.Press(fare, { fill = fare.fill })
	safeScript(fare, "OnClick", function() D.ShowSheet(RaidMode() and "raidpick" or "sheet") end)
	T.Tip(fare, function() return RaidMode() and W.L["No charge for your raid"] or W.L["Price and place"] end, function()
		if RaidMode() then return W.L["Raid summons cost nothing and are only for your own raid. Click to pick which Warlocks summon."] end
		return W.L["Your fare and where you summon riders to. Click to change them, or the name riders see."]
	end)
	v.fare = fare
	s.rides = T.Text(s, "body", "muted", "RIGHT", "regular")
	s.rides:SetPoint("RIGHT", s, "RIGHT", -2, 0)
	s.rides:SetWidth(90)
	s.gold = T.Text(s, "heading", "gold", "RIGHT", "bold")
	s.gold:SetPoint("RIGHT", s.rides, "LEFT", -3, 0)
	s.gold:SetWidth(60)
	local today = CreateFrame("Frame", nil, s)
	today:SetPoint("RIGHT", s, "RIGHT", 0, 0)
	today:SetSize(124, STRIP_H)
	today:EnableMouse(true)
	safeScript(today, "OnMouseUp", function() D.ShowScreen("earnings") end)
	T.Press(today)
	T.Tip(today, function() return RaidMode() and W.L["Summoned tonight"] or W.L["Today"] end, function()
		if RaidMode() then return W.L["Raiders your Warlocks summoned in the last six hours. Click for your earnings from selling."] end
		return W.L["Gold and (rides) since midnight. Click for your earnings: which hours pay best."]
	end)
	v.today = today
	-- (round 9) the fare's room reaches under the take's frame: the fare is on top there, so a click
	-- by its arrow opens the price sheet
	fare:SetFrameLevel(today:GetFrameLevel() + 2)
	local line = T.Line(v.up, "line", 0.7)
	line:SetHeight(1)
	line:SetPoint("TOPLEFT", v.up, "TOPLEFT", PAD, -(STRIP_H + 4))
	line:SetPoint("TOPRIGHT", v.up, "TOPRIGHT", -PAD, -(STRIP_H + 4))
	v.status = s
end

-- The status strip is planned, then placed (text fit group 6), once a paint:
--   statusMeasures(v)           every width the strip may need, each at the size it would be drawn at; nothing is moved
--   planStatus(m, was, combat)  numbers in, the layout out; nothing is measured or moved
--   placeStatus(v, m, plan)     sets what the plan says, whatever stood there before
-- The ladder: what row one gives up, in this order, to keep the fare whole beside it. Nothing; the fare narrows to its
-- smallest size, then the take a size smaller three times, then the fare on two lines, all while "today (16)" stays whole;
-- only then "(16)" for "today (16)" (its tooltip says Today); the take on two lines beside it. (The soul shard picture is the
-- shard count's label: it never gives way.)
-- The first rung with room for the fare is the layout.
-- The fare's row is one rule: the fare has a row of its own under the strip exactly when no rung holds it. A fight never
-- moves it (the rows under the strip, the big button's slot with them, move by that row): it keeps the row of the last paint
-- until the fight ends.
-- Every width is measured from the words alone (never from the size, the form or the row the last paint left), so the same
-- words give the same plan however often it is asked and whatever stood before: nothing can flip, and nothing needs a
-- second look.
local FARE_ROW = 30 -- the fare pill (26) and a gap of 4

-- the room two lines need at the smallest size: the wider line of the best split. A line may break at a space, and either
-- side of a Chinese, Japanese or Korean character (no spaces there). (2.4 fix round, HUNT-130: "Booty Bay" was cut)
local function splitNeed(text, need)
	local plain = text:gsub("|c%x%x%x%x%x%x%x%x", ""):gsub("|r", "")
	local chars = {}
	for ch in plain:gmatch("[%z\1-\127\194-\244][\128-\191]*") do chars[#chars + 1] = ch end
	local function wide(ch) return ch and ch:find("^[\227-\237]") ~= nil end
	local best = need(plain, "caption")
	for i = 1, #chars - 1 do
		if chars[i] == " " or wide(chars[i]) or wide(chars[i + 1]) then
			local left = table.concat(chars, "", 1, i):gsub("%s+$", "")
			local right = table.concat(chars, "", i + 1):gsub("^%s+", "")
			if left ~= "" and right ~= "" then best = math.min(best, math.max(need(left, "caption"), need(right, "caption"))) end
		end
	end
	return math.ceil(best) + 22
end

-- statusMeasures(v) -> m: the widths as the game draws them, with the kit's margin (T.FitWidth: the game's own measure, in the
-- client's font too for Russian, Korean and Chinese).
--   m.room   the strip less the dot and the word
--   m.fuel   the shard count as it stands, with its picture
--   m.rides  full; short ("(16)", nil when the words have no short form); small (the form in use at the smallest size, for
--            the take on two lines)
--   m.gold   the take at each of GOLD_STEPS
--   m.fare   nil while the pill is hidden (a crew helper's strip), else w (its own size), own (w with the spare the first rung
--            asks), min (its smallest size), two (two lines)
-- The probe is the kit's own label (fs nil), never the strip's labels: a label fitted to a smaller size or to two lines by the
-- last paint measures the same as a fresh one.
local function statusMeasures(v)
	local s, fs = v.status, v.fare.text
	local function words(text, size, weight) return math.ceil(T.FitWidth(nil, text, size, weight)) + 1 end
	-- (round 13, I18) the word with a little spare: the game draws it a touch wider than measured
	local m = { strip = SLOT_W, wordW = math.ceil(textW(s.word) * 1.06) + 1 }
	m.room = SLOT_W - 22 - m.wordW - (s.pioneerShift or 0) -- (a Pioneer's badge before the dot takes room too)
	m.fuel = s.fuel and N(s.fuel.w) or 34 -- (design 1 J) the shard words' width
	-- (round 13, I18) "today (16)" may say only "(16)"; both forms come from the day's count (s.todayRides, Draw.lua), so the
	-- form shown last paint decides nothing
	local n = s.todayRides
	m.ridesFull = n and W.Lf("today (%s)", n) or s.rides.wuberText or S(s.rides:GetText()) or ""
	m.ridesShort = n and ("(" .. n .. ")") or nil
	m.rides = { full = words(m.ridesFull, "body", "regular"), short = m.ridesShort and words(m.ridesShort, "body", "regular") or nil,
		small = words(m.ridesShort or m.ridesFull, "caption", "regular") }
	-- (round 47, AUD-160) the take is measured at every size it may take: its size from the last paint decides nothing
	local take = s.gold.wuberText or S(s.gold:GetText()) or ""
	m.gold = {}
	for i, size in ipairs(GOLD_STEPS) do m.gold[i] = words(take, size, "bold") end
	-- (round 47, AUD-161) a hidden fare pill needs no room
	if v.fare:IsShown() then
		-- (round 9) plus 5 left, 16 for the chevron and a spare 3
		local text = fs.wuberText or ""
		local function need(t, size) return T.FitWidth(nil, t, size, fs.wuberWeight) end
		local w = math.ceil(need(text, "body")) + 24
		m.fare = { w = w, own = math.ceil(w * 1.06), min = math.ceil(need(text, "caption")) + 24, two = splitNeed(text, need) }
	end
	return m
end

-- planStatus(m, was, combat) -> plan. was: the plan of the last paint (only its fareRow is read, and only in a fight).
-- plan: fareRow (the fare has the row under the strip), rides ("full" or "short"), gold (an index
-- of GOLD_STEPS), stacked (the take on two lines), ridesW, goldW, take (the take's room), and for a shown fare fareLines, fareW.
local function planStatus(m, was, combat)
	local fare, rides, gold = m.fare, m.rides, m.gold
	local form = rides.short and "short" or "full"
	local rungs = {}
	local function rung(ridesForm, step, need, stacked)
		local take = stacked and (math.max(rides.small, gold[step]) + 3) or (rides[ridesForm] + gold[step] + 6)
		rungs[#rungs + 1] = { rides = ridesForm, gold = step, need = need, stacked = stacked == true, take = take,
			room = m.room - (m.fuel + 8) - take }
	end
	rung("full", 1, "own")
	for step = 1, #gold do rung("full", step, "min") end
	rung("full", #gold, "two")
	if form ~= "full" then
		rung(form, #gold, "two")
	end
	rung(form, #gold, "two", true)
	-- the first rung with room for the fare beside the take (inRow), or for row one's own parts alone
	local function first(inRow)
		for i, r in ipairs(rungs) do
			if r.room >= (inRow and fare[r.need] or 0) then return i end
		end
	end
	-- (fare.cut: the game drew these words cut in row one, whatever was measured: no rung holds them)
	local fits = fare and not fare.cut and first(true) or nil
	-- its own row exactly when no rung holds it (a hidden fare has none); a fight moves nothing under the strip
	local row = fare ~= nil and fits == nil
	if combat then row = was ~= nil and was.fareRow == true end
	local r
	if not fare then
		r = rungs[1] -- (round 47, AUD-161) a hidden fare asks nothing of row one: no short word, no smaller take
	elseif row then
		r = rungs[first(false) or #rungs] -- its own row: row one gives way only as far as its own parts need
	else
		r = rungs[fits or #rungs] -- (in a fight no rung may hold it: the last one, squeezed, until the fight ends)
	end
	local plan = { fareRow = row, rides = r.rides, gold = r.gold, stacked = r.stacked, take = r.take,
		ridesW = r.stacked and rides.small or rides[r.rides], goldW = gold[r.gold] }
	if fare and row then
		-- one line at its own size, as wide as its words, the strip's width at most
		plan.fareLines, plan.fareW = 1, math.min(m.strip, fare.w)
	elseif fare then
		local two = r.need == "two"
		local w = two and math.min(fare.min, math.max(60, r.room)) or fare.w
		plan.fareLines = two and 2 or 1
		plan.fareW = math.max(math.min(60, math.max(r.room, 20)), math.min(r.room, w)) -- (design 1 J) never wider than the room the take leaves
		if two then plan.fareW = math.max(plan.fareW, math.min(r.room, fare.two)) end -- two lines hold their longer line
	end
	return plan
end

-- placeStatus(v, m, plan): every size, word, width and anchor the plan names, set whatever the last paint left
local function placeStatus(v, m, plan)
	local s, fs = v.status, v.fare.text
	local function size(label, name, weight)
		if label.wuberBase ~= T.SIZE[name] or label.wuberPx ~= T.SIZE[name] then pcall(T.SetFont, label, name, weight) end
	end
	s.word:SetWidth(m.wordW)
	local rides = plan.rides == "short" and m.ridesShort or m.ridesFull
	if (s.rides.wuberText or S(s.rides:GetText()) or "") ~= rides then s.rides:SetText(rides) end
	size(s.gold, GOLD_STEPS[plan.gold], "bold")
	size(s.rides, plan.stacked and "caption" or "body", "regular")
	if (s.stacked == true) ~= plan.stacked then
		s.stacked = plan.stacked
		s.gold:ClearAllPoints()
		s.rides:ClearAllPoints()
		if plan.stacked then
			s.gold:SetPoint("TOPRIGHT", s, "TOPRIGHT", -2, -3)
			s.rides:SetPoint("BOTTOMRIGHT", s, "BOTTOMRIGHT", -2, 3)
		else
			s.rides:SetPoint("RIGHT", s, "RIGHT", -2, 0)
			s.gold:SetPoint("RIGHT", s.rides, "LEFT", -3, 0)
		end
	end
	s.rides:SetWidth(plan.ridesW)
	s.gold:SetWidth(plan.goldW)
	v.today:SetWidth(plan.take + (plan.stacked and 1 or 4))
	-- the fare's row: the strip stays where it is and the console under it (v.up, the scroll) starts lower by the row.
	-- v.stripExtra is read by Draw.lua's drawControls later in the same paint, and the paint ends by docking the big button
	-- over its slot (D.SyncDock), so nothing is asked to draw again
	local extra = plan.fareRow and FARE_ROW or 0
	if v.stripExtra ~= extra then
		v.stripExtra = extra
		s:ClearAllPoints()
		s:SetPoint("TOPLEFT", v.up, "TOPLEFT", PAD, extra - 2)
		s:SetPoint("TOPRIGHT", v.up, "TOPRIGHT", -PAD, extra - 2)
		v.fare:ClearAllPoints()
		if plan.fareRow then v.fare:SetPoint("TOPLEFT", s, "BOTTOMLEFT", 0, -2) else v.fare:SetPoint("LEFT", s.fuel, "RIGHT", 2, 0) end
	end
	if not m.fare then return end
	-- two lines at the smallest size (the strip is tall enough), or one line fitted by size (T.Fit), never "..."
	local two = plan.fareLines == 2
	if two and not fs.wuberLines then
		fs.wuberMin = nil
		pcall(T.SetFont, fs, "caption", fs.wuberWeight)
		fs.wuberLines = 2
		fs:SetHeight(STRIP_H)
	elseif not two and fs.wuberLines then
		fs.wuberLines = nil
		fs.wuberMin = T.SIZE.caption
		pcall(T.SetFont, fs, "body", fs.wuberWeight)
		pcall(fs.SetWordWrap, fs, false)
	end
	v.fare:SetWidth(plan.fareW)
	fs.wuberRoom = plan.fareW - 21 -- (the room before the strip is laid out)
	T.Fit(fs)
end

-- The strip's widths follow its words: the word, the take on the right, the fare between.
local function layStatus(v)
	local m, combat = statusMeasures(v), inCombat()
	local plan = planStatus(m, v.statusPlan, combat)
	placeStatus(v, m, plan)
	-- the game's own answer: placed in row one and still cut at its smallest size (a client font drawn larger than measured, a
	-- word that will not break): planned once more with that known, which gives it its own row out of a fight
	local fs = v.fare.text
	if m.fare and not plan.fareRow and not combat and T.poppins == false and (fs.wuberText or ""):find("[\128-\255]") and Try(fs, "IsTruncated") == true then
		m.fare.cut = true
		plan = planStatus(m, v.statusPlan, combat)
		placeStatus(v, m, plan)
	end
	v.statusPlan = plan
end

-- The hero card's fill (the author's pick "06 v2"): a filled portal-violet card, bright at the top
-- left and deepening to night at the bottom right. Two rounded 9-slices lie over the dark
-- card: a violet one that fades left to right and a dark one that deepens top to bottom
-- (vertex gradients: SetGradient, or SetGradientAlpha on older clients, or a flat middle
-- shade). Shared with the floating big button (Drive_Button.lua's face).
-- D.HeroFill(frame, w, h, radius, sub) -> fill; fill:Paint(lit 0..1); fill:SetShown(on)
do
	local COL = { TL = 1, L = 1, BL = 1, T = 2, M = 2, B = 2, TR = 3, R = 3, BR = 3 }
	local ROW = { TL = 1, T = 1, TR = 1, L = 2, M = 2, R = 2, BL = 3, B = 3, BR = 3 }
	-- orient HORIZONTAL: a1 left, a2 right; VERTICAL: a1 bottom, a2 top (as the game has it)
	local function ramp(t, orient, c, a1, a2)
		local r, g, b = T.RGB(c)
		local ok = false
		if type(CreateColor) == "function" and t.SetGradient then
			ok = pcall(t.SetGradient, t, orient, CreateColor(r, g, b, a1), CreateColor(r, g, b, a2))
		end
		if not ok and t.SetGradientAlpha then
			ok = pcall(t.SetGradientAlpha, t, orient, r, g, b, a1, r, g, b, a2)
		end
		if not ok then t:SetVertexColor(r, g, b, (a1 + a2) / 2) end
	end
	local Fill = {}
	Fill.__index = Fill
	function Fill:Paint(lit)
		lit = math.max(0, math.min(1, N(lit) or 1))
		if self.lit == lit then return end
		self.lit = lit
		local w, h, r = self.w, self.h, self.r
		local xs = { 0, r / w, 1 - r / w, 1 }
		local ys = { 0, r / h, 1 - r / h, 1 }
		local function violet(x) return lit * (0.95 - 0.78 * x) end -- across: lit to dim
		local function night(y) return 0.6 * y end                    -- down: clear to dark
		for k, t in pairs(self.violet.parts) do
			ramp(t, "HORIZONTAL", "accent", violet(xs[COL[k]]), violet(xs[COL[k] + 1]))
		end
		for k, t in pairs(self.night.parts) do
			ramp(t, "VERTICAL", "card", night(ys[ROW[k] + 1]), night(ys[ROW[k]]))
		end
	end
	function Fill:SetShown(on)
		self.violet:SetShown(on)
		self.night:SetShown(on)
	end
	function D.HeroFill(frame, w, h, radius, sub)
		sub = sub or 1
		local f = setmetatable({ w = w, h = h, r = radius or 16 }, Fill)
		f.violet = T.NineSlice(frame, "rounded", f.r, 0.25, "BACKGROUND", sub)
		f.night = T.NineSlice(frame, "rounded", f.r, 0.25, "BACKGROUND", sub + 1)
		f.parts = f.violet.parts -- (marks it a slice for the button's skin)
		f:Paint(1)
		return f
	end
end

-- The hero card: the big button's slot (the lower part; the secure WuberDriveButton is laid
-- over it) under a band that holds the Skip pill. The card's violet fill, rim and glow are
-- drawn here; docked, the button shows only its words and its accent line on top.
local function buildSlot(v)
	local hero = CreateFrame("Frame", nil, v)
	hero:SetPoint("TOPLEFT", v.up, "TOPLEFT", PAD, -(STRIP_H + 10))
	hero:SetSize(SLOT_W, HERO_H)
	hero.glow = T.StateGlow(hero, "accent", 1, 14) -- (design 1) the big button keeps its state glow until its own redesign
	hero.glow:SetAlpha(0.5) -- strength by region alpha (D.HERO_LOOK)
	hero.rim = T.Rounded(hero, "glow", 17, "BACKGROUND", -2, 1.5)
	hero.bg = T.Rounded(hero, "hover", 16, "BACKGROUND", 0)
	hero.fill = D.HeroFill(hero, SLOT_W, HERO_H, 16, 1)
	-- a light that sweeps across once when a new click becomes due (moves; never scales)
	hero.shine = T.Tex(hero, "shimmer", "ARTWORK")
	hero.shine:SetSize(90, HERO_H - 6)
	hero.shine:SetPoint("LEFT", hero, "LEFT", 0, 0)
	hero.shine:SetAlpha(0)
	hero.shine:Hide()
	hero:EnableMouse(true)
	T.Tip(hero, W.L["The big button"], function()
		local plan = DR.button and DR.button.plan or dr("Plan")
		local say = type(plan) == "table" and S(plan.say)
		return (say and (say .. "\n\n") or "") .. W.L["Its words always say what your next click does: summon, accept the gold, thank. Bind a key to it in Settings."]
	end)
	v.hero = hero

	local slot = CreateFrame("Frame", nil, v)
	slot:SetPoint("BOTTOMLEFT", hero, "BOTTOMLEFT", 0, 0)
	slot:SetSize(SLOT_W, SLOT_H)
	-- what the button would say (seen only while no button is docked over the slot)
	slot.bar = CreateFrame("Frame", nil, slot)
	slot.bar:SetPoint("BOTTOMLEFT", slot, "BOTTOMLEFT", 16, 0) -- S3: the whole bottom, between the corners
	slot.bar:SetPoint("BOTTOMRIGHT", slot, "BOTTOMRIGHT", -16, 0)
	slot.bar:SetHeight(3)
	slot.barFill = T.PillFill(slot.bar, "off", 3, "ARTWORK", 0)
	slot.title = T.Text(slot, "display", "white", "LEFT", "bold")
	slot.title:SetPoint("BOTTOMLEFT", slot, "LEFT", 20, 2)
	slot.title:SetPoint("BOTTOMRIGHT", slot, "RIGHT", -16, 2)
	slot.title.wuberMin = T.SIZE.heading
	slot.sub = T.Text(slot, "body", "white", "LEFT", "regular")
	slot.sub:SetPoint("TOPLEFT", slot, "LEFT", 20, -6)
	slot.sub:SetPoint("TOPRIGHT", slot, "RIGHT", -16, -6)
	T.Lines(slot.sub, 2)
	slot:EnableMouse(true)
	T.Tip(slot, W.L["The big button"], function()
		local plan = DR.button and DR.button.plan or dr("Plan")
		local say = type(plan) == "table" and S(plan.say)
		return (say and (say .. "\n\n") or "") .. W.L["Its words always say what your next click does: summon, accept the gold, thank. Bind a key to it in Settings."]
	end)
	v.slot = slot

	-- Skip: a small pill in the card's top band (never over the button)
	local skip = CreateFrame("Button", nil, hero)
	skip:SetSize(58, 26)
	skip:RegisterForClicks("LeftButtonUp")
	skip:SetPoint("TOPRIGHT", hero, "TOPRIGHT", -12, -6)
	skip.fill = T.PillFill(skip, "white", 26, "BACKGROUND", 0)
	skip.fill:SetColor("white", 0.12)
	skip.label = T.Text(skip, "sub", "white", "CENTER", "medium")
	skip.label:SetPoint("CENTER", skip, "CENTER", 0, 0)
	-- (text fit) the pill follows its word ("Überspringen" ran past the 58 px pill to the card's edge): its box grows it to
	-- the left (its right edge stays 12 inside the card), never past the card; "Skip" keeps the 58 px it always had.
	-- The word spans the pill less 10 a side, so the kit can shrink it when the card is full.
	skip.label:ClearAllPoints()
	skip.label:SetPoint("LEFT", skip, "LEFT", 10, 0)
	skip.label:SetPoint("RIGHT", skip, "RIGHT", -10, 0)
	T.Box(skip.label, skip, { min = 58, pad = 20 })
	skip.label:SetText(W.L["Skip"])
	safeScript(skip, "OnEnter", function(self) self.fill:SetColor("white", 0.2) end)
	safeScript(skip, "OnLeave", function(self) self.fill:SetColor("white", 0.12) end)
	T.Press(skip, { fill = skip.fill })
	safeScript(skip, "OnClick", function()
		local block = call(IsShiftKeyDown) == true
		-- (AUD-196) "and blocked" only when Skip really put them on the blocklist: a rider only owed a
		-- sorry (or a raider) is just skipped, so Shift-click gets the plain Skip's toast
		local list = type(DR.db) == "table" and DR.db.blocklist
		local target = block and dr("SkipTarget")
		local key = type(target) == "table" and W.Key and call(W.Key, target.name)
		local was = key and type(list) == "table" and list[key] ~= nil
		local c = call(DR.Skip, block)
		if type(c) == "table" then
			local now = key and type(list) == "table" and list[key] ~= nil
			toast((block and now and not was) and W.Lf("%s is skipped and blocked", short(c.name)) or W.Lf("%s is skipped", short(c.name)), "info")
		end
		D.Refresh()
	end)
	T.Tip(skip, W.L["Skip"], function()
		local c = dr("SkipTarget")
		local who = type(c) == "table" and short(c.name) or W.L["this rider"]
		return W.Lf("Skip %s: off the list, nothing is said. Shift-click: skip and block.", who)
	end)
	skip:Hide()
	v.skip = skip

	-- Part-time clock: small pill in the card's top band (left of Skip)
	local clock = CreateFrame("Button", nil, hero)
	clock:SetSize(48, 26)
	clock:RegisterForClicks("LeftButtonUp")
	clock:SetPoint("TOPLEFT", hero, "TOPLEFT", 12, -6)
	clock.fill = T.PillFill(clock, "white", 26, "BACKGROUND", 0)
	clock.fill:SetColor("white", 0.12)
	clock.label = T.Text(clock, "sub", "white", "CENTER", "medium")
	clock.label:SetPoint("LEFT", clock, "LEFT", 8, 0)
	clock.label:SetPoint("RIGHT", clock, "RIGHT", -8, 0)
	T.Box(clock.label, clock, { min = 48, pad = 16 })
	clock.label:SetText("--")
	safeScript(clock, "OnEnter", function(self) self.fill:SetColor("white", 0.2) end)
	safeScript(clock, "OnLeave", function(self)
		local m = D.ShiftMinutes()
		self.fill:SetColor(m > 0 and "accent" or "white", m > 0 and 0.35 or 0.12)
	end)
	T.Press(clock, { fill = clock.fill })
	safeScript(clock, "OnClick", function() D.CycleShiftMinutes() end)
	T.Tip(clock, W.L["Part-time clock"], function()
		local m = D.ShiftMinutes()
		local Tip = m == 0 and W.L["Open until I close"] or W.Plural(m, "Open for %d minute", "Open for %d minutes")
		return Tip .. "\n\n" .. W.L["Click to cycle 15, 30, 60 minutes, or until you close. When time is up, Wuber turns on Last ride so waiting riders are still summoned."]
	end)
	T.Reserve(clock, { "--", W.Lf("%dm", 15), W.Lf("%dm", 30), W.Lf("%dm", 60) })
	v.clock = clock
end

-- (Group Finder, B1) Called only from a button's OnClick that has just taken the driver offline, AFTER the offline call,
-- so going offline completes even when the game refuses the removal. Never from D.SetOnline (it may run without a click).
function D.DelistOnOffline()
	local GF = W.GroupFinder
	if type(GF) ~= "table" or type(GF.On) ~= "function" or not GF.On() then return end
	local ok, err = pcall(GF.Delist)
	if not ok then W.Error("GroupFinder delist", err) end
end

-- (text fit) the pieces a pill's words may break between onto its second line: words (with their space), and each
-- full-width character (Chinese, Korean) on its own
local function rowPieces(text)
	local out, cur, i = {}, "", 1
	while i <= #text do
		local c = text:byte(i)
		local n = c >= 240 and 4 or (c >= 224 and 3 or (c >= 192 and 2 or 1))
		local ch = text:sub(i, i + n - 1)
		if n >= 3 then
			if cur ~= "" then out[#out + 1] = cur end
			out[#out + 1], cur = ch, ""
		else
			cur = cur .. ch
			if ch == " " then out[#out + 1], cur = cur, "" end
		end
		i = i + n
	end
	if cur ~= "" then out[#out + 1] = cur end
	return out
end

-- (text fit) every word each pill of the Drive row can show fits it at the width it was given: the game's width of the
-- words in the label's full font, times 1.08, within the pill less its height, on one line or two (a tall pill)
local function rowFits(v, words)
	local raw = v:CreateFontString(nil, "OVERLAY")
	raw:Hide()
	pcall(raw.SetWordWrap, raw, false)
	local fits = true
	for _, row in ipairs(words) do
		local pill, fs = row[1], row[1].label
		pcall(T.SetFont, raw, fs.wuberBase, fs.wuberWeight or "medium")
		local room = (tonumber((pill:GetWidth())) or 0) - (tonumber((pill:GetHeight())) or 0)
		local lines = (tonumber((pill:GetHeight())) or 0) >= 34 and 2 or 1
		local function wid(s)
			raw:SetText((s:gsub("%s+$", "")))
			return (tonumber((raw:GetStringWidth())) or 0) * 1.08
		end
		for _, t in ipairs(row[2]) do
			t = tostring(t or "")
			if wid(t) > room then
				local used, line = 1, ""
				for _, p in ipairs(rowPieces(t)) do
					if wid(p) > room then used = lines + 1 break end
					if line ~= "" and wid(line .. p) > room then used, line = used + 1, p else line = line .. p end
				end
				if used > lines then fits = false end
			end
		end
	end
	raw:SetText("")
	return fits
end

-- Open / Close, Pause / Resume, Advertise
local function buildControls(v)
	local w = math.floor((SLOT_W - 16) / 3)
	local y = -(STRIP_H + 10 + HERO_H + 12)
	v.open = T.Pill(v, W.LC("button", "Open"), "primary", w, PILL_H)
	v.open:SetPoint("TOPLEFT", v.up, "TOPLEFT", PAD, y)
	safeScript(v.open, "OnClick", function()
		if inCombat() and not IsOpen() then toast(RaidMode() and W.L["Starting works after the fight"] or W.L["Opening works after the fight"], "warn") return end
		if RaidMode() and not IsOpen() then
			local can, why = dr("CanRunRaid")
			if can == false then toast(S(why) or W.L["You need lead or assist"], "warn") return end
		end
		local wasOpen = IsOpen()
		D.SetOnline(not wasOpen)
		if wasOpen and not IsOpen() then D.DelistOnOffline() end
	end)
	T.Tip(v.open, function()
		if RaidMode() then return IsOpen() and W.L["Close"] or W.L["Start"] end
		return IsOpen() and W.L["Close"] or W.LC("button", "Open")
	end, function()
		if RaidMode() then
			if IsOpen() then return W.L["Stop raid summons. Nobody new is queued; your Warlocks' buttons go quiet."] end
			return W.L["Start raid summons: raiders who type 123 (or summ) in raid chat, or ask in Wuber, are queued and your Warlocks summon them one by one. No charge, no adverts, no invites."]
		end
		if IsOpen() then
			local busyMins = D.Role() == "driver" and N(dr("BusySoon")) or nil
			local t = W.L["Stop taking riders. If riders are still with you, Wuber asks first. You vanish from the map."]
			if busyMins then return W.Lf("Busy hour in %d min", busyMins) .. ". " .. t end
			return t
		end
		-- (2.4.8) Open is disabled until the crew is in the group: the tip says why and what to do
		if dr("IsCaptain") ~= false and dr("CrewStops") == true then return D.OPEN_WHY.crew end
		local t = W.L["Start taking riders: Wuber shows you on riders' maps, answers whispers and invites people who ask."]
		if advertOn() then t = t .. " " .. W.L["This click also posts one advert line in public chat (Settings: Post an advert when I go online)."] end
		return t
	end)
	v.pause = T.Pill(v, W.L["Pause"], "dark", w, PILL_H)
	v.pause:SetPoint("LEFT", v.open, "RIGHT", 8, 0)
	safeScript(v.pause, "OnClick", function()
		if not IsOpen() then return end -- dimmed while closed: a click changes nothing (AUD-195)
		D.SetPaused(not IsPaused())
	end)
	T.Tip(v.pause, function() return IsPaused() and W.L["Resume"] or W.L["Pause"] end, function()
		if RaidMode() then
			if IsPaused() then return W.L["Summon raiders again."] end
			return W.L["A short break: raiders can still ask and stay in the queue, but nobody is summoned until you resume."]
		end
		if IsPaused() then return W.L["Start inviting new riders again."] end
		return W.L["A short break: no new invites. Riders already in your group are still summoned and paid."]
	end)
	-- raid summons: who summons (in place of Advertise)
	-- (round 13, I17) "Warlocks": "Summoners" didn't fit its pill ("Summone...")
	v.pick = T.Pill(v, W.L["Warlocks"], "dark", w, PILL_H)
	v.pick:SetPoint("LEFT", v.pause, "RIGHT", 8, 0)
	safeScript(v.pick, "OnClick", function() D.ShowSheet("raidpick") end)
	T.Tip(v.pick, W.L["Warlocks"], W.L["Pick which Warlocks in your raid summon, and in what order. Each one with Wuber gets a card to say yes."])
	-- (round 13, I18) its one word has the pill's width, less a small inset (not half its height)
	v.pick.label:SetPoint("LEFT", v.pick, "LEFT", 10, 0)
	v.pick.label:SetPoint("RIGHT", v.pick, "RIGHT", -10, 0)
	v.pick:Hide()
	v.advert = T.Pill(v, W.L["Advertise"], "dark", w, PILL_H)
	v.advert:SetPoint("LEFT", v.pause, "RIGHT", 8, 0)
	safeScript(v.advert, "OnClick", function()
		-- only reached when the secure button isn't over it: say why not
		if not IsOpen() then toast(W.L["Open first, then advertise"], "info") return end
		local _, why, wait = D.AdvertPlan()
		toast(D.AdvertWhy(why, wait), "warn")
	end)
	T.Tip(v.advert, W.L["Advertise"], function()
		local plan, why = D.AdvertPlan()
		-- paused for the crew: the pill is greyed, the tip says why
		if why == "crew" then return D.AdvertWhy(why) end
		local line = type(plan) == "table" and S(plan.text)
		return W.L["Posts one line in public chat, always starting [Wuber], so riders find you and get the addon."]
			.. (line and ("\n\n" .. line) or "")
			.. "\n\n" .. W.L["Typing your own adverts in Trade? Put Wuber in them: other Wuber players' addons hear it and add you."]
			.. "\n\n" .. W.L["At most once every 15 minutes, never in combat, only when you click. Change the line in Messages."]
	end)
	-- (text fit) Open and Advertise carry the secure Go and Advert overlays, so their size is decided once, here, for every
	-- word each can show, and kept (T.Reserve): in a fight the words change, never the place. The three
	-- pills share the row by those words: each gets what it needs and the rest is shared evenly; when the row is too narrow
	-- for all three, the smaller needs are met first and the widest share what is left. If a word still does not fit its
	-- pill then (the game's own width, the margin 1.08, two lines where a word breaks: rowFits), the row is laid on two
	-- lines, decided here once: Open the whole width, then Pause and Advertise (or Warlocks) half each; the content below
	-- moves down by one row (v.rowExtra, read by Draw). English too (2.6.0): "Advertise!" did not fit a third of the row.
	local words = {
		{ v.open, { W.LC("button", "Open"), W.L["Close"], W.L["Start"] } },
		{ v.pause, { W.L["Pause"], W.L["Resume"] } },
		{ v.advert, { W.L["Advertise"], W.L["Advertise!"], W.Lf("Advert %dm", 15), W.L["In combat"], W.L["No channel"] } },
	}
	if type(T.FitWidth) == "function" and type(T.FlowShare) == "function" then
		local need, total = {}, 3 * w
		for i, row in ipairs(words) do
			local most = 0
			for _, t in ipairs(row[2]) do most = math.max(most, tonumber((T.FitWidth(row[1].label, t))) or 0) end
			need[i] = math.ceil(most) + PILL_H
		end
		-- (rows that flow) T.FlowShare: each its need and the rest evenly; too narrow, the small needs first
		local widths = T.FlowShare(need, total)
		for i = 1, 3 do words[i][1]:SetWidth(widths[i]) end
		if not rowFits(v, words) then
			local half = math.floor((SLOT_W - 8) / 2)
			v.open:SetWidth(SLOT_W)
			v.pause:ClearAllPoints()
			v.pause:SetPoint("TOPLEFT", v.open, "BOTTOMLEFT", 0, -8)
			v.pause:SetWidth(half)
			v.advert:SetWidth(SLOT_W - 8 - half)
			v.rowExtra = PILL_H + 8
			v.up:SetHeight(TOP_FIXED + v.rowExtra)
		end
		v.pick:SetWidth(v.advert:GetWidth()) -- (raid summons: Warlocks stands in Advertise's place)
	end
	if type(T.Reserve) == "function" then
		for _, row in ipairs(words) do T.Reserve(row[1], row[2]) end
		T.Reserve(v.pick, { W.L["Warlocks"] })
	end
end

-- Open state header: full-width card showing YOU ARE OPEN, RIDERS CANNOT SEE YOU, or RIDERS SEE YOU AS BUSY.
function D.BuildOpenHeader(parent, width)
	local w = width or SLOT_W
	local card = T.Card(parent, w, 40, { colour = "card", radius = 14, shadow = false, border = "line" })
	card.title = T.Text(card, "heading", "white", "LEFT", "bold")
	card.title:SetPoint("TOPLEFT", card, "TOPLEFT", 12, -10)
	card.title:SetPoint("TOPRIGHT", card, "TOPRIGHT", -12, -10)
	card.title.wuberMin = T.SIZE.caption
	card.sub = T.Text(card, "caption", "muted", "LEFT", "regular")
	card.sub:SetPoint("TOPLEFT", card.title, "BOTTOMLEFT", 0, -4)
	card.sub:SetPoint("TOPRIGHT", card.title, "BOTTOMRIGHT", 0, -4)
	T.Lines(card.sub, 2)
	if T.poppins == false then
		card.sub.wuberLines = 2
		Try(card.sub, "SetWordWrap", true)
		card.sub.wuberWrapped = true
	end
	local maxBtnW = math.floor((w - 24 - 8) / 2)
	card.invite = T.Pill(card, W.L["Invite my crew"], "primary", 132, 26)
	T.Box(card.invite.label, card.invite, { min = 100, max = maxBtnW, pad = 22, flow = true })
	safeScript(card.invite, "OnClick", function() dr("InviteMissingCrew") end)
	T.Tip(card.invite, W.L["Invite my crew"], W.L["Fills in /invite for each saved crew member not in your group yet."])
	card.find = T.Pill(card, W.L["Find clickers"], "dark", 120, 26)
	T.Box(card.find.label, card.find, { min = 96, max = maxBtnW, pad = 22, flow = true })
	safeScript(card.find, "OnClick", function()
		local UI = W.UI
		if not UI then return end
		if UI.IsShown and not UI.IsShown() and UI.MayOpen then
			local mayOpen, why = UI.MayOpen("mini")
			if not mayOpen then
				toast(why == "cinematic" and W.L["Not during a cinematic."] or W.L["Not in combat."], "warn")
				return
			end
		end
		if UI.Show then
			call(UI.Show, "Clickers")
		elseif UI.SelectTab then
			UI.SelectTab("Clickers")
		end
	end)
	T.Tip(card.find, W.L["Find clickers"], W.L["Open the Clickers tab to find players who offered to click."])
	card.invite:Hide()
	card.find:Hide()
	card.sub:Hide()
	card:Hide()
	return card
end

-- the scrolling middle: Ready to drive, the queue, the crew strip, the community card
local function buildMiddle(v)
	-- (round 9 previews) lift 12: the rows sit 3 levels up; Earnings, Messages, Crew... open over the
	-- console at its level + 20, and a higher fade showed through them
	-- (look 2.6, whole rows) snap: the list ends on a whole row, never cut at its bottom edge (Draw.lua drawConsole gives it the rows)
	local sc = T.Scroll(v, { lift = 12, snap = true })
	sc:SetPoint("TOPLEFT", v, "TOPLEFT", 0, -(TOP_FIXED + (v.rowExtra or 0)))
	sc:SetPoint("BOTTOMRIGHT", v, "BOTTOMRIGHT", 0, 0) -- (design 2) down to the body's bottom: no bar of its own
	v.scroll = sc
	local c = sc.content

	v.openHeader = D.BuildOpenHeader(c, SLOT_W)
	v.goalBar = D.BuildGoalBar(c, SLOT_W)

	-- Ready to drive
	local ready = T.Card(c, SLOT_W, 60, { colour = "card", radius = 14, shadow = false, border = "red" })
	ready:SetPoint("TOPLEFT", c, "TOPLEFT", PAD, -2)
	ready.title = T.Text(ready, "body", "red", "LEFT", "bold")
	ready.title:SetPoint("TOPLEFT", ready, "TOPLEFT", 14, -12)
	ready.title:SetPoint("RIGHT", ready, "RIGHT", -14, 0)
	T.Lines(ready.title, 2)
	ready.title:SetText(W.L["Ready to drive?"])
	ready.lines = {}
	ready:Hide()
	v.ready = ready

	-- the queue
	v.qhead = T.Text(c, "body", "white", "LEFT", "bold")
	v.qhead:SetText(W.L["Riders"])
	v.qcount = T.Text(c, "caption", "muted", "LEFT", "regular")
	v.qcount:SetPoint("LEFT", v.qhead, "RIGHT", 8, 0)
	v.qcount:SetWidth(200)
	v.empty = CreateFrame("Frame", nil, c)
	v.empty:SetSize(SLOT_W, 64)
	v.empty.bg = T.Rounded(v.empty, "card", 14, "BACKGROUND", 0)
	T.FlatCard(v.empty, v.empty.bg, FLAT)
	v.empty.pulse = A.Pulse(v.empty, { size = 44, colour = "accent", alpha = 0.35, period = 3, rings = 1, start = false }) -- (playtest) one soft ring every 3 s
	v.empty.pulse.frame:ClearAllPoints()
	v.empty.pulse.frame:SetPoint("CENTER", v.empty, "LEFT", 32, 0)
	v.empty.ring = T.Icon(v.empty, "ring", 26, "accent", "ARTWORK")
	v.empty.ring:SetPoint("CENTER", v.empty, "LEFT", 32, 0)
	v.empty.icon = T.Icon(v.empty, "radar", 24, "glow", "OVERLAY")
	v.empty.icon:SetPoint("CENTER", v.empty, "LEFT", 32, 0)
	v.empty.text = T.Text(v.empty, "body", "white", "LEFT", "medium")
	v.empty.text:SetPoint("TOPLEFT", v.empty, "TOPLEFT", 60, -15)
	v.empty.text:SetPoint("RIGHT", v.empty, "RIGHT", -12, 0)
	v.empty.sub = T.Text(v.empty, "caption", "muted", "LEFT", "regular")
	v.empty.sub:SetPoint("TOPLEFT", v.empty.text, "BOTTOMLEFT", 0, -3)
	v.empty.sub:SetPoint("RIGHT", v.empty, "RIGHT", -12, 0)
	v.coach = T.Text(c, "caption", "muted", "LEFT", "regular")
	v.coach:SetText(W.L["Tip: hold a name (or tap its Options button) for more."])
	v.coach:SetWidth(SLOT_W)
	v.coach:Hide()
	-- (look 2.6) the one card the queue's rows sit in (UI.Driver.Draw sizes it to the rows each draw), made
	-- before the rows so it lies under them; more cards are made on first use when a row jumps the list's bottom
	v.qcards = { CreateFrame("Frame", nil, c) }
	v.qcards[1].bg = T.Rounded(v.qcards[1], "card", 14, "BACKGROUND", 0)
	T.FlatCard(v.qcards[1], v.qcards[1].bg, FLAT)
	v.qcards[1].lines = {}
	v.qcards[1]:Hide()
	v.rows = {} -- built on demand in Draw.lua / Raid.lua when riders enter the queue
	v.more = T.Text(c, "caption", "muted", "CENTER", "medium")
	v.more:SetWidth(SLOT_W)

	-- the crew strip
	v.crewHead = T.Text(c, "body", "white", "LEFT", "bold")
	v.crewHead:SetText(W.L["Crew"])
	v.shards = T.Text(c, "caption", "muted", "RIGHT", "medium")
	v.shards:SetWidth(200)
	v.chips = {}
end

-- one crew chip: role glyph, name, shards, a star on the caster whose turn it is
local function crewChip(parent)
	local b = CreateFrame("Button", nil, parent)
	b:SetSize(100, 30)
	b:RegisterForClicks("LeftButtonUp")
	b.fill = T.PillFill(b, "card", 30, "BACKGROUND", 0)
	b.glyph = T.Icon(b, "summon", 14, "glow", "ARTWORK")
	b.glyph:SetPoint("LEFT", b, "LEFT", 10, 0)
	b.name = T.Text(b, "caption", "white", "LEFT", "bold")
	b.name:SetPoint("LEFT", b.glyph, "RIGHT", 6, 0)
	b.count = T.Text(b, "caption", "gold", "LEFT", "bold")
	b.count:SetPoint("LEFT", b.name, "RIGHT", 5, 0)
	b.star = T.Icon(b, "star", 12, "glow", "OVERLAY")
	b.star:SetPoint("RIGHT", b, "RIGHT", -9, 0)
	safeScript(b, "OnEnter", function(self) self.fill:SetColor("hover") end)
	safeScript(b, "OnLeave", function(self) self.fill:SetColor("card") end)
	safeScript(b, "OnClick", function() D.ShowScreen("crew") end)
	T.Tip(b, function(self) return S(self.m and self.m.name) or W.L["Crew"] end, function(self)
		local m = self.m or {}
		local t = m.role == "lock" and W.L["A Warlock in your crew: summons and clicks."] or W.L["A helper in your crew: clicks the portal."]
		if m.role == "lock" and N(m.shards) and m.shards >= 0 then t = t .. " " .. W.Plural(m.shards, "%d Soul Shard.", "%d Soul Shards.") end
		if self.turn then t = t .. " " .. W.L["Casts the next summon."] end
		if m.silent then t = t .. " " .. W.L["Not heard from for a while (no Wuber running, or away)."] end
		if m.app == false then t = t .. " " .. W.L["Doesn't have Wuber: never treated as a rider."] end
		-- (2.3) this shift's casts and clicks
		local casts, clicks
		if D.CutFor then casts, clicks = D.CutFor(m.key) end
		if casts and D.CutWords then t = t .. "\n" .. W.Lf("This shift: %s.", D.CutWords(casts, clicks)) end
		return t .. "\n" .. W.L["Click: your crew."]
	end)
	return b
end

-- Crew · Messages · Blocked (N) · Earnings · Customers (round 13, I20: Settings is the top bar's
-- gear only)
local LINKS = W.LWords(function() return {
	{ "crew", W.L["Crew"], W.L["Who summons and clicks with you. Add friends or your own other characters."], "summon" },
	{ "messages", W.L["Messages"], W.L["What Wuber whispers to riders (greeting, price, thanks...). Change any of them."], "chat" },
	-- (playtest) Simple mode: ONE row for the advert line (the rest of Messages stays Advanced); it opens Messages on the advert
	{ "advert", W.L["My advert line"], W.L["The public line the Advertise button posts. Change its words here."], "chat" },
	{ "blocked", W.L["Blocked"], W.L["Players you won't serve, and why. Unblock anyone here."], "lock" },
	{ "earnings", W.L["Earnings"], W.L["Rides, gold and which hours of the day pay best."], "coin" },
	-- round 9 (Y3): everyone who rode with you, your notes and gifts (UI.Driver.Customers)
	{ "customers", W.L["Customers"], W.L["Everyone who rode with you: your notes, gifts and their rides. Search by name."], "note" },
} end)

-- (design round 2, item 11) "Your business": Crew, Messages, Blocked, Earnings, Customers as ONE grouped list
-- (T.RowGroup) at the END of the console's scrolling page, after the riders. The console has no bar of its own at
-- the bottom any more: the window's tab bar sits there. v.links[i] / v.links[name] is the row (a link is a row):
-- .what, :SetLabel(words), .icon, .label, .dot, .badge, .count, .glow (Messages, until it was opened once).
-- "Blocked (2)": the count is in the row's words (UI.Driver.Draw), so .dot and .badge stay hidden.
local function buildBusiness(v)
	local c = v.scroll.content
	local g = T.FlatCard(T.RowGroup(c, SLOT_W), nil, FLAT)
	g:SetPoint("TOPLEFT", c, "TOPLEFT", PAD, -40)
	v.business = g
	v.businessHead = T.RowHeading(c, W.L["Your business"], g)
	v.links = {}
	for i, l in ipairs(LINKS) do
		local b = g:Row({ title = l[2], icon = l[4], right = "chevron", tip = { body = l[3] },
			onClick = function(row)
				if row.what == "advert" then D.ShowScreen("messages", "advert") else D.ShowScreen(row.what) end
			end })
		b.what = l[1]
		b.label = b.title
		b.badge = T.Text(b.lead, "caption", "ink", "CENTER", "bold")
		b.dot = T.Circle(b.lead, 14, "red", "ARTWORK")
		b.dot:SetPoint("CENTER", b.lead, "TOPRIGHT", -2, -2)
		b.badge:SetPoint("CENTER", b.dot, "CENTER", 0, 0)
		b.dot:Hide()
		b.badge:Hide()
		function b.SetLabel(self, t) self:SetTitle(t) end
		if l[1] == "messages" then
			-- (round 9, S5) until the driver has opened Messages once: a small dot at the icon's
			-- corner that breathes (alpha only, never Scale).
			b.glow = T.Circle(b.lead, 7, "accent", "OVERLAY")
			b.glow:SetPoint("CENTER", b.lead, "TOPRIGHT", -3, -3)
			b.glow:SetAlpha(0)
			local t0 = 0
			safeScript(b, "OnUpdate", function(self, el)
				local db = W.db
				if type(db) == "table" and db.msgSeen then
					self.glow:Hide()
					self:SetScript("OnUpdate", nil)
					return
				end
				t0 = t0 + (el or 0)
				self.glow:SetAlpha(0.55 + 0.45 * (0.5 + 0.5 * math.sin(t0 * 3)))
			end)
		end
		v.links[l[1]] = b
		v.links[i] = b
	end
	g:Layout()
end

-- Sell summons / Raid summons: only for characters that set up driving
function D.SetMode(m)
	if type(DR.SetMode) ~= "function" then
		toast(W.L["Raid summons aren't ready in this Wuber yet"], "warn")
		return false
	end
	if m == dr("Mode") then return true end
	local ok, why = call(DR.SetMode, m)
	if ok == false then toast(S(why) or W.L["Couldn't switch"], "warn") end
	D.Refresh(true)
	return ok ~= false
end

-- A segmented choice made calm (round 7): gold is for the big button; the chosen part is a
-- violet pill with ink words (item 2 of the design audit), the others muted (UI_Drive.lua's Earnings uses it too).
-- T.Segmented lights the chosen part with its own opaque pill (shown or hidden, never an
-- alpha change); this only sets its look: no gold glow (ghost), the lighter pill, white words.
function D.CalmSegmented(seg)
	seg.bg:SetColor("panel")
	seg.onStyle, seg.onText = "ghost", "ink"
	seg.litFor = function() return "glow" end
	seg:SetValue(seg.value)
	return seg
end

-- (design 2, P2) The switch sits IN the window's header zone, at the left: 16 from the edge, on the line of the
-- header's buttons, ending 8 before the leftmost of them (UI.HeadRoom(): folded they are over this pane; unfolded
-- they are over the side pane and the switch is as wide as the pane less its margins). Its words keep their size
-- and are never cut: the space at each side of a word shrinks (12 down to 3: beside all three buttons the switch
-- is 191 wide, a half 93.5, and "Raid summons" measures 86), and when even that is too little the
-- switch goes back under the buttons, full width, as (design 2, C) had it. Called on every draw of the controls
-- (the fold button comes and goes, the window folds); lays out only on a change.
-- Returns inZone, the switch's width, the widest word.
-- (r54 E) the game draws regular and medium text 6 to 8 per cent wider than the width table says (the game's own check, 24 Nov: "Raid summons"
-- cut on every folded console), so a word is measured with 8 per cent over (the table is at most 7.7 under) and may touch the switch's halves' edges before the switch leaves the zone, and with the game's own width when it gives one.
local MODE = { h = 28, left = 16, gap = 8, pad = 12, minPad = 0, safety = 1.08 }
local function wordWidth(label)
	local w = (N(T.MeasureText(label:GetText(), "sub", "medium")) or 0) * MODE.safety
	local real = type(label.GetUnboundedStringWidth) == "function" and N(label:GetUnboundedStringWidth())
		or (type(label.GetStringWidth) == "function" and N(label:GetStringWidth())) or 0
	return math.max(w, real)
end
function D.PlaceModeBar(v)
	local seg = v and v.modeBar
	if not seg then return false end
	local UI = W.UI
	local room = type(UI.HeadRoom) == "function" and N(UI.HeadRoom()) or 0
	local w = SLOT_W + PAD * 2 - MODE.left - (room > 0 and (room + MODE.gap) or MODE.left)
	local need = 0
	for _, b in ipairs(seg.buttons) do
		need = math.max(need, wordWidth(b.label))
	end
	local zone = need + MODE.minPad * 2 <= (w - 4) / 2
	local x, y = MODE.left, -((N(UI.HEAD_H) or 56) - MODE.h) / 2
	if not zone then w, x, y = SLOT_W, PAD, -((N(UI.HEAD_ROW) or 44) + 4) end
	seg.room, seg.zone = room, zone
	local key = w .. (zone and " zone" or " row")
	if seg.placed ~= key then
		seg.placed = key
		seg:ClearAllPoints()
		seg:SetPoint("TOPLEFT", v, "TOPLEFT", x, y)
		seg:SetWidth(w)
		if W.UI and W.UI.HeadHit then pcall(W.UI.HeadHit) end
		local bw = (w - 4) / 2
		local pad = math.max(MODE.minPad, math.min(MODE.pad, math.floor((bw - need) / 2)))
		for i, b in ipairs(seg.buttons) do
			b:SetWidth(bw)
			b:ClearAllPoints()
			b:SetPoint("LEFT", seg, "LEFT", 2 + (i - 1) * bw, 0)
			b.label:ClearAllPoints()
			b.label:SetPoint("LEFT", b, "LEFT", pad, 0)
			b.label:SetPoint("RIGHT", b, "RIGHT", -pad, 0)
			b.label.wuberRoom = bw - pad * 2
		end
	end
	return zone, w, need
end

local function buildModeBar(v)
	local seg = T.Segmented(v, {
		{ value = "sell", label = W.L["Sell summons"], tip = W.L["Paying riders from anywhere: they find you on the map and in chat, and pay the Warlock who summons them."] },
		{ value = "raid", label = W.L["Raid summons"], tip = W.L["Summons at no charge for your own raid: raiders type 123 in raid chat and your Warlocks bring them to where they stand."] },
	}, "sell", function(m) D.SetMode(m) end, SLOT_W, MODE.h)
	D.CalmSegmented(seg)
	seg:SetValue("sell")
	seg:Hide()
	v.modeBar = seg
	D.PlaceModeBar(v)
	-- (#36) the switch lies in the header zone, under the window's drag strip: the strip leaves it free (UI.HeadHit)
	if W.UI and W.UI.HeadControl then
		W.UI.HeadControl(seg)
		seg:HookScript("OnShow", function() pcall(W.UI.HeadHit) end)
		seg:HookScript("OnHide", function() pcall(W.UI.HeadHit) end)
	end
	-- the fold button comes and goes between two draws (UI.HeadLayout): the switch follows on the next frame, and
	-- the console is drawn again only when the switch changed between the zone and its own row (the rows under it move)
	safeScript(seg, "OnUpdate", function(self)
		local room = type(W.UI.HeadRoom) == "function" and N(W.UI.HeadRoom()) or 0
		if room == self.room then return end
		local was = self.zone
		if D.PlaceModeBar(v) ~= was and type(D.Refresh) == "function" then D.Refresh(true) end
	end)
end

local function buildConsole(root)
	local v = CreateFrame("Frame", nil, root)
	v:SetAllPoints(root)
	-- everything above the scroll hangs from v.up, which starts under the window's buttons (and under the Sell/Raid
	-- switch when that has to be a row of its own: D.PlaceModeBar)
	v.up = CreateFrame("Frame", nil, v)
	v.up:SetPoint("TOPLEFT", v, "TOPLEFT", 0, -(W.UI.HEAD_ROW or 44))
	v.up:SetPoint("TOPRIGHT", v, "TOPRIGHT", 0, -(W.UI.HEAD_ROW or 44))
	v.up:SetHeight(TOP_FIXED)
	v.hdr = 0
	buildModeBar(v)
	buildStatus(v)
	buildSlot(v)
	buildControls(v)
	buildMiddle(v)
	buildBusiness(v)
	v:Hide()
	return v
end

-- Closed and never set up: "Sell summons with Wuber" (a Warlock), "Run a summoning service"
-- (any other class: a Warlock friend or your own Warlock casts)
local WELCOME = W.LWords(function() return {
	lock = {
		title = W.L["Sell summons with Wuber"],
		sub = W.L["Riders find you on the map and in chat. Wuber invites them, whispers and reads the trade: you press one big button."],
		points = { W.L["You set your own price (50s or more)"], W.L["Drive with friends or multibox"], W.L["Nothing goes in chat without your click, except the short auto-reply to riders who ask in public and the Messages lines you switch on (Settings can turn the auto-reply off)"] },
	},
	other = {
		title = W.L["Run a summoning service"],
		sub = W.L["Any class can run it: a Warlock friend or your own Warlock casts, you invite riders, set the price and press one big button."],
		points = { W.L["A Warlock friend or your own Warlock summons"], W.L["Riders pay the Warlock who summons them"], W.L["Raid summons at no charge for your own raid too"] },
	},
} end)

local function setShown(f, on)
	if on then f:Show() else f:Hide() end
end

local function ownServiceNudgeShown()
	if not IsWarlock() then return false end
	local ch = Char()
	if not ch or ch.ownServiceNudged == true then return false end
	if IsOpen() or ch.drive == true or ch.wizard == true then return false end
	if type(ch.rank) == "table" and (N(ch.rank.n) or 0) > 0 then return false end
	local life = dr("Stats")
	if type(life) == "table" and (N(life.rides) or 0) > 0 then return false end
	local clicks = type(W.ClickTotal) == "function" and (N(call(W.ClickTotal)) or 0) or 0
	return clicks >= 25
end

local function buildWelcome(root)
	local v = CreateFrame("Frame", nil, root)
	v:SetAllPoints(root)
	v.nudge = T.Card(v, 352, 42, { colour = { 0.14, 0.12, 0.24, 0.95 }, radius = 12, border = "gold" })
	v.nudge:SetPoint("TOP", v, "TOP", 0, -46)
	v.nudge.close = T.RoundButton(v.nudge, "close", 20, "raised")
	v.nudge.close:SetPoint("TOPRIGHT", v.nudge, "TOPRIGHT", -8, -8)
	safeScript(v.nudge.close, "OnClick", function()
		local ch = Char()
		if ch then ch.ownServiceNudged = true end
		if type(D.RefreshNow) == "function" then D.RefreshNow() end
	end)
	T.Tip(v.nudge.close, W.L["Close"], W.L["Close"])
	v.nudge.showMe = T.Pill(v.nudge, W.L["Show me"], "primary", 84, 24)
	v.nudge.showMe:SetPoint("RIGHT", v.nudge.close, "LEFT", -6, 0)
	safeScript(v.nudge.showMe, "OnClick", function()
		local ch = Char()
		if ch then
			ch.ownServiceNudged = true
			ch.welcomed = false
		end
		if type(D.RefreshNow) == "function" then D.RefreshNow() end
	end)
	v.nudge.text = T.Para(v.nudge, "caption", "white", 182, "medium")
	v.nudge.text:SetPoint("TOPLEFT", v.nudge, "TOPLEFT", 12, -6)
	v.nudge:Hide()
	v.art = T.Tex(v, "badge", "ARTWORK") -- (2.6.0) the whole logo (its wordmark reads at 132 px), not the small portal
	v.art:SetSize(88, 88)
	v.art:SetPoint("TOP", v, "TOP", 0, -28)
	v.title = T.Text(v, "title", "white", "CENTER", "bold")
	v.title:SetPoint("TOP", v.art, "BOTTOM", 0, -12)
	v.title:SetWidth(356)
	T.FitOrWrap(v.title)
	v.sub = T.Para(v, "sub", "muted", 328)
	v.sub:SetJustifyH("CENTER")
	v.sub:SetPoint("TOP", v.title, "BOTTOM", 0, -6)
	v.points = {}
	for i = 1, 3 do
		local icon = T.Icon(v, "check", 14, "glow", "OVERLAY")
		local t = T.Para(v, "sub", "white", 308, "medium") -- wraps: the longest point (the auto-reply exception) takes more lines
		t:SetPoint("TOPLEFT", icon, "TOPRIGHT", 10, 0)
		v.points[i] = { icon = icon, text = t }
	end
	v.need = T.Card(v, 336, 74, { colour = { 0.11, 0.10, 0.20, 0.9 }, radius = 12, border = "edge" })
	v.need.title = T.Para(v.need, "caption", "glow", 312, "bold")
	v.need.title:SetPoint("TOPLEFT", v.need, "TOPLEFT", 12, -8)
	v.need.title:SetPara(W.L["What you need"])
	v.need.lines = {
		T.Para(v.need, "caption", "muted", 312),
		T.Para(v.need, "caption", "muted", 312),
		T.Para(v.need, "caption", "muted", 312),
	}
	-- (Design 2) the main button's place; the link under it ("Just open the console") takes the 12 under the page's foot
	v.go = T.MainButton(v, W.L["Set up driving"], { foot = T.MAIN.foot + 30 + 6 })
	safeScript(v.go, "OnClick", function() D.ShowScreen("wizard") end)
	T.Tip(v.go, W.L["Set up driving"], function()
		if IsWarlock() then return W.L["Three short steps: who summons with you, your crew, then a quick check. No commands to type."] end
		return W.L["Three short steps: whose Warlock summons, your crew, then who casts. No commands to type."]
	end)
	v.skip = T.Pill(v, W.L["Just open the console"], "ghost", 240, 30)
	v.skip:SetPoint("TOP", v.go, "BOTTOM", 0, -6)
	v.skip.label:SetTextColor(T.RGB("muted"))
	safeScript(v.skip, "OnClick", function()
		if not IsWarlock() then
			toast(W.L["When a Warlock adds you to their crew, a card asks you to say yes"], "info")
			return
		end
		local c = Char()
		if c then c.welcomed = true end
		D.Refresh()
	end)
	T.Tip(v.skip, function() return IsWarlock() and W.L["Just open the console"] or W.L["Just help a friend's summons"] end, function()
		if IsWarlock() then return W.L["Skip the setup. Open needs two others in your group: set up your crew any time from Crew."] end
		return W.L["Any class can click a Warlock's portal. When a friend adds you to their crew, a card asks you to say yes; then Wuber calls you when it's time to click."]
	end)
	v:Hide()
	return v
end

local function paintWelcome(v)
	local lock = IsWarlock()
	local adv = false
	if type(W.Advanced) == "function" and W.Advanced() then adv = true end
	if v.skip then
		v.skip:SetShown((not lock) or adv)
	end
	local nudge = lock and ownServiceNudgeShown() or false
	if v.nudge then
		if nudge then
			local th = v.nudge.text:SetPara(W.L["You know the job. Start your own service?"]) or 14
			v.nudge:SetHeight(math.max(34, 6 + th + 4))
			setShown(v.nudge, true)
		else
			v.nudge:Hide()
		end
	end
	local w = lock and WELCOME.lock or WELCOME.other
	if v.paintedFor == lock and v.paintedNudge == nudge then return end
	v.paintedFor, v.paintedNudge = lock, nudge
	local titleTop = 28 + 88 + 12
	v.title:ClearAllPoints()
	if nudge then
		v.art:Hide()
		titleTop = 46 + math.ceil(N(v.nudge:GetHeight()) or 34)
		v.title:SetPoint("TOP", v, "TOP", 0, -titleTop)
	else
		setShown(v.art, true)
		v.title:SetPoint("TOP", v.art, "BOTTOM", 0, -12)
	end
	v.title:SetText(w.title)
	local th = math.ceil(N(v.title:GetStringHeight()) or 26)
	local h = v.sub:SetPara(w.sub) or 40
	local y = nudge and -(titleTop + th + 2 + h + 5) or -(titleTop + th + 6 + h + 10)
	for i, p in ipairs(v.points) do
		p.icon:ClearAllPoints()
		p.icon:SetPoint("TOPLEFT", v, "TOPLEFT", 24, y)
		local ph = p.text:SetPara(w.points[i]) or 14
		y = y - (nudge and math.max(14, ph + 1) or math.max(20, ph + 6))
	end
	local ny = nudge and -23 or -24
	local l1, l2, l3 = v.need.lines[1], v.need.lines[2], v.need.lines[3]
	local gap = nudge and 1 or 3
	l1:ClearAllPoints()
	l1:SetPoint("TOPLEFT", v.need, "TOPLEFT", 12, ny)
	ny = ny - ((l1:SetPara(W.L["A Warlock of level 20+ who knows the summoning spell"]) or 12) + gap)
	l2:ClearAllPoints()
	l2:SetPoint("TOPLEFT", v.need, "TOPLEFT", 12, ny)
	ny = ny - ((l2:SetPara(W.L["Two clickers in the group"]) or 12) + gap)
	l3:ClearAllPoints()
	l3:SetPoint("TOPLEFT", v.need, "TOPLEFT", 12, ny)
	ny = ny - ((l3:SetPara(W.L["A price"]) or 12) + gap)
	v.need:SetHeight(nudge and (-ny + 2) or (-ny + 6))
	v.need:ClearAllPoints()
	v.need:SetPoint("TOP", v, "TOP", 0, nudge and (y - 2) or (y - 4))
	v.skip:SetLabel(lock and W.L["Just open the console"] or W.L["Just help a friend's summons"])
end

-- Another addon drives (a third-party provider, or the old 1.x summoning addon): its requests,
-- and the retire card for the old addon (UI_Drive.lua's D.screens.retire builds the card)
local function buildProvider(root)
	local v = CreateFrame("Frame", nil, root)
	v:SetAllPoints(root)
	local glyph = T.Icon(v, "summon", 26, "glow", "ARTWORK")
	glyph:SetPoint("TOPLEFT", v, "TOPLEFT", 16, -16)
	v.title = T.Text(v, "heading", "white", "LEFT", "bold")
	v.title:SetPoint("LEFT", glyph, "RIGHT", 10, 0)
	v.title:SetWidth(290)
	v.sub = T.Text(v, "caption", "muted", "LEFT", "regular")
	v.sub:SetPoint("TOPLEFT", v, "TOPLEFT", 16, -50)
	v.sub:SetWidth(328)
	T.Lines(v.sub, 2) -- (2.4 fix round, HUNT-140) a long addon name wraps onto a second line, the words are never cut
	v.top = 82
	v.head = T.Text(v, "body", "white", "LEFT", "bold")
	v.head:SetText(W.L["Wuber requests"])
	v.empty = T.Text(v, "sub", "muted", "CENTER", "regular")
	v.empty:SetText(W.L["No Wuber requests yet"])
	v.empty:SetWidth(SLOT_W)
	v.cards = {}
	v:Hide()
	return v
end

-- Set shown/hidden without repeating if/else across draw helpers.
local function setShown_unused() end

-- (2.6.4, step 02b) Waiting room card while open with an empty queue
local function drawStayCard(v, y, stayText, tip)
	local c = v.scroll.content
	v.empty:Hide()
	if v.empty.pulse.running then v.empty.pulse:Stop() end
	if v.empty.spinning and v.empty.spinOn then v.empty.spinning:Stop() end
	v.empty.spinOn = false
	if not v.stayCard then
		local sc = CreateFrame("Frame", nil, c)
		sc:SetWidth(SLOT_W)
		sc.bg = T.Rounded(sc, "card", 14, "BACKGROUND", 0)
		T.FlatCard(sc, sc.bg, FLAT)
		sc.text = T.Text(sc, "body", "white", "LEFT", "medium")
		sc.text:SetPoint("TOPLEFT", sc, "TOPLEFT", 14, -12)
		sc.text:SetPoint("TOPRIGHT", sc, "TOPRIGHT", -14, -12)
		sc.text:SetWidth(SLOT_W - 28)
		D.WrapLines(sc.text, 8)
		v.stayCard = sc
	end
	v.stayCard.text:SetText(stayText)
	local th = math.max(18, math.ceil(N(Try(v.stayCard.text, "GetStringHeight")) or 18))
	local ch = math.max(52, th + 24)
	v.stayCard:SetSize(SLOT_W, ch)
	v.stayCard:ClearAllPoints()
	v.stayCard:SetPoint("TOPLEFT", c, "TOPLEFT", PAD, -y)
	setShown(v.stayCard, true)
	if not tip then
		if v.closeTip then v.closeTip:Hide() end
		return y + ch + 14
	end
	if not v.closeTip then
		v.closeTip = T.Text(c, "caption", "muted", "LEFT", "regular")
		D.WrapLines(v.closeTip, 2)
		v.closeTip:SetWidth(SLOT_W)
	end
	v.closeTip:SetText(tip)
	v.closeTip:ClearAllPoints()
	v.closeTip:SetPoint("TOPLEFT", c, "TOPLEFT", PAD + 4, -(y + ch + 6))
	setShown(v.closeTip, true)
	local tipH = math.max(14, math.ceil(N(Try(v.closeTip, "GetStringHeight")) or 14))
	return y + ch + 6 + tipH + 14
end

-- (2.6.3, step 08a) [Just 10 more minutes] bar, countdown, and end-of-10-min summary
local function drawTenMore(v, y, t)
	local info = D.TenMoreInfo and D.TenMoreInfo(t) or nil
	if not info then
		if v.tenMore then v.tenMore:Hide() end
		return y
	end
	local card = v.tenMore
	if not card then
		local c = v.scroll.content
		card = CreateFrame("Frame", nil, c)
		card:SetWidth(SLOT_W)
		card.bg = T.Rounded(card, "card", 14, "BACKGROUND", 0)
		T.FlatCard(card, card.bg, FLAT)
		card.text = T.Text(card, "caption", "white", "LEFT", "medium")
		card.text:SetPoint("TOPLEFT", card, "TOPLEFT", 12, -10)
		card.text:SetPoint("TOPRIGHT", card, "TOPRIGHT", -12, -10)
		card.text:SetWidth(SLOT_W - 24)
		D.WrapLines(card.text, 2)
		card.btn1 = T.Pill(card, "", "dark", 140, 28)
		T.Box(card.btn1.label, card.btn1, { min = 76, max = SLOT_W - 24, pad = 20, flow = true })
		card.btn2 = T.Pill(card, "", "primary", 120, 28)
		T.Box(card.btn2.label, card.btn2, { min = 76, max = math.floor((SLOT_W - 32) / 2), pad = 20, flow = true })
		v.tenMore = card
	end
	local h
	if info.mode == "offer" then
		card.text:SetText(W.Lf("Busy hour in %d min", info.mins or 15))
		card.text:ClearAllPoints()
		card.text:SetPoint("TOPLEFT", card, "TOPLEFT", 12, -10)
		card.text:SetPoint("TOPRIGHT", card, "TOPRIGHT", -12, -10)
		setShown(card.text, true)
		local th = math.max(14, math.ceil(N(Try(card.text, "GetStringHeight")) or 14))
		setShown(card.btn2, false)
		card.btn1:SetStyle("dark")
		card.btn1:SetLabel(W.L["Just 10 more minutes"])
		safeScript(card.btn1, "OnClick", function() D.StartTenMore() end)
		card.btn1:ClearAllPoints()
		card.btn1:SetPoint("TOPLEFT", card, "TOPLEFT", 12, -(10 + th + 8))
		setShown(card.btn1, true)
		h = 10 + th + 8 + 28 + 10
	elseif info.mode == "counting" then
		setShown(card.btn1, false)
		setShown(card.btn2, false)
		card.text:SetText(W.Lf("Staying %d:%02d", math.floor(info.left / 60), info.left % 60))
		card.text:ClearAllPoints()
		card.text:SetPoint("LEFT", card, "LEFT", 12, 0)
		card.text:SetPoint("RIGHT", card, "RIGHT", -12, 0)
		setShown(card.text, true)
		h = 34
	else
		local summaryPara
		if (info.rides or 0) > 0 then
			local pay = (info.copper or 0) > 0 and W.Money(info.copper) or "0c"
			summaryPara = W.Plural(info.rides, "In those ten minutes: %d rider, %s. Another ten?", "In those ten minutes: %d riders, %s. Another ten?", pay)
		else
			summaryPara = W.L["Nobody this time. Thanks for staying."]
		end
		card.text:SetText(summaryPara)
		card.text:ClearAllPoints()
		card.text:SetPoint("TOPLEFT", card, "TOPLEFT", 12, -10)
		card.text:SetPoint("TOPRIGHT", card, "TOPRIGHT", -12, -10)
		setShown(card.text, true)
		local th = math.max(14, math.ceil(N(Try(card.text, "GetStringHeight")) or 14))
		card.btn1:SetStyle("dark")
		card.btn1:SetLabel(W.L["Close"])
		safeScript(card.btn1, "OnClick", function()
			D.SetOnline(false)
			if not IsOpen() then D.DelistOnOffline() end
		end)
		card.btn2:SetStyle("primary")
		card.btn2:SetLabel(W.L["Another ten"])
		safeScript(card.btn2, "OnClick", function() D.StartTenMore() end)
		card.btn1:ClearAllPoints()
		card.btn1:SetPoint("TOPLEFT", card, "TOPLEFT", 12, -(10 + th + 8))
		setShown(card.btn1, true)
		card.btn2:ClearAllPoints()
		card.btn2:SetPoint("LEFT", card.btn1, "RIGHT", 8, 0)
		setShown(card.btn2, true)
		h = 10 + th + 8 + 28 + 10
	end
	card:SetSize(SLOT_W, h)
	card:ClearAllPoints()
	card:SetPoint("TOPLEFT", v.scroll.content, "TOPLEFT", PAD, -y)
	setShown(card, true)
	return y + h + 8
end

local function hideFirstShift(card)
	if not card or card._shiftShown == false then return end
	card._shiftShown = false
	if card.shiftHead and card._shiftHeadShown ~= false then card._shiftHeadShown = false; card.shiftHead:Hide() end
	for _, row in ipairs(card.shiftRows or {}) do
		if row._shown ~= false then row._shown = false; row:Hide() end
	end
end

local function drawFirstShift(card, ticks, hasBad, ly)
	if type(ticks) ~= "table" or #ticks == 0 then
		hideFirstShift(card)
		return ly
	end
	card._shiftShown = true
	if hasBad then
		if not card.shiftHead then
			card.shiftHead = T.Text(card, "caption", "accent", "LEFT", "bold")
			T.Lines(card.shiftHead, 2)
		end
		if card._shiftHeadY ~= ly then
			card._shiftHeadY = ly
			card.shiftHead:ClearAllPoints()
			card.shiftHead:SetPoint("TOPLEFT", card, "TOPLEFT", 14, -(ly + 4))
			card.shiftHead:SetPoint("RIGHT", card, "RIGHT", -14, 0)
		end
		local headText = W.L["Your first shift"]
		if card._shiftHeadText ~= headText or card._shiftHeadPop ~= T.poppins then
			card._shiftHeadText, card._shiftHeadPop = headText, T.poppins
			card.shiftHead:SetText(headText)
			T.Fit(card.shiftHead)
			card._shiftHeadH = math.max(14, math.ceil(N(T.Try(card.shiftHead, "GetStringHeight")) or 14))
		end
		if not card._shiftHeadShown then card._shiftHeadShown = true; setShown(card.shiftHead, true) end
		ly = ly + 4 + (card._shiftHeadH or 14) + 4
	elseif card.shiftHead and card._shiftHeadShown ~= false then
		card._shiftHeadShown = false
		card.shiftHead:Hide()
	end
	card.shiftRows = card.shiftRows or {}
	for i, tk in ipairs(ticks) do
		local row = card.shiftRows[i]
		if not row then
			row = CreateFrame("Frame", nil, card)
			row:SetSize(SLOT_W - 28, 20)
			row.icon = T.Icon(row, "ring", 11, "muted", "OVERLAY")
			row.icon:SetPoint("LEFT", row, "LEFT", 0, 0)
			row.text = T.Text(row, "caption", "white", "LEFT", "medium")
			row.text:SetPoint("LEFT", row, "LEFT", 18, 0)
			row.text:SetPoint("RIGHT", row, "RIGHT", -4, 0)
			T.Lines(row.text, 2)
			card.shiftRows[i] = row
		end
		local done, label = tk.done and true or false, S(tk.label) or ""
		local ir, ig, ib = T.RGB(done and "teal" or "muted")
		local tr, tg, tb = T.RGB(done and "white" or "muted")
		if row._done ~= done or row._ir ~= ir or row._ig ~= ig or row._ib ~= ib or row._tr ~= tr or row._tg ~= tg or row._tb ~= tb then
			row._done, row._ir, row._ig, row._ib, row._tr, row._tg, row._tb = done, ir, ig, ib, tr, tg, tb
			T.SetIcon(row.icon, done and "check" or "ring")
			row.icon:SetVertexColor(T.RGB(done and "teal" or "muted"))
			row.text:SetTextColor(T.RGB(done and "white" or "muted"))
		end
		if row._label ~= label or row._pop ~= T.poppins then
			row._label, row._pop = label, T.poppins
			row.text:SetText(label)
			T.Fit(row.text)
			local rowH = math.max(18, math.ceil(N(T.Try(row.text, "GetStringHeight")) or 14) + 4)
			if row._h ~= rowH then row._h = rowH; row:SetHeight(rowH) end
		end
		local rowH = row._h or 18
		if row._y ~= ly then
			row._y = ly
			row:ClearAllPoints()
			row:SetPoint("TOPLEFT", card, "TOPLEFT", 14, -ly)
		end
		if not row._shown then row._shown = true; setShown(row, true) end
		ly = ly + rowH + 2
	end
	for i = #ticks + 1, #card.shiftRows do
		local row = card.shiftRows[i]
		if row._shown ~= false then row._shown = false; row:Hide() end
	end
	return ly
end

local function hasActiveAlertOrQueue()
	local unpaid = dr("LeftUnpaidList")
	if type(unpaid) == "table" and #unpaid > 0 then return true end
	local left = dr("LeftEarlyList")
	if type(left) == "table" and #left > 0 then return true end
	if type(DR.scrollAbuse) == "table" then
		for _, a in pairs(DR.scrollAbuse) do
			if type(a) == "table" and not a.dismissed then return true end
		end
	end
	if type(DR.customers) == "table" and next(DR.customers) ~= nil then return true end
	if type(W.CommunityInvite) == "function" and W.CommunityInvite() ~= nil then return true end
	return false
end

local function hideFirstShiftCard(v)
	if v.firstShift and v.firstShift._shown ~= false then v.firstShift._shown = false; v.firstShift:Hide() end
end

local function drawFirstShiftCard(v, y, ticks)
	if type(ticks) ~= "table" or #ticks == 0 then
		hideFirstShiftCard(v)
		return y
	end
	local card = v.firstShift
	if not card then
		card = T.Card(v.scroll.content, SLOT_W, 60, { colour = "card", radius = 14, shadow = false, border = "line" })
		card.title = T.Text(card, "body", "white", "LEFT", "bold")
		card.title:SetPoint("TOPLEFT", card, "TOPLEFT", 14, -12)
		card.title:SetPoint("RIGHT", card, "RIGHT", -14, 0)
		T.Lines(card.title, 2)
		card.title:SetText(W.L["Your first shift"])
		v.firstShift = card
	end
	local titleText = W.L["Your first shift"]
	if card._titleText ~= titleText or card._titlePop ~= T.poppins then
		card._titleText, card._titlePop = titleText, T.poppins
		card.title:SetText(titleText)
		T.Fit(card.title)
		card._titleH = math.max(16, math.ceil(N(T.Try(card.title, "GetStringHeight")) or 16))
	end
	local ly = drawFirstShift(card, ticks, false, 12 + (card._titleH or 16) + 8)
	local h = ly + 8
	if card._h ~= h then card._h = h; card:SetHeight(h) end
	if card._y ~= y then
		card._y = y
		card:ClearAllPoints()
		card:SetPoint("TOPLEFT", v.scroll.content, "TOPLEFT", PAD, -y)
	end
	if not card._shown then card._shown = true; setShown(card, true) end
	return y + h + 12
end

local function readyTitle(card, hasBad, raid)
	card.title:SetText(hasBad and (raid and W.L["Ready to summon?"] or W.L["Ready to drive?"]) or W.L["Your first shift"])
	card.title:SetTextColor(T.RGB(hasBad and "red" or "white"))
	T.Fit(card.title)
	if card.border then card.border:SetColor(hasBad and "red" or "line") end
	return 20 + math.max(16, math.ceil(N(T.Try(card.title, "GetStringHeight")) or 16))
end

local PIONEER_TARGET = 420
local function pioneerRaceText()
	if D.Role() ~= "driver" then return nil end
	local ch = Char()
	if ch and ch.pioneerRaceHidden == true then return nil end
	local left = N(W.PIONEER_LEFT) or 0
	if left <= 0 then return nil end
	if type(W.IsPioneer) == "function" then
		local me = (type(W.Me) == "function" and call(W.Me)) or W.myKey
		if me and call(W.IsPioneer, me, "driver") == true then return nil end
	end
	local life = dr("Stats")
	local paidRides = type(life) == "table" and (N(life.rides) or 0) or 0
	if paidRides < 1 then return nil end
	local info = dr("RankInfo")
	local count = type(info) == "table" and (N(info.n) or 0) or (N(dr("RankCount")) or 0)
	if count >= PIONEER_TARGET then return nil end
	local total = N(W.PIONEER_PLACES) or 100
	local first = W.Lf("Pioneer Driver: %d of %d confirmed summons.", count, PIONEER_TARGET)
	local second = W.Plural(left, "%d of %d place was left when this version came out.", "%d of %d places were left when this version came out.", total)
	return first, second
end

local function drawPioneerRace(v, y)
	local first, second = pioneerRaceText()
	if not first then
		if v.pioneerRace then v.pioneerRace:Hide() end
		return y
	end
	local box = v.pioneerRace
	if not box then
		box = CreateFrame("Frame", nil, v.scroll.content)
		box:SetWidth(SLOT_W)
		box.close = T.RoundButton(box, "close", 20, "raised")
		box.close:SetPoint("TOPRIGHT", box, "TOPRIGHT", 0, 0)
		safeScript(box.close, "OnClick", function()
			local ch = Char()
			if ch then ch.pioneerRaceHidden = true end
			if type(D.RefreshNow) == "function" then D.RefreshNow() end
		end)
		T.Tip(box.close, W.L["Close"], W.L["Hide this Pioneer Driver progress line for this character."])
		box.text = T.Text(box, "caption", "muted", "LEFT", "regular")
		box.text:SetPoint("TOPLEFT", box, "TOPLEFT", 2, -2)
		box.text:SetWidth(SLOT_W - 30)
		T.Lines(box.text, 2)
		box.sub = T.Text(box, "caption", "muted", "LEFT", "regular")
		box.sub:SetPoint("TOPLEFT", box.text, "BOTTOMLEFT", 0, -2)
		box.sub:SetWidth(SLOT_W - 30)
		T.Lines(box.sub, 2)
		v.pioneerRace = box
	end
	box.text:SetText(first)
	box.sub:SetText(second)
	local h1 = math.max(14, math.ceil(N(box.text:GetStringHeight()) or 14))
	local h2 = math.max(14, math.ceil(N(box.sub:GetStringHeight()) or 14))
	local h = math.max(22, 2 + h1 + 2 + h2 + 4)
	box:SetSize(SLOT_W, h)
	box:ClearAllPoints()
	box:SetPoint("TOPLEFT", v.scroll.content, "TOPLEFT", PAD, -y)
	box:Show()
	return y + h + 6
end

local GOAL_STEPS = { 20000, 50000, 100000, 200000, 500000, 0 }

local function goalChar()
	local c = dr("char")
	if type(c) == "table" then return c end
	return Char()
end

function D.GoalCopper()
	local c = goalChar()
	local g = 0
	if type(c) == "table" then g = N(c.goal) or 0 end
	if g > 0 then return math.floor(g + 0.5) end
	return 0
end

function D.SetGoalCopper(copper)
	local g = math.max(0, math.floor((N(copper) or 0) + 0.5))
	local c = goalChar()
	if type(c) == "table" then
		if g > 0 then c.goal = g else c.goal = nil end
	end
	if type(W.Fire) == "function" then W.Fire("SETTINGS", "drive.goal") end
	if type(D.Refresh) == "function" then D.Refresh(true) end
	return D.GoalCopper()
end

function D.CycleGoalCopper(clear)
	if clear == true then return D.SetGoalCopper(0) end
	local cur = D.GoalCopper()
	local nextGoal = GOAL_STEPS[1]
	for i, step in ipairs(GOAL_STEPS) do
		if cur == step then
			nextGoal = GOAL_STEPS[(i % #GOAL_STEPS) + 1]
			break
		end
	end
	return D.SetGoalCopper(nextGoal)
end

function D.ShiftGoalState(sum, forCard)
	local goal = D.GoalCopper()
	if goal <= 0 then return nil end
	local s = sum
	if type(s) ~= "table" then
		s = dr("ShiftSummary")
		if type(s) == "table" and forCard ~= true and not IsOpen() and N(s.stop) and type(DR.ServerDay) == "function" then
			local stopDay = call(DR.ServerDay, N(s.stop))
			local curDay = call(DR.ServerDay)
			if N(stopDay) and N(curDay) and stopDay < curDay then s = nil end
		end
	end
	local earned = 0
	if type(s) == "table" then
		earned = math.max(0, math.floor((N(s.copper) or 0) + (N(s.crewCopper) or 0) + 0.5))
	end
	local reached = earned >= goal
	local fraction = 0
	if reached then
		fraction = 1
	elseif earned > 0 then
		fraction = math.min(1, earned / goal)
	end
	local earnedText = "0g"
	if earned > 0 then earnedText = money(earned) end
	local rightText
	if reached then
		local goalRowReached = W.L["Goal reached"]
		rightText = goalRowReached
	else
		rightText = W.Lf("%s of %s", earnedText, money(goal))
	end
	return {
		goal = goal,
		earned = earned,
		fraction = fraction,
		reached = reached,
		leftText = W.Lf("Tonight: %s", money(goal)),
		rightText = rightText,
	}
end

function D.ShiftGoalText(sum)
	local st = D.ShiftGoalState(sum, true)
	if not st then return nil, false end
	return st.rightText, st.reached
end

function D.BuildGoalBar(parent, width)
	local w = N(width) or SLOT_W
	local bar = CreateFrame("Frame", nil, parent)
	bar:SetSize(w, 26)
	bar.left = T.Text(bar, "caption", "muted", "LEFT", "medium")
	bar.left:SetPoint("TOPLEFT", bar, "TOPLEFT", 2, 0)
	bar.right = T.Text(bar, "caption", "gold", "RIGHT", "bold")
	bar.right:SetPoint("TOPRIGHT", bar, "TOPRIGHT", -2, 0)
	local track = CreateFrame("Frame", nil, bar)
	track:SetPoint("TOPLEFT", bar, "TOPLEFT", 0, -16)
	track:SetPoint("TOPRIGHT", bar, "TOPRIGHT", 0, -16)
	track:SetHeight(6)
	track.bg = T.PillFill(track, "line", 6, "BACKGROUND", 0)
	bar.track = track
	local fill = CreateFrame("Frame", nil, track)
	fill:SetPoint("LEFT", track, "LEFT", 0, 0)
	fill:SetSize(6, 6)
	fill.tex = T.PillFill(fill, "gold", 6, "ARTWORK", 1)
	fill._shown = false
	setShown(fill, false)
	bar.fill = fill
	bar.fraction = 0
	bar.earnedCopper = 0
	bar:EnableMouse(true)
	T.Tip(bar, W.L["Tonight's goal"], function(self)
		if self.right then return S(self.right:GetText()) or "" end
		return ""
	end)
	bar._shown = false
	setShown(bar, false)
	return bar
end

function D.PaintGoalBar(bar, width)
	if not bar then return false, 0 end
	if RaidMode() or D.Role() ~= "driver" then
		if bar._shown ~= false then bar._shown = false; setShown(bar, false) end
		return false, 0
	end
	local st = D.ShiftGoalState()
	if not st then
		if bar._shown ~= false then bar._shown = false; setShown(bar, false) end
		return false, 0
	end
	local w = N(width) or SLOT_W
	bar.goalCopper = st.goal
	bar.earnedCopper = st.earned
	bar.fraction = st.fraction
	bar.reached = st.reached
	local r, g, b = T.RGB("gold")
	if bar._shown == true and bar._w == w and bar._leftText == st.leftText and bar._rightText == st.rightText
		and bar._fraction == st.fraction and bar._pop == T.poppins
		and bar._gr == r and bar._gg == g and bar._gb == b then
		return true, bar._h or 26
	end
	bar:SetWidth(w)
	local lw = math.ceil(math.max(T.MeasureText(st.leftText, "caption", "medium"), N(T.FitWidth(bar.left, st.leftText)) or 0) * 1.12) + 4
	local rw = math.ceil(math.max(T.MeasureText(st.rightText, "caption", "bold"), N(T.FitWidth(bar.right, st.rightText)) or 0) * 1.12) + 4
	local innerW = math.max(80, w - 4)
	local h = 26
	bar.left:ClearAllPoints()
	bar.right:ClearAllPoints()
	bar.track:ClearAllPoints()
	if lw + rw + 8 <= innerW then
		local rBox = math.min(innerW - 40, rw)
		bar.left:SetPoint("TOPLEFT", bar, "TOPLEFT", 2, 0)
		bar.left:SetWidth(math.max(36, innerW - rBox - 8))
		bar.right:SetJustifyH("RIGHT")
		bar.right:SetPoint("TOPRIGHT", bar, "TOPRIGHT", -2, 0)
		bar.right:SetWidth(rBox)
		bar.track:SetPoint("TOPLEFT", bar, "TOPLEFT", 0, -16)
		bar.track:SetPoint("TOPRIGHT", bar, "TOPRIGHT", 0, -16)
	else
		bar.left:SetPoint("TOPLEFT", bar, "TOPLEFT", 2, 0)
		bar.left:SetWidth(innerW)
		bar.right:SetJustifyH("LEFT")
		bar.right:SetPoint("TOPLEFT", bar, "TOPLEFT", 2, -15)
		bar.right:SetWidth(innerW)
		bar.track:SetPoint("TOPLEFT", bar, "TOPLEFT", 0, -31)
		bar.track:SetPoint("TOPRIGHT", bar, "TOPRIGHT", 0, -31)
		h = 41
	end
	bar.left:SetText(st.leftText)
	bar.right:SetText(st.rightText)
	bar.right:SetTextColor(r, g, b)
	if T.Fit then
		pcall(T.Fit, bar.left)
		pcall(T.Fit, bar.right)
	end
	if st.fraction <= 0 then
		if bar.fill._shown ~= false then bar.fill._shown = false; setShown(bar.fill, false) end
	else
		local fillW = math.max(6, math.min(w, math.floor(w * st.fraction + 0.5)))
		bar.fill:SetWidth(fillW)
		if bar.fill._shown ~= true then bar.fill._shown = true; setShown(bar.fill, true) end
	end
	bar:SetHeight(h)
	if bar._shown ~= true then bar._shown = true; setShown(bar, true) end
	bar._w, bar._leftText, bar._rightText, bar._fraction, bar._pop = w, st.leftText, st.rightText, st.fraction, T.poppins
	bar._gr, bar._gg, bar._gb, bar._h = r, g, b, h
	return true, h
end

local function drawGoalBar(v, y)
	local bar = v.goalBar
	if not bar or type(D.PaintGoalBar) ~= "function" then return y end
	local shown, h = D.PaintGoalBar(bar, SLOT_W)
	if not shown then return y end
	if bar._y ~= y then
		bar._y = y
		bar:ClearAllPoints()
		bar:SetPoint("TOPLEFT", v.scroll.content, "TOPLEFT", PAD, -y)
	end
	return y + h + 8
end

-- for other modules (REFACTOR-MAP section 2): set at the end, when every local holds its final value
Mod.buildConsole = buildConsole
Mod.buildProvider = buildProvider
Mod.buildWelcome = buildWelcome
Mod.crewChip = crewChip
Mod.drawFirstShift = drawFirstShift
Mod.drawFirstShiftCard = drawFirstShiftCard
Mod.drawGoalBar = drawGoalBar
Mod.drawPioneerRace = drawPioneerRace
Mod.drawStayCard = drawStayCard
Mod.drawTenMore = drawTenMore
Mod.FLAT = FLAT
Mod.hasActiveAlertOrQueue = hasActiveAlertOrQueue
Mod.hideFirstShift = hideFirstShift
Mod.hideFirstShiftCard = hideFirstShiftCard
Mod.layStatus = layStatus
Mod.planStatus = planStatus
Mod.paintWelcome = paintWelcome
Mod.readyTitle = readyTitle
