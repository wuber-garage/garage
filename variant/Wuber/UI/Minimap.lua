-- Module: UI.Minimap
-- Purpose: The minimap button (UI.FlashMinimap, UI.RefreshMinimap, UI.MayPause).
-- API: UI.MayPause, UI.FlashMinimap, UI.RefreshMinimap
-- Internals: buildMinimap, placeMinimap, refreshMinimap, hookDriveButton
-- Uses: UI.Kit
-- Later: UI.Window (tabShown, run time), UI.Driver.Demand (ridersLooking, ridersLookingTipLine, run time)
-- Events: listens On PLAYER_REGEN_ENABLED, Listen DRIVE, FOLD, the big button's place (DR.Button.onPlace); fires (none)
-- Standalone: no
-- Test: tests/ui/minimap_test.lua
-- From: UI.lua 4962-5095 (Wuber 2.2.1)
--
local _, W = ...
local Mod = W.Module("UI.Minimap", { "UI.Kit" })
local KitMod = W.Mod("UI.Kit")
local N = KitMod.N
local call = KitMod.call
local rideActive = KitMod.rideActive
local rideView = KitMod.rideView
local safeScript = KitMod.safeScript
local setShown = KitMod.setShown
local ui = KitMod.ui
local T = W.Theme
local A = T.Animate
local UI = W.UI

---------------------------------------------------------------------------
-- Minimap button
---------------------------------------------------------------------------

local function boxOf(f, ue)
	if not (type(f) == "table" and type(f.IsVisible) == "function" and f:IsVisible()) then return nil end
	local l, r, bt, tp
	if type(f.GetRect) == "function" then
		local w, h
		l, bt, w, h = f:GetRect()
		l, bt, w, h = N(l), N(bt), N(w), N(h)
		if l and bt and w and h then r, tp = l + w, bt + h end
	else
		l, r, bt, tp = N(f:GetLeft()), N(f:GetRight()), N(f:GetBottom()), N(f:GetTop())
	end
	if not (l and r and bt and tp and ue > 0) then return nil end
	local e = N(f:GetEffectiveScale())
	if not e then return nil end
	local k = e / ue
	return { l * k, r * k, bt * k, tp * k }
end

local function overlapsBox(a, b)
	return a[1] < b[2] and a[2] > b[1] and a[3] < b[4] and a[4] > b[3]
end

local function dodgeAngle(b, baseDeg, r)
	if type(InCombatLockdown) == "function" and call(InCombatLockdown) == true then return baseDeg end
	if type(UIParent) ~= "table" then return baseDeg end
	local ue = N(UIParent:GetEffectiveScale())
	local sw, sh
	if type(UIParent.GetSize) == "function" then
		sw, sh = UIParent:GetSize()
		sw, sh = N(sw), N(sh)
	else
		sw, sh = N(UIParent:GetWidth()), N(UIParent:GetHeight())
	end
	local me = N(Minimap:GetEffectiveScale())
	local mx, my = Minimap:GetCenter()
	mx, my = N(mx), N(my)
	if not (ue and ue > 0 and sw and sh and me and me > 0 and mx and my) then return baseDeg end
	local avoid = {}
	for _, name in ipairs({ "WuberDriveButton", "WuberDriveMini" }) do
		local box = boxOf(rawget(_G, name), ue)
		if box then avoid[#avoid + 1] = box end
	end
	if #avoid == 0 then return baseDeg end
	local k = me / ue
	local bw, bh
	if type(b.GetSize) == "function" then
		bw, bh = b:GetSize()
		bw, bh = (N(bw) or 32) * k, (N(bh) or 32) * k
	else
		bw, bh = (N(b:GetWidth()) or 32) * k, (N(b:GetHeight()) or 32) * k
	end
	local cx0, cy0 = mx * k, my * k
	local rk = r * k
	local function clearAt(deg, checkScreen)
		local rad = math.rad(deg)
		local cx = cx0 + math.cos(rad) * rk
		local cy = cy0 + math.sin(rad) * rk
		local box = { cx - bw / 2, cx + bw / 2, cy - bh / 2, cy + bh / 2 }
		if checkScreen and (box[1] < 0 or box[2] > sw or box[3] < 0 or box[4] > sh) then return false end
		for _, a in ipairs(avoid) do
			if overlapsBox(box, a) then return false end
		end
		return true
	end
	if clearAt(baseDeg, true) then return baseDeg end
	for step = 15, 180, 15 do
		if clearAt(baseDeg + step, true) then return baseDeg + step end
		if step < 180 and clearAt(baseDeg - step, true) then return baseDeg - step end
	end
	for step = 0, 180, 15 do
		if clearAt(baseDeg + step, false) then return baseDeg + step end
		if step > 0 and step < 180 and clearAt(baseDeg - step, false) then return baseDeg - step end
	end
	return baseDeg
end

local function placeMinimap(b)
	if not (b and type(Minimap) == "table") then return end
	-- a minimap-button collector may have taken the button into its own strip: leave it where the collector put it
	if type(b.GetParent) == "function" and b:GetParent() ~= Minimap then return end
	if not b.dragging and type(InCombatLockdown) == "function" and call(InCombatLockdown) == true then return end
	local baseDeg = N(W.db and W.db.minimapAngle) or 215
	b.wuberBaseDeg = baseDeg
	local r = ((N(Minimap:GetWidth()) or 140) / 2) + 10
	local deg = b.dragging and baseDeg or dodgeAngle(b, baseDeg, r)
	-- (placed again on every big-button place, see hookDriveButton) the same spot and still on the minimap: nothing to move
	local at = ("%.2f:%.2f"):format(deg, r)
	local _, rel = b:GetPoint(1)
	if b.wuberAt == at and rel == Minimap then return end
	b.wuberAt = at
	local angle = math.rad(deg)
	b:ClearAllPoints()
	b:SetPoint("CENTER", Minimap, "CENTER", math.cos(angle) * r, math.sin(angle) * r)
end

-- The icon lies above the floating big button (DIALOG over its MEDIUM): it looks for a clear place again each
-- time the button is placed (DR.Button.onPlace, chained as Console.lua and Mini.lua do), not only on the DRIVE
-- and FOLD events, so the button floating onto the icon's place (the window shut, a size of 2.2) is never left
-- under the icon until the next event or the 0.6 s settle.
local function hookDriveButton()
	local DR = W.Drive
	local B = type(DR) == "table" and DR.Button
	if type(B) ~= "table" or B.wuberMinimapHook then return false end
	local before = B.onPlace
	B.onPlace = function(...)
		if type(before) == "function" then pcall(before, ...) end
		local b = ui.minimap
		if b and not b.dragging then W.Safe("minimap", placeMinimap, b) end
	end
	B.wuberMinimapHook = true
	return true
end

-- Whether this character may pause the crew (not a helper: review #17)
function UI.MayPause()
	local D = W.Driver
	if type(D) == "table" and type(D.CanPause) == "function" then return call(D.CanPause) ~= false end
	local DR = W.Drive
	return not (type(DR) == "table" and type(DR.Role) == "function" and call(DR.Role) == "helper")
end

local function isDriving()
	local DR = W.Drive
	return type(DR) == "table" and type(DR.IsOpen) == "function" and call(DR.IsOpen) == true
end

local function placeKey(dest)
	if type(dest) ~= "string" or dest == "" then return "" end
	return type(W.PlaceKey) == "function" and W.PlaceKey(dest) or dest:lower()
end

local function usualPlaceKey()
	local u = type(W.Usual) == "function" and call(W.Usual, true) or nil
	if type(u) == "table" then return placeKey(u.dest) end
	return ""
end

local function isWatchedPlace(dest)
	return type(W.IsWatched) == "function" and call(W.IsWatched, dest) == true
end

-- Up to two best open places (usual first, then watched, then list order), cheapest driver per place.
local function bestPlacesLine(list)
	local uKey = usualPlaceKey()
	local seen, t1, t2, t3 = {}, {}, {}, {}
	for _, d in ipairs(list or {}) do
		if d.state == "open" then
			local pk = placeKey(d.dest)
			if pk ~= "" and not seen[pk] then
				seen[pk] = true
				local label = W.PlaceLabel(d.dest) .. " " .. W.Money(d.price)
				if uKey ~= "" and pk == uKey then
					t1[#t1 + 1] = label
				elseif isWatchedPlace(d.dest) then
					t2[#t2 + 1] = label
				else
					t3[#t3 + 1] = label
				end
			end
		end
	end
	local out = {}
	for _, group in ipairs({ t1, t2, t3 }) do
		for _, label in ipairs(group) do
			out[#out + 1] = label
			if #out == 2 then return table.concat(out, " · ") end
		end
	end
	if #out == 0 then return nil end
	return table.concat(out, " · ")
end

local function buildMinimap()
	if ui.minimap or type(Minimap) ~= "table" then return end
	local b = CreateFrame("Button", "WuberMinimapButton", Minimap)
	ui.minimap = b
	b:SetSize(32, 32)
	-- above the window (HIGH): a window dragged over the minimap must not swallow the click that closes it
	b:SetFrameStrata("DIALOG")
	b:SetFrameLevel(8)
	b:RegisterForClicks("LeftButtonUp", "RightButtonUp")
	b:RegisterForDrag("LeftButton")
	ui.minimapButton = b
	b.shadow = T.Circle(b, 36, { 0, 0, 0, 0.5 }, "BACKGROUND")
	b.shadow:SetPoint("CENTER", b, "CENTER", 0, -1)
	b.face = T.Tex(b, "minimap", "ARTWORK")
	b.face:SetSize(30, 30)
	b.face:SetPoint("CENTER", b, "CENTER")
	b.hover = T.Tex(b, "ring", "OVERLAY")
	b.hover:SetSize(32, 32)
	b.hover:SetPoint("CENTER", b, "CENTER")
	b.hover:SetVertexColor(T.RGB("glow"))
	b.hover:Hide()
	b.badge = T.Circle(b, 9, "glow", "OVERLAY")
	b.badge:SetPoint("TOPRIGHT", b, "TOPRIGHT", 0, 0)
	b.badge:Hide()
	b.wantedDot = T.Circle(b, 9, "gold", "OVERLAY", 3)
	b.wantedDot:SetPoint("TOPRIGHT", b, "TOPRIGHT", 0, 0)
	setShown(b.wantedDot, false)
	b.pulse = A.Pulse(b, { size = 64, colour = "magenta", alpha = 0.8, period = 1.2, rings = 2, start = false })

	safeScript(b, "OnClick", function(self, which)
		if which == "RightButton" then
			local DR = W.Drive
			-- (helpers don't pause: only the crew's Warlocks do, review #17)
			if call(IsShiftKeyDown) == true and type(DR) == "table" and type(DR.SetPaused) == "function"
				and type(DR.IsOpen) == "function" and call(DR.IsOpen) == true and UI.MayPause() then
				local paused = call(DR.IsPaused) == true
				call(DR.SetPaused, not paused)
				UI.Toast(paused and W.L["Resumed: inviting riders again"] or W.L["Paused: no new invites"], "info")
				return
			end
			if not UI.Show("drive") then UI.Toast(W.L["Driving isn't available here"], "info") end
		else
			UI.Toggle(nil, self)
		end
	end)
	safeScript(b, "OnDragStart", function(self)
		self.dragging = true
		self:SetScript("OnUpdate", function()
			local ok = pcall(function()
				local mx, my = Minimap:GetCenter()
				local x, y = GetCursorPosition()
				local scale = Minimap:GetEffectiveScale()
				mx, my, x, y, scale = N(mx), N(my), N(x), N(y), N(scale)
				if not (mx and my and x and y and scale and scale > 0) then return end
				if W.db then W.db.minimapAngle = math.floor(math.deg(math.atan2(y / scale - my, x / scale - mx)) + 0.5) end
				placeMinimap(self)
			end)
			if not ok then
				self.dragging = nil
				self:SetScript("OnUpdate", nil)
			end
		end)
	end)
	safeScript(b, "OnDragStop", function(self)
		self.dragging = nil
		self:SetScript("OnUpdate", nil)
		placeMinimap(self)
	end)
	safeScript(b, "OnEnter", function(self)
		self.hover:Show()
		-- (design 4) Wuber's own tip card, beside the button (T.TipShow); the words are as they were
		local lines = {}
		local list = UI.Drivers()
		local open = 0
		for _, d in ipairs(list) do if d.state == "open" then open = open + 1 end end
		local seenLine = nil
		if open == 0 then
			local DL = W.DriverList
			local seen = type(DL) == "table" and type(DL.SeenToday) == "function" and call(DL.SeenToday) or nil
			if type(seen) == "table" and seen[1] and seen[1].place then
				seenLine = W.Lf("No driver open. Seen earlier: %s.", W.PlaceLabel(seen[1].place))
			end
		end
		if seenLine then
			lines[#lines + 1] = { seenLine, "white" }
		else
			lines[#lines + 1] = { W.Plural(open, "%d driver open now", "%d drivers open now"), "white" }
		end
		local places = bestPlacesLine(list)
		if places then lines[#lines + 1] = { places, "white" } end
		local rv = rideView()
		if rideActive(rv) then lines[#lines + 1] = { W.Lf("Your ride: %s to %s", rv.short, W.PlaceLabel(rv.dest)), "glow" } end
		local drive = UI.DriveSummary and UI.DriveSummary()
		if drive then lines[#lines + 1] = { drive, "white" } end
		local dm = W.Mod("UI.Driver.Demand")
		local wantedLine = type(dm) == "table" and type(dm.ridersLookingTipLine) == "function" and call(dm.ridersLookingTipLine) or nil
		if wantedLine then lines[#lines + 1] = { wantedLine, "gold" } end
		if not isDriving() and type(W.IsWarlock) == "function" and call(W.IsWarlock) == true then
			local BZ = W.BusyZones
			local s = type(BZ) == "table" and type(BZ.Summary) == "function" and call(BZ.Summary) or nil
			if type(s) == "table" and N(s.riders) and s.riders >= 1 then
				local asking = N(s.asking) or 0
				local checking = N(s.checking) or 0
				local cap = s.capped == true and BZ.MAX or nil
				if asking > 0 then
					if cap and asking >= cap then
						lines[#lines + 1] = { W.Plural(asking, "%d+ riders asked for a summon in the last 10 minutes", "%d+ riders asked for a summon in the last 10 minutes"), "white" }
					else
						lines[#lines + 1] = { W.Plural(asking, "%d rider asked for a summon in the last 10 minutes", "%d riders asked for a summon in the last 10 minutes"), "white" }
					end
					if checking > 0 then
						if cap and checking >= cap then
							lines[#lines + 1] = { W.Plural(checking, "%d+ Wuber players checked for drivers", "%d+ Wuber players checked for drivers"), "muted" }
						else
							lines[#lines + 1] = { W.Plural(checking, "%d Wuber player checked for drivers", "%d Wuber players checked for drivers"), "muted" }
						end
					end
				elseif checking > 0 then
					if cap and checking >= cap then
						lines[#lines + 1] = { W.Plural(checking, "%d+ Wuber players checked for drivers", "%d+ Wuber players checked for drivers"), "white" }
					else
						lines[#lines + 1] = { W.Plural(checking, "%d Wuber player checked for drivers", "%d Wuber players checked for drivers"), "white" }
					end
				end
			end
		end
		if call(W.Advanced) == false then
			lines[#lines + 1] = W.L["Left-click: open or close. Drag: move."]
			local wm = W.Mod("UI.Window")
			if not isDriving() and type(wm) == "table" and type(wm.tabShown) == "function" and wm.tabShown("Drive") then
				local TipLine = W.L["Right-click: sell summons with Wuber"]
				lines[#lines + 1] = TipLine
			end
		else
			if UI.MayPause() and type(W.Drive) == "table" and type(W.Drive.IsOpen) == "function" and call(W.Drive.IsOpen) == true then
				lines[#lines + 1] = W.L["Left-click: open or close. Right-click: your driver console. Shift-right-click: pause or resume driving. Drag: move."]
			else
				lines[#lines + 1] = W.L["Left-click: open or close. Right-click: your driver console. Drag: move."]
			end
		end
		T.TipShow(self, "Wuber", lines, "ANCHOR_LEFT")
	end)
	safeScript(b, "OnLeave", function(self)
		self.hover:Hide()
		T.TipHide(self)
	end)
	hookDriveButton()
	placeMinimap(b)
	if W.db and W.db.minimapHidden then b:Hide() end
end

-- Pulses the minimap button: magenta while the summon is up and the window is closed, gold
-- (colour "gold") while the big driver button has a click for you.
function UI.FlashMinimap(on, colour)
	local b = ui.minimap
	if not b then return end
	if on then
		colour = colour or "magenta"
		if b.pulseColour ~= colour then
			b.pulseColour = colour
			b.pulse:SetColor(colour)
		end
		if not b.pulse.running then b.pulse:Start() end
	elseif b.pulse.running then
		b.pulse:Stop()
	end
end

local settlePending = false
local function settlePlace()
	settlePending = false
	if ui.minimap and not ui.minimap.dragging then placeMinimap(ui.minimap) end
end

local function schedulePlace()
	if ui.minimap and not ui.minimap.dragging then placeMinimap(ui.minimap) end
	if not settlePending and type(W.After) == "function" then
		settlePending = true
		W.After(0.6, settlePlace)
	end
end

local function refreshMinimap()
	local b = ui.minimap
	if not b then return end
	local hooked = hookDriveButton()
	local baseDeg = N(W.db and W.db.minimapAngle) or 215
	if not b.dragging and (hooked or b.wuberBaseDeg ~= baseDeg) then schedulePlace() end
	local open, matchCount = false, 0
	local driving = isDriving()
	local uKey
	for _, d in ipairs(UI.Drivers()) do
		if d.state == "open" then
			open = true
			if not driving then
				if uKey == nil then uKey = usualPlaceKey() end
				local pk = placeKey(d.dest)
				if (uKey ~= "" and pk == uKey) or isWatchedPlace(d.dest) then
					matchCount = matchCount + 1
				end
			end
		end
	end
	setShown(b.badge, open)
	local dm = W.Mod("UI.Driver.Demand")
	local wanted = type(dm) == "table" and type(dm.ridersLooking) == "function" and call(dm.ridersLooking) ~= nil
	setShown(b.wantedDot, wanted)
	local showCount = (not driving) and matchCount > 0
	if showCount then
		if not b.countBg then
			b.countBg = T.Circle(b, 15, "glow", "ARTWORK", 2)
			b.countBg:SetPoint("BOTTOMRIGHT", b, "BOTTOMRIGHT", 2, -2)
			b.count = T.Text(b, "caption", "ink", "CENTER", "bold", "OVERLAY")
			b.count:SetPoint("CENTER", b.countBg, "CENTER", 0, 0)
		end
		setShown(b.countBg, true)
		setShown(b.count, true)
		b.count:SetText(tostring(matchCount))
	elseif b.countBg then
		setShown(b.countBg, false)
		setShown(b.count, false)
	end
	local rv = rideView()
	if rv and rv.portalUp then
		-- (HUNT-46) the summon's magenta pulse comes back whenever the window is shut
		UI.FlashMinimap(not (ui.win and ui.win:IsShown()))
		return
	end
	-- the driver: gold while the big button has a click for you (and the console isn't showing)
	local want = UI.DriveWantsClick and UI.DriveWantsClick() == true
	local looking = ui.win and ui.win:IsShown() and ui.tab == "Drive"
	UI.FlashMinimap(want and not looking, "gold")
end

UI.RefreshMinimap = function() W.Safe("minimap", refreshMinimap) end

W.Listen("DRIVE", schedulePlace)
W.Listen("FOLD", schedulePlace)
W.Listen("DRIVERS", UI.RefreshMinimap)
W.Listen("SETTINGS", schedulePlace)
W.Listen("SETTINGS", UI.RefreshMinimap)
W.On("PLAYER_REGEN_ENABLED", schedulePlace)

-- internals other modules use (bound at load by later modules, or called late)
Mod.buildMinimap = buildMinimap
Mod.placeMinimap = placeMinimap
Mod.refreshMinimap = refreshMinimap
