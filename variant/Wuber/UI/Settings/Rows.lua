-- Module: UI.Settings.Rows
-- Purpose: Settings building blocks and option logic: rows, toggles, buttons, "Check my game", driving
--   options. (design 2) A page is groups of rows (T.RowGroup): row() adds a row to the group of the row before it,
--   section() starts a new group under a quiet heading that does not say the page's name again.
-- API: UI.settings
-- Internals: LISTWORDS, buildNoteRows, buildNotesSwitch, INNER, KEYWORDS, N, PAD, S, TOP_H, WIN_W, btn, index, buildDriving, keyRow, optToggle, tipsOn, setTips, buildDriving2, buildDriving3, buildRiding8, buildRidingAdv, syncStarterNote,
--   buildWindow8, languageRow, eatsRow, sync8, buttonRow, call, db, dopts, hiddenCount, inCombat, isWarlock, row, runCheck,
--   safeScript, section, headingText, groupAt, grow, set, st, toggleRow, friendlyPlatesOn, turnOnPlates, newerVersion, aboutText,
--   syncUpdates (round 11); (decisions N) resetDone ("3 settings reset." with Undo for 10 s), SENDING and sendingRow (the
--   one quiet row that states what Wuber sends, and how much; its numbers are the code's: see SENDING);
--   (quick wins) NOTES (the two lines' words), noteUnder (a quiet line of what Wuber won't do under
--   a switch, inside the switch's own row; st.notes.autoInvite / st.notes.autoReply)
-- Uses: UI.Kit
-- Later: UI.Tips (IsOn, SetOn: the Tips switch)
-- Events: listens Listen NEWER_VERSION, On PLAYER_REGEN_DISABLED; fires SETTINGS
-- Standalone: no
-- Test: tests/ui/settings/rows_test.lua
-- From: UI_Settings.lua 1-582 (Wuber 2.2.1)
--
-- Wuber: Settings (the cog in the top bar). Every option is a toggle, slider or choice with
-- a one-line label and a tooltip saying exactly what it does: Riding, Driving (Warlocks
-- only), Map, Effects, Sound, and a footer with the window, "Check my game" and the
-- version. Writes W.db / W.Char() and fires "SETTINGS" with the key it changed.

local _, W = ...
local Mod = W.Module("UI.Settings.Rows", { "UI.Kit" })
local KitMod = W.Mod("UI.Kit")
local T = W.Theme
local A = T.Animate
local Try = T.Try
local UI = W.UI

local WIN_W, TOP_H, PAD = KitMod.WIN_W, KitMod.TOP_H, 16 -- (design 2) the screen's side margin is 16
local INNER = WIN_W - PAD * 2

local function S(v) return W.Str(v) end
local function N(v) return W.Num(v) end

local function call(fn, ...)
	if type(fn) ~= "function" then return nil end
	local ok, a, b, c = pcall(fn, ...)
	if not ok then
		W.Error("settings", a)
		return nil
	end
	return a, b, c
end

local function safeScript(frame, script, fn)
	frame:SetScript(script, function(...)
		local ok, err = pcall(fn, ...)
		if not ok then W.Error(script, err) end
	end)
end

local function inCombat() return type(W.InCombat) == "function" and call(W.InCombat) == true end

local function db() return W.db or (W.InitDB and W.InitDB()) or {} end

local function set(key, value)
	db()[key] = value
	W.Fire("SETTINGS", key)
end

local st = { rows = {}, scroll = 0, scrollTarget = 0, index = {}, query = "", view = "home" }
UI.settings = st -- the controls, for tests: st.controls[key]

---------------------------------------------------------------------------
-- Rows
---------------------------------------------------------------------------

-- (quick wins) what Wuber won't do, one quiet line under each of two switches in Driving (the author's picks of 22 Nov;
-- the words live in this one table)
local NOTES = W.LWords(function() return {
	inviteNote = W.L["Wuber won't invite on an unclear whisper or for a place you don't summon to: those wait in your list. It never invites a blocked player."],
	replyNote = W.L["Wuber won't whisper the same person twice in an hour, and never in combat, in a raid, in an instance or during a ride."],
} end)

-- Search (round 9, G1): every row is listed in st.index as it is made (UI.Settings.Find matches
-- its label, description and tooltip); KEYWORDS[label] adds hidden words a player might type.
-- A row added later (another agent's setting) is searchable with no more work; its words go here.
local KEYWORDS = W.LWords(function() return {
	[W.L["My time is worth"]] = W.L["value gold hour price fare cost money worth"],
	[W.L["Auto-accept my driver's invite"]] = W.L["invite group party join accept"],
	[W.L["Leave the driver's group after I pay"]] = W.L["group party leave quit"],
	[W.L["Show sellers heard in chat"]] = W.L["heard chat sellers selling summon trade public warlock list whisper"],
	[W.L["Share drivers with my guild and group"]] = W.L["share guild group party raid drivers hidden messages ask friends"], -- (a Row's search words: never drawn)
	[W.L["Flight offers"]] = W.L["flight master tip flying flight path bird skip gryphon wyvern taxi"],
	[W.L["Suggestions"]] = W.L["suggestions for you hearthstone quests next stop home"], -- (a Row's search words: never drawn)
	[W.L["Favourite drivers online"]] = W.L["favourite favorite favourites heart online driving starts note toast alert notify ride"], -- 2.6.0
	[W.L["Weekly recap"]] = W.L["week weekly recap summary monday card stats rides summons medals title"], -- 2.6.0
	[W.L["Hidden drivers"]] = W.L["hide hidden block ignore unhide show"],
	[W.L["Your badge"]] = W.L["icon crown emblem badge look"],
	[W.L["Post an advert when I go online"]] = W.L["advert advertise chat trade services online"],
	[W.L["List me in Wuber's starter list"]] = W.L["new riders starter list find"],
	[W.L["Note for riders"]] = W.L["note message line text say public riders list row"],
	[W.L["What riders see about you"]] = W.L["privacy private public see visible shown reveals who sees data information"],
	[W.L["Show drivers' notes"]] = W.L["note notes privacy hide drivers list rider"],
	[W.L["Invite riders who whisper me"]] = W.L["auto invite group party whisper app requests"],
	[W.L["Invite public chat riders"]] = W.L["auto invite trade lfg lookingforgroup public chat riders buyers"],
	[W.L["Also answer portal requests"]] = W.L["portal port teleport mage whisper public"],
	[W.L["Group size"]] = W.L["largest group one rider at a time raid group size party"],
	[W.L["Chat channels"]] = W.L["channels to watch advert channels advertise chat channels trade lfg lookingforgroup services general"],
	[W.L["Request words"]] = W.L["keywords whisper words"],
	[W.L["How whispers leave"]] = W.L["whisper send button chat"],
	[W.L["Riders who leave without paying"]] = W.L["block blocked tell why unpaid leavers leave paying"],
	[W.L["Key for the big button"]] = W.L["keybind hotkey binding key"],
	[W.L["Big button size"]] = W.L["scale size bigger smaller fit window"],
	[W.L["Lock the big button"]] = W.L["lock big button position move reset middle centre center place"],
	[W.L["Big button on screen"]] = W.L["show big button keep closed always waiting only in wuber"],
	[W.L["Alert character"]] = W.L["bell alert alt multibox account test forget crew"],
	[W.L["This is my alert window"]] = W.L["bell alert alt multibox account window crew own driver"],
	[W.L["Show ride passphrase"]] = W.L["password code word secret phrase"], -- round 9 (D)
	[W.L["Drivers on the world map"]] = W.L["pins map world openmap addon"],
	[W.L["Badges over heads"]] = W.L["crowns badges pioneer emblems nameplates plates crown badge heads names"],
	[W.L["Turn on friendly nameplates"]] = W.L["nameplates plates names"],
	[W.L["Minimap button"]] = W.L["minimap icon button"],
	[W.L["Effects"]] = W.L["animations portals sparkles motion calm graphics fx"],
	[W.L["Reduce motion"]] = W.L["animations slide sliding still calm fade accessibility"], -- design 2
	[W.L["Sounds"]] = W.L["sound volume audio noise chime ping alert mute quiet"],
	[W.L["Advanced mode"]] = W.L["simple advanced extra tools all settings"],
	[W.L["Realm type"]] = W.L["realm server region eu us pve pvp rp rppvp hardcore"], -- (a Row's search words: never drawn)
	[W.L["Theme"]] = W.L["theme colour color dark light daylight night classic fel ember warm contrast parchment paper ocean teal blue rose pink plum look appearance skin"],
	[W.L["Window size"]] = W.L["scale size bigger smaller zoom position move reset middle centre center"],
	[W.L["Wide pages"]] = W.L["fold unfold wide narrow two pane reset per page"],
	[W.L["What Wuber sends"]] = W.L["privacy limits limit hidden messages message whispers sending sent spam rate how many often chat addon thank thanks"], -- decisions N
	[W.L["Whisper my driver a thank-you after I pay"]] = W.L["thank you thanks whisper goodbye driver paid free"],
	[W.L["Thank-you message"]] = W.L["thank you thanks whisper message text reset goodbye"],
	[W.L["Login tips"]] = W.L["login tips hints help tip advice learn how tutorial coach replay"],
	[W.L["Check my game"]] = W.L["test diagnose problems broken"],
	[W.L["Show Wuber in English"]] = W.L["language english translation translate locale german french spanish portuguese russian korean chinese"],
} end)

-- lists something in the search (rows do it themselves)
local function index(frame, label, desc, tip)
	st.index[#st.index + 1] = { frame = frame, label = label, desc = desc, tip = type(tip) == "string" and tip or nil }
end

-- (design 2) Settings pages are groups of rows (T.RowGroup): one card per group, a divider between its rows, the
-- control at the right. section() ends the group; the next row starts a new one. Rows that follow each other
-- (the next one's y is where the last one ended) share a card.
-- (the page names are compared as the page shows them: translated, with the English key as the text)
local function isPageName(title) return title == W.L["Riding"] or title == W.L["Map"] or title == W.L["This window"] end

-- the heading's words: the page's name is not said again ("Driving: most used" -> "Most used"); a heading
-- that is only the page's name is not drawn
local function headingText(title)
	title = tostring(title or "")
	local rest = title:match("^Driving: (.+)$")
	-- (a translated heading keeps its "Driving: " shape: its first words and ": " are the page's name)
	if not rest and W.Locale.Active() then rest = title:match("^[^:]+: (.+)$") end
	-- (only an ASCII first letter is upper-cased: a byte of a UTF-8 letter on its own is drawn as a box, and
	-- "приглашения" stays as its translation wrote it)
	if rest then return (rest:gsub("^[a-z]", string.upper)) end
	if isPageName(title) then return nil end
	return title
end

local function section(parent, y, title)
	parent.wuberRows = nil
	if y > 10 then y = y + 12 end
	local words = headingText(title)
	if not words then return y end
	local h = T.RowHeading(parent, words)
	h:SetPoint("TOPLEFT", parent, "TOPLEFT", PAD + 16, -y)
	h.topY = y
	st.headings = st.headings or {}
	st.headings[#st.headings + 1] = h
	return y + 15 + h.gap
end

-- the card a row at y joins: the one the last row of this parent ended at y, else a new one
local function groupAt(parent, y)
	local g = parent.wuberRows
	if not g or g.nextY ~= y then
		g = T.RowGroup(parent, INNER)
		g:SetPoint("TOPLEFT", parent, "TOPLEFT", PAD, -y)
		g.topY, g.nextY = y, y
		parent.wuberRows = g
		st.groups = st.groups or {}
		st.groups[#st.groups + 1] = g
	end
	return g
end

-- A row: its name and a line under it on the left (both wrap: never cut, never "..."), the control on the right.
-- height: "slider" (desc is the grey caption at the right, r.below the room for the slider) or a number over 50
-- (room under the words for the caller's own control, which it anchors to r.below or r's bottom left, 16 and 12 in).
-- more: further T.RowGroup row options (right, value, on, onChange, onClick, buttonW).
-- Returns the row (r.label = its title, r.desc = its second line or caption; setting their text lays the row
-- out again) and the y under it. The whole row shows the tooltip.
local function row(parent, y, label, desc, tip, height, textW, more)
	local g = groupAt(parent, y)
	local o = { title = label, sub = desc, tip = { title = label, body = tip } }
	if type(more) == "table" then for k, v in pairs(more) do o[k] = v end end
	local room
	local slider = height == "slider"
	if slider then
		-- (design 3) a caption too long to stand beside its name (it left "Group / size" two words on two lines) goes under the
		-- name as the row's second line instead, whole; a short one stays at the right
		local need = math.ceil((N(T.MeasureText(label, "body", "bold")) or 0) * 1.04) + math.ceil(N(T.MeasureText(desc or "", "body", "medium")) or 0) + 2
		local fits = (T.poppins ~= false) and (need + T.ROW.gap + T.ROW.pad * 2 + 4 <= INNER)
		if fits then
			o.sub, o.right, o.value = nil, "value", desc or ""
		else
			o.sub = desc or ""
		end
		room = 24
	elseif tonumber(height) and height > 50 then
		room = height - 54
	end
	if room then
		o.below = CreateFrame("Frame", nil, parent)
		o.below:SetSize(INNER - 28, room)
	end
	local r = g:Row(o)
	r.label, r.desc = r.title, r.value or r.sub
	g:Layout()
	local h = N(r:GetHeight()) or 44
	g.nextY = y + h
	st.rows[#st.rows + 1] = r
	index(r, label, desc, tip)
	return r, y + h
end

-- more room under a row's words (the badge picker's second line of badges): returns what was added
local function grow(r, extra)
	if not (r and r.below and r.group) then return 0 end
	r.below:SetHeight((N(r.below:GetHeight()) or 0) + extra)
	r.group:Layout()
	r.group.nextY = r.group.nextY + extra
	return extra
end

-- (quick wins) a quiet line of plain text under a switch's own words, inside the switch's row (the same card, no divider
-- between, no control). It wraps and the row grows; ctl is the switch (st.controls[...]), y the y under its row.
-- Returns the new y and the text. The row's label, sub line and tooltip are not touched.
local function fitNoteUnderPara(f, text)
	local ph = f.text:SetPara(text)
	local Pages = W.Mod("UI.Settings.Pages")
	for word in tostring(text):gmatch("%S+") do
		if (N(T.MeasureText(word, "caption", "regular")) or 0) * 1.07 > INNER - 28 then
			local lines = Pages and Pages.linesFor and Pages.linesFor(f.text, text, "caption", INNER - 28) or 1
			local had = f.text.paraLines or 1
			if lines > had then
				ph = ph + (lines - had) * (T.DrawnSize("caption") + T.Spacing("caption"))
				f.text:SetHeight(ph)
				Try(f.text, "SetMaxLines", lines + 1)
				f.text.paraLines = lines
			end
			break
		end
	end
	f:SetHeight(ph)
end

local function noteUnder(ctl, y, text)
	local r = ctl and ctl.row
	if not (r and r.group and not r.below) then return y end
	local f = CreateFrame("Frame", nil, r)
	f:SetSize(INNER - 28, 14)
	f.text = T.Para(f, "caption", "muted", INNER - 28, "regular")
	f.text:SetPoint("TOPLEFT", f, "TOPLEFT", 0, 0)
	fitNoteUnderPara(f, text)
	local before = N(r:GetHeight()) or 0
	r.below = f
	r.group:Layout()
	local extra = (N(r:GetHeight()) or before) - before
	r.group.nextY = r.group.nextY + extra
	return y + extra, f
end

local function toggleRow(parent, y, key, label, desc, tip, get, put)
	local r
	r, y = row(parent, y, label, desc, tip, nil, nil, { right = "switch", on = get(), onChange = function(on, self) put(on, self) end })
	local t = r.switch
	t.get, t.put, t.row = get, put, r
	st.controls[key] = t
	return y, r
end

local function fitExtraRows(g)
	for _, e in ipairs(g.wuberExtraRows or {}) do
		local r = e.r
		if r and r.switch then
			local sw = N(r.switch:GetWidth()) or 44
			local room = math.max(100, INNER - 16 - sw - 8 - e.w - 20)
			if r.title then r.title:SetWidth(room) end
			if r.sub then r.sub:SetWidth(room) end
		end
	end
end

-- (k4) a pill's width: as it was unless its words, as the game draws them (about 7% over the font table) and the pill's
-- own padding (half its height each side) need more, so longer words are not cut; never under w.
function Mod.pillW(text, w, h)
	if type(T.MeasureText) ~= "function" then return w end
	local px, weight = "sub", "medium"
	if h >= 48 then px, weight = "heading", "bold" elseif h >= 36 then px, weight = "body", "medium" end
	return math.max(w, math.ceil((N(T.MeasureText(text, px, weight)) or 0) * 1.07) + h)
end

-- (k4) T.Segmented options: the opts as given while every label fits; else the segments are sized
-- by their words, with the padding at each side eased until the words fit the width
function Mod.segOpts(choices, width, height, opts)
	if type(T.MeasureText) ~= "function" then return opts end
	local ph = height - 4
	local px, weight = "sub", "medium"
	if ph >= 48 then px, weight = "heading", "bold" elseif ph >= 36 then px, weight = "body", "medium" end
	local pad = (type(opts) == "table" and tonumber(opts.pad)) or (ph / 2)
	local byLabel = type(opts) == "table" and opts.byLabel
	local n, texts, over = #choices, 0, false
	for _, ch in ipairs(choices) do
		local tw = (N(T.MeasureText(ch.label, px, weight)) or 0) * 1.05
		texts = texts + tw
		if not byLabel and tw + pad * 2 + 2 > (width - 4) / n then over = true end
	end
	-- sized by words, the segments shrink to the width in proportion: a little (2.5%) the labels take; much more than
	-- that cuts them
	if byLabel and (width - 4) / (texts + (pad * 2 + 2) * n) < 0.93 then over = true end
	if not over then return opts end
	local room = (width - 4 - texts) / n - 2
	return { byLabel = true, pad = math.max(2, math.min(pad, math.floor(room / 2))),
		stackIfTight = type(opts) == "table" and opts.stackIfTight or nil }
end

function Mod.segmented(parent, choices, value, onChange, width, height, opts)
	return T.Segmented(parent, choices, value, onChange, width, height, Mod.segOpts(choices, width, height, opts))
end

-- (k4) the row's words need more lines beside the pill than they did beside the switch alone (longer words): the
-- row gives the pill's width out of its own room, so the words wrap and the row grows. Returns how much it grew
-- (0 where the words fit as they are).
function Mod.widenRow(g, r, w)
	if not (r.switch and r.textX and g.width and T.ParaLines) then return 0 end
	local sw = N(r.switch:GetWidth()) or 44
	local room = math.max(100, INNER - 16 - sw - 8 - w - 20)
	local was = math.max(40, g.width - r.textX - (r.rightW + T.ROW.gap) - T.ROW.pad)
	if room >= was then return 0 end
	local more = T.ParaLines(r.titleText, T.ROW.title, "bold", room) > T.ParaLines(r.titleText, T.ROW.title, "bold", was)
	if not more and (r.subText or "") ~= "" then
		more = T.ParaLines(r.subText, T.ROW.sub, "regular", room) > T.ParaLines(r.subText, T.ROW.sub, "regular", was)
	end
	if not more then return 0 end
	local before = N(r:GetHeight()) or 0
	r.rightW = g.width - r.textX - T.ROW.pad - T.ROW.gap - room
	g:Layout()
	local grew = (N(r:GetHeight()) or before) - before
	g.nextY = g.nextY + grew
	return grew
end

local function attachSwitchButton(r, key, text, width, tipTitle, tipBody, onClick)
	-- (#261) the pill is as wide as it was unless its words, as the game draws them (about 7% over the font table), need more: its label
	-- stands 8 in from each end (a capsule's curve is under the words only past that), not 13, so the row beside it keeps its room
	local PAD = 8
	width = math.max(width, math.ceil(T.MeasureText(text, "sub", "medium") * 1.07) + PAD * 2 + 2)
	local b = T.Pill(r, text, "dark", width, 26)
	b.label:ClearAllPoints()
	b.label:SetPoint("LEFT", b, "LEFT", PAD, 0)
	b.label:SetPoint("RIGHT", b, "RIGHT", -PAD, 0)
	b.label.wuberRoom = width - PAD * 2
	b.label:SetText(text or "")
	b:SetPoint("RIGHT", r.switch, "LEFT", -8, 0)
	b.fill:SetColor("raised")
	b:HookScript("OnLeave", function(self) self.fill:SetColor("raised") end)
	safeScript(b, "OnClick", function() onClick(b) end)
	T.Tip(b, tipTitle, tipBody)
	if key then st.controls[key] = b end
	local g = r.group
	local extra = 0
	if g then
		if not g.wuberExtraRows then
			g.wuberExtraRows = {}
			local orig = g.Layout
			g.Layout = function(self, ...)
				local h = orig(self, ...)
				fitExtraRows(self)
				return h
			end
		end
		g.wuberExtraRows[#g.wuberExtraRows + 1] = { r = r, w = width }
		fitExtraRows(g)
		extra = Mod.widenRow(g, r, width)
	end
	return b, extra
end

-- one small button at the row's right (fitted to its words unless a width is given)
local function buttonRow(parent, y, key, label, desc, tip, text, onClick, width)
	local r
	r, y = row(parent, y, label, desc, tip, nil, nil, { right = "button", value = text, buttonW = width, onClick = function(_, b) onClick(b) end })
	local b = r.button
	b.row = r
	st.controls[key] = b
	return y, b, r
end

-- (decisions N) After a reset: "3 settings reset." with an Undo button for 10 s (UI.UndoToast). n: how many saved
-- values the reset changed; undo puts exactly those back. Nothing changed: the reset's old line (same), unless an
-- Undo is still up (a second click on Reset must not take it away).
local function resetDone(n, undo, same)
	if n > 0 and type(UI.UndoToast) == "function" then
		return UI.UndoToast(W.Plural(n, "%d setting reset.", "%d settings reset."), undo)
	end
	if not (type(UI.UndoPending) == "function" and UI.UndoPending()) then UI.Toast(same, "info") end
end

-- (decisions N) What Wuber sends, in one place a player can read. Every number is the code's:
--   12 at once, 2 a second: the two hidden outboxes together. Net (Net.Base: NETK.BURST = 4 at once, NETK.RATE = 1 a
--     second; Net.Transport sends to the hidden channels and by hidden whisper to a driver or rider) and the crew's
--     (Drive.Team: 8 at once, 1 a second; to the party or raid, and by hidden whisper to the crew and, through
--     Drive.Bell, the alert character).
--   once an hour for each person; never in combat, a raid, an instance or during a ride: Drive.AutoReply
--     (DR.REPLY_EVERY = 3600, DR.CanReply), the only chat line sent without a click until the Messages switches.
-- (the 20 rewrites, W-13) the row shows the short line; the whole of what is sent is its tooltip
local SENDING = W.LWords(function() return { title = W.L["What Wuber sends"],
	text = W.L["Hidden messages: at most 12 at once, then 2 a second. One whisper back to a public request (once an hour for each person, never in combat), and one thank-you whisper to your driver after you pay (change or switch off in Settings). Every other line waits for your click, unless you switched it on in Messages."],
	tip = W.L["Hidden messages go only to Wuber's own hidden channels, to your group and to your driver, your riders, your crew and your alert character, and to other Wuber players Wuber knows of or who write \"wuber\" in public chat (a hidden question whether they are driving, from login and before you use any feature, which shows them that you run Wuber and are online), and while you drive other Wuber players see your name, that you are online and driving, your price, place and map position, whether you are open, paused or busy, your faction and your Wuber version: at most 12 at once, then at most 2 a second. The only chat lines Wuber sends by itself are one whisper back to a public request (at most once an hour for each person; never in combat, in a raid, in an instance or during a ride), one thank-you whisper to your driver after a paid or free ride (which you can change or switch off in Settings; never in combat, in a raid or in an instance), and the lines you switch on in Messages; every other line waits for your own click or key press."] } end)
local function sendingRow(parent, y)
	local r
	r, y = row(parent, y, SENDING.title, SENDING.text, SENDING.tip)
	st.sendingRow = r
	return y
end

---------------------------------------------------------------------------
-- What each option does
---------------------------------------------------------------------------

local function isWarlock()
	if type(W.IsWarlock) == "function" then return call(W.IsWarlock) == true end
	return false
end

local function hiddenCount()
	local n = 0
	local h = db().hidden
	if type(h) == "table" then for _ in pairs(h) do n = n + 1 end end
	return n
end

local function friendlyPlatesOn()
	local cc = rawget(_G, "C_CVar")
	local g1 = type(cc) == "table" and type(cc.GetCVar) == "function" and cc.GetCVar or nil
	local g2 = rawget(_G, "GetCVar")
	local raw
	if g1 then
		local ok, r = pcall(g1, "nameplateShowFriends")
		if ok and r ~= nil then raw = r end
	end
	if raw == nil and type(g2) == "function" then
		local ok, r = pcall(g2, "nameplateShowFriends")
		if ok and r ~= nil then raw = r end
	end
	if raw ~= nil then
		local s = S(raw)
		if s == "1" then return true end
		if s == "0" then return false end
		local n = N(raw)
		if n ~= nil then return n == 1 end
		local p = type(W.Plain) == "function" and W.Plain(raw) or raw
		return p == true
	end
	local gb = (type(cc) == "table" and type(cc.GetCVarBool) == "function" and cc.GetCVarBool)
		or rawget(_G, "GetCVarBool")
	if type(gb) == "function" then
		local ok, r = pcall(gb, "nameplateShowFriends")
		if ok then
			local p = type(W.Plain) == "function" and W.Plain(r) or r
			return p == true
		end
	end
	return false
end

-- true only when the game's Sound in Background setting is known to be off ("0"); read each time, never cached
local function soundInBgOff()
	local cc = rawget(_G, "C_CVar")
	local g1 = type(cc) == "table" and type(cc.GetCVar) == "function" and cc.GetCVar or nil
	local g2 = rawget(_G, "GetCVar")
	local raw
	for _, g in ipairs({ g1 or false, g2 or false }) do
		if raw == nil and type(g) == "function" then
			local ok, r = pcall(g, "Sound_EnableSoundWhenGameIsInBG")
			if ok and r ~= nil then raw = r end
		end
	end
	return raw ~= nil and S(raw) == "0"
end

local function turnOnPlates()
	if inCombat() then
		UI.Toast(W.L["Leave combat first"], "warn")
		return
	end
	local plates = W.Plates
	if type(plates) == "table" and type(plates.TurnOnFriendlyPlates) == "function" then
		local ok, res, why = pcall(plates.TurnOnFriendlyPlates)
		if ok and res == true then
			-- W.Plates already toasted the longer line with the Shift+V hint; a second toast would replace it
		elseif ok and res ~= false then
			UI.Toast(W.L["Friendly nameplates are on"], "found")
		elseif S(why) or not ok then
			UI.Toast(S(why) or W.L["Couldn't turn them on. Try the game's Interface options."], "warn")
		end
		-- else: W.Plates already toasted its own failure line, which carries the Shift+V hint
	else
		UI.Toast(W.L["Turn on friendly nameplates in the game's Interface options"], "info")
	end
	if type(UI.UpdateSettings) == "function" then UI.UpdateSettings() end
end

-- (prep-242 r3 G) a Check my game line is shown whole: it wraps, and its row grows to the lines it takes
local function fitLine(l)
	local h = N(l.text:GetStringHeight())
	if not h or h <= 0 then
		-- (prep-242 r3 G2) a font not loaded yet reports 0: that is unknown, so count the lines the words need (at most 3)
		local fs = l.text
		local room = N(fs.wuberRoom) or (INNER - 52)
		local wide = T.MeasureText(tostring(fs.wuberText or ""), fs.wuberBase or "caption", fs.wuberWeight)
		local n = math.max(1, math.min(3, math.ceil((N(wide) or 0) / math.max(1, room))))
		h = n * T.DrawnSize("caption") + (n - 1) * T.Spacing("caption")
	end
	local rowH = math.max(20, math.ceil(h) + 6)
	l:SetHeight(rowH)
	return rowH + 2
end

-- "Check my game": retries refused actions, then W.SelfTest() -> { { name, ok, detail } }
local function runCheck()
	if type(W.RetryBlocked) == "function" then call(W.RetryBlocked) end
	local res = st.results
	local list = type(W.SelfTest) == "function" and call(W.SelfTest) or nil
	res.lines = res.lines or {}
	for _, l in ipairs(res.lines) do l:Hide() end
	local y = 44
	local pass, fail = 0, 0
	if type(list) ~= "table" then
		res.head:SetText(W.L["The check isn't available in this version"])
		res.head:SetTextColor(T.RGB("red"))
		res:SetHeight(60)
	else
		for i, item in ipairs(list) do
			if type(item) == "table" then
				local ok = item.ok == true
				if ok then pass = pass + 1 else fail = fail + 1 end
				local l = res.lines[i]
				if not l then
					l = CreateFrame("Frame", nil, res)
					l:SetSize(INNER - 28, 20)
					l.icon = T.Icon(l, "check", 14, "glow", "ARTWORK")
					l.icon:SetPoint("LEFT", l, "LEFT", 0, 0)
					l.text = T.Text(l, "caption", "white", "LEFT", "medium")
					T.Lines(l.text, 3) -- (prep-242 r3 G) a long line wraps, never cut
					l.text:SetPoint("LEFT", l, "LEFT", 22, 0)
					l.text:SetWidth(INNER - 52)
					l:EnableMouse(true)
					T.Tip(l, function(self) return self.name end, function(self)
						if self.ok then return W.L["Works in your game."] end
						return W.Lf("Not working: %s. Wuber carries on without it.", self.detail or W.L["unknown"])
					end)
					res.lines[i] = l
				end
				l.name, l.ok, l.detail = S(item.name) or "?", ok, S(item.detail)
				l:ClearAllPoints()
				l:SetPoint("TOPLEFT", res, "TOPLEFT", 14, -y)
				l.wuberY = y
				T.SetIcon(l.icon, ok and "check" or "close")
				l.icon:SetVertexColor(T.RGB(ok and "glow" or "red"))
				l.text:SetText(l.name .. ((not ok and l.detail) and ("  ·  " .. l.detail) or ""))
				l.text:SetTextColor(T.RGB(ok and "white" or "red"))
				l:Show()
				y = y + fitLine(l)
			end
		end
		-- the driver's readiness (Warlocks and crew members) and the crew's message counters
		local DRm = W.Drive
		local extra = {}
		local role = type(DRm) == "table" and call(DRm.Role) or nil
		if type(DRm) == "table" and (isWarlock() or role == "helper" or role == "driver") then
			local rl = call(DRm.Readiness)
			if type(rl) == "table" then
				for _, l in ipairs(rl) do
					if type(l) == "table" and S(l.text) then extra[#extra + 1] = { name = l.text, ok = l.ok ~= false, driver = true } end
				end
			end
			local cm = type(DRm.comm) == "table" and DRm.comm or nil
			if cm then
				extra[#extra + 1] = { name = W.Lf("Crew messages: %d sent, %d refused, %d heard", N(cm.sent) or 0, N(cm.failed) or 0, N(cm.heard) or 0),
					ok = (N(cm.failed) or 0) == 0 }
			end
		end
		for _, item in ipairs(extra) do
			local i = #res.lines + 1
			for k, l in ipairs(res.lines) do if not l:IsShown() then i = k break end end
			local l = res.lines[i]
			if not l then
				l = CreateFrame("Frame", nil, res)
				l:SetSize(INNER - 28, 20)
				l.icon = T.Icon(l, "check", 14, "glow", "ARTWORK")
				l.icon:SetPoint("LEFT", l, "LEFT", 0, 0)
				l.text = T.Text(l, "caption", "white", "LEFT", "medium")
				T.Lines(l.text, 3) -- (prep-242 r3 G) a long line wraps, never cut
				l.text:SetPoint("LEFT", l, "LEFT", 22, 0)
				l.text:SetWidth(INNER - 52)
				l:EnableMouse(true)
				T.Tip(l, function(self) return self.name end, function(self) return self.ok and W.L["Fine."] or W.L["Needs a look: see your Drive tab."] end)
				res.lines[i] = l
			end
			l.name, l.ok = item.name, item.ok
			l:ClearAllPoints()
			l:SetPoint("TOPLEFT", res, "TOPLEFT", 14, -y)
			l.wuberY = y
			T.SetIcon(l.icon, item.ok and "check" or "close")
			l.icon:SetVertexColor(T.RGB(item.ok and "glow" or "red"))
			l.text:SetText(item.name)
			l.text:SetTextColor(T.RGB(item.ok and "white" or "red"))
			l:Show()
			y = y + fitLine(l)
		end
		-- (HUNT-108) the crossed lines under the game checks: driver lines and the crew messages line
		local badDrv, badOther = 0, 0
		for _, item in ipairs(extra) do
			if not item.ok then if item.driver then badDrv = badDrv + 1 else badOther = badOther + 1 end end
		end
		if fail == 0 and badDrv + badOther > 0 then
			local n = badDrv + badOther
			if badOther == 0 then
				res.head:SetText(W.Plural(n, "All %2$d game checks passed. %1$d driver line needs a look: see your Drive tab.", "All %2$d game checks passed. %1$d driver lines need a look: see your Drive tab.", pass))
			else
				res.head:SetText(W.Plural(n, "All %2$d game checks passed. %1$d line below needs a look.", "All %2$d game checks passed. %1$d lines below need a look.", pass))
			end
			res.head:SetTextColor(T.RGB("red"))
		elseif fail == 0 then
			res.head:SetText(W.Lf("All %d checks passed. Your game runs Wuber fully.", pass))
			res.head:SetTextColor(T.RGB("glow"))
		else
			res.head:SetText(W.Lf("%d passed, %d not working (Wuber works around them)", pass, fail))
			res.head:SetTextColor(T.RGB("red"))
		end
		-- (language rounds) the lines start under the head's real lines: a head of three lines ("... voir l'onglet
		-- Conduire.") ran into the first line at 44. A head of two lines at most keeps 44.
		do
			local n = N(T.ParaLines(tostring(res.head.wuberText or res.head:GetText() or ""), "caption", "bold", INNER - 28)) or 1
			local shift = math.max(0, 14 + n * T.DrawnSize("caption") + (n - 1) * T.Spacing("caption") + 5 - 44)
			if shift > 0 then
				for _, l in ipairs(res.lines) do
					if l:IsShown() and l.wuberY then
						l:ClearAllPoints()
						l:SetPoint("TOPLEFT", res, "TOPLEFT", 14, -(l.wuberY + shift))
					end
				end
				y = y + shift
			end
		end
		res:SetHeight(y + 12)
	end
	res:Show()
	A.FadeIn(res, 0.25)
	UI.LayoutSettings()
	-- the results come into view whole: scrolled down just far enough that the card's
	-- bottom clears the scroll area (folded it is only a phone's height), never past its own top
	if st.clip and st.clip.GetHeight and st.scrollMax then
		local base = st.restTop or 0
		local rowTop = base + (st.checkRowY or st.checkY or 0) -- the Check row's top: the view starts there when it all fits
		-- (design 1, M) the row's real place: wrapped text above it grew the page, so what the build counted can be short
		local shift = 0
		local crow = st.controls.check and st.controls.check.GetParent and st.controls.check:GetParent()
		local okt, ct = pcall(st.content.GetTop, st.content)
		local okr, rt = pcall(crow and crow.GetTop or function() end, crow)
		ct, rt = okt and N(ct), okr and N(rt)
		if ct and rt then shift = (ct - rt) - rowTop end
		rowTop = rowTop + shift
		-- (REV-r27-1) the footer line under the card (8 + 8 below it) comes into view whole too
		-- (the Settings diet) in Advanced, the Wide pages frame sits between the card and the footer: its place is the frame's own
		local footTop = st.frameTop and st.winFoot and st.frameTop[st.winFoot]
		local bottom
		if footTop then
			bottom = shift + footTop + 8 + (st.about and N(st.about:GetStringHeight()) or 13) + 4
		else
			bottom = shift + base + (st.checkY or 0) + (N(res:GetHeight()) or 60) + 16 + (st.about and N(st.about:GetStringHeight()) or 13) + 4
		end
		local room = N(st.clip:GetHeight()) or 0
		-- all of it fits: start at the Check row; else the card's bottom is what shows. The 4 after the footer line is only
		-- margin: it is not asked of the view, so a page that is 4 short of fitting still shows the Check row whole
		local want = (bottom - rowTop <= room) and (rowTop - 4) or (bottom - 4 - room)
		st.scrollTarget = math.max(st.scrollMin or 0, math.min(st.scrollMax, want))
		if st.scrollTarget ~= st.scroll then
			st.scroll = st.scrollTarget
			st.content:ClearAllPoints()
			st.content:SetPoint("TOPLEFT", st.clip, "TOPLEFT", 0, st.scroll)
		end
	end
end

---------------------------------------------------------------------------
-- Driving (2.0): the engine's options (W.Drive), one row each
---------------------------------------------------------------------------

local function DR() return W.Drive or {} end
local function dopts()
	local o = call(DR().opts)
	return type(o) == "table" and o or {}
end

-- (round 9) this window is a crew member: its passphrase follows the captain's
local function crewWindow()
	local DRv = W.Drive
	if type(DRv) ~= "table" or type(DRv.IsCaptain) ~= "function" then return false end
	local ok, cap = pcall(DRv.IsCaptain)
	return ok and cap == false
end

-- the passphrase as it is in force here (the captain's on a crew window)
local function passOn()
	if type(W.PassphraseOn) == "function" then
		local ok, v = pcall(W.PassphraseOn)
		if ok then return v == true end
	end
	return dopts().showPass == true
end

local function setOpt(key, v)
	local d = DR()
	if type(d.SetOpt) == "function" then call(d.SetOpt, key, v) else dopts()[key] = v end
	W.Fire("SETTINGS", "drive." .. key)
end
local function btn()
	local db = W.db and W.db.drive
	local b = type(db) == "table" and db.button
	return type(b) == "table" and b or {}
end
local function btnChanged()
	local B = DR().Button
	if type(B) == "table" and type(B.Refresh) == "function" then call(B.Refresh) end
	W.Fire("SETTINGS", "drive.button")
end

-- a label with a text field under it (commit on Enter / focus lost)
local function fieldRow(parent, y, key, label, desc, tip, get, put, opts2)
	local r
	r, y = row(parent, y, label, desc, tip, 88)
	-- round 9: the box is 12 wider and its text 5 nearer each end, so a default list ("summon summons summ
	-- sum inv invite ride taxi") shows whole, never cut short (the pill's round ends still clear it)
	local f = T.Field(r, INNER - 16, 30, {
		max = opts2 and opts2.max or 120, placeholder = opts2 and opts2.placeholder or "", size = "caption",
		get = get, onCommit = function(text) put(text) end,
	})
	f:SetPoint("BOTTOMLEFT", r, "BOTTOMLEFT", 8, 12)
	f.edit:ClearAllPoints()
	f.edit:SetPoint("TOPLEFT", f, "TOPLEFT", 10, 0)
	f.edit:SetPoint("BOTTOMRIGHT", f, "BOTTOMRIGHT", -10, 0)
	T.Tip(f.edit, label, tip)
	f.get = get
	st.controls[key] = f
	st.fields[#st.fields + 1] = f
	return y, f, r
end

local function thankRows(parent, y)
	y = toggleRow(parent, y, "thankWhisper", W.L["Whisper my driver a thank-you after I pay"], W.L["In your own words (empty: sends nothing)."],
		W.L["Whispers your driver once after a paid or free ride, before Wuber leaves the group (never in combat, a raid or an instance)."],
		function() return db().thankWhisper ~= false end, function(on) set("thankWhisper", on) end)
	local thankField, thankRow
	local thankResetW = Mod.pillW(W.L["Reset"], 64, 30)
	y, thankField, thankRow = fieldRow(parent, y, "thankText", W.L["Thank-you message"], W.L["{driver} becomes your driver's name."],
		W.L["Sent once by whisper after a paid or free ride. {driver} becomes your driver's name. Leave empty to send nothing."],
		function() local v = db().thankText; return type(v) == "string" and v or W.L["Thank you, {driver}! o/"] end,
		function(t)
			local okText, cleanedOrWhy = W.ValidateThankText(t)
			if not okText then
				if thankRow and thankRow.desc then thankRow.desc:SetText(cleanedOrWhy) end
				UI.Toast(cleanedOrWhy, "warn")
				UI.UpdateSettings()
				return
			end
			if thankRow and thankRow.desc then thankRow.desc:SetText(W.L["{driver} becomes your driver's name."]) end
			set("thankText", cleanedOrWhy)
			UI.UpdateSettings()
		end, { max = 255, placeholder = W.L["Thank you, {driver}! o/"] })
	thankField:SetWidth(INNER - 16 - thankResetW - 8)
	local thankReset = T.Pill(thankRow, W.L["Reset"], "dark", thankResetW, 30)
	thankReset:SetPoint("LEFT", thankField, "RIGHT", 8, 0)
	thankReset.fill:SetColor("raised")
	thankReset:HookScript("OnLeave", function(self) self.fill:SetColor("raised") end)
	safeScript(thankReset, "OnClick", function()
		if thankRow and thankRow.desc then thankRow.desc:SetText(W.L["{driver} becomes your driver's name."]) end
		set("thankText", W.L["Thank you, {driver}! o/"])
		UI.UpdateSettings()
	end)
	T.Tip(thankReset, W.L["Reset"], W.L["Puts the default thank-you message back."])
	st.controls.thankReset = thankReset
	return y
end

local function sliderRow(parent, y, key, label, desc, tip, sopts, action)
	local r
	r, y = row(parent, y, label, desc, tip, "slider")
	local bw = action and (action.width or 60) or 0
	local slW = action and (INNER - 28 - bw - 10) or (INNER - 28)
	if action then y = y + grow(r, 4) end
	local sl = T.Slider(r, slW, sopts)
	sl.holder:SetPoint("LEFT", r.below, "LEFT", 0, 0)
	T.Tip(sl, label, tip)
	sl.get = sopts.get
	sl.onChange = sl.onChange or sopts.onChange
	st.controls[key] = sl
	st.sliders[#st.sliders + 1] = sl
	if action then
		local b = T.Pill(r, action.label, "dark", bw, 26)
		b:SetPoint("RIGHT", r.below, "RIGHT", 0, 0)
		b.fill:SetColor("raised")
		b:HookScript("OnLeave", function(self) self.fill:SetColor("raised") end)
		safeScript(b, "OnClick", function() action.onClick(b) end)
		T.Tip(b, action.label, action.tip)
		if action.key then st.controls[action.key] = b end
		r.actionBtn = b
	end
	return y, sl, r
end

local function optToggle(parent, y, key, label, desc, tip)
	return toggleRow(parent, y, "drive." .. key, label, desc, tip,
		function() return dopts()[key] == true end, function(on) setOpt(key, on) end)
end

local function listText(v)
	if type(v) == "table" then return table.concat(v, " ") end
	return S(v) or ""
end

-- "press a key" capture for the big button
-- (driver list, build C) the driver's note, what riders see about a driver, and the rider's switch for notes.
-- Every word here is a DRAFT for the maintainer (listed in the pull request); none is shortened to fit.
local LISTWORDS = W.LWords(function() return {
	noteName = W.L["Note for riders"],
	noteDesc = W.L["A short line riders read on your row. Empty: none."],
	noteTip = W.L["A short line (32 letters at most) that rides on your regular beacon, so riders read it on your row and on the Confirm card before they ask you. Empty: nothing is added. Letters, digits and simple punctuation only; no links, no gold selling. Changing it sends no extra message: the next regular beacon carries it."],
	notePlaceholder = W.L["No note"],
	noteSeen = W.L["Shown to your realm and faction while open."],
	noteFull = W.L["Not sent right now: your beacon is full"],
	noteWhy = {
		word = W.L["it has a word Wuber doesn't allow (gold selling, links)"],
		digits = W.L["it has a long number in it"],
		link = W.L["it has a web address in it"],
		codes = W.L["it has a colour code or a picture code in it"],
		none = W.L["it has nothing Wuber can send (letters, digits and . , ! ? : ( ) ' - only)"],
		other = W.L["the spam filter refused it"],
	},
	seenName = W.L["What riders see about you"],
	seenText = W.L["While you are open as a driver, every Wuber user on your realm and faction can see: your character's name and service name, that you are online, the place you stand in and where on its map, your price, whether you are free, busy or paused, how many are waiting and whether your group is full, who summons for you when that is another character, your PvP danger warning while there is one, your badge, your average summon time and summon count, your note, which Wuber version you use, and, with List me on, your name in the next release's starter list. While you are closed, your Wuber sends nothing about you. Riders who heard you in the last 14 days remember your name and the place you were at, so they can ask you again. Their Wuber also passes your name to other Wuber users so those can ask whether you are open (they see you only if you answer): for 30 minutes after it last heard you and, unless you turn off \"List me in Wuber's starter list\", for 24 hours (a Wuber founder's for 30 days). That switch also keeps the place (never your name) out of \"Seen in the last 48 hours\" on their screen."],
	showName = W.L["Show drivers' notes"],
	showDesc = W.L["The short line a driver adds under their place."],
	showTip = W.L["On: a driver's note shows on their row, in its tooltip and on the Confirm card. Off: no notes are shown. Hiding a driver hides their note too. Drivers set their own notes; Wuber can't check them."],
} end)

local function driverNoteChar()
	local ch = type(W.Char) == "function" and call(W.Char)
	return type(ch) == "table" and ch or nil
end

local function buildNoteRows(drive, dy)
	local DL = W.DriverList
	if type(DL) ~= "table" or type(DL.CleanNote) ~= "function" then return dy end
	local LW = LISTWORDS
	local y, f, r = fieldRow(drive, dy, "driverNote", LW.noteName, LW.noteDesc, LW.noteTip,
		function()
			local ch = driverNoteChar()
			return ch and S(ch.driverNote) or ""
		end,
		function(text)
			local ch = driverNoteChar()
			if not ch then return end
			local plain = S(W.Plain(text)) or ""
			if plain:gsub("%s", "") == "" then
				ch.driverNote, st.noteWhy = nil, nil -- emptied: no note, nothing new is sent
			else
				local clean, why = DL.CleanNote(text)
				if clean then
					ch.driverNote, st.noteWhy = clean, nil -- kept; the next regular beacon carries it (no send now)
				else
					st.noteWhy = LW.noteWhy[why or "none"] or LW.noteWhy.other -- refused: the saved note stays
				end
			end
			W.Fire("SETTINGS", "driverNote")
		end, { max = DL.NOTE_MAX or 32, placeholder = LW.notePlaceholder })
	-- under the box: what everyone sees (always), and why a note was not saved or not sent (when so)
	local w = INNER - 28
	local pub = T.Para(r, "caption", "muted", w, "regular")
	local stat = T.Para(r, "caption", "red", w, "regular")
	local longest = W.Lf("Not saved: %s", LW.noteWhy.none)
	if #LW.noteFull > #longest then longest = LW.noteFull end
	local pubH = pub:SetPara(LW.noteSeen)
	local statH = stat:SetPara(longest)
	stat:SetText("")
	local extra = pubH + statH + 8
	grow(r, extra)
	f:ClearAllPoints()
	f:SetPoint("BOTTOMLEFT", r, "BOTTOMLEFT", 8, 12 + extra)
	stat:SetPoint("BOTTOMLEFT", r, "BOTTOMLEFT", 16, 10)
	pub:SetPoint("BOTTOMLEFT", r, "BOTTOMLEFT", 16, 10 + statH + 4)
	f.pub, f.stat = pub, stat
	local sync = f.Sync
	function f.Sync(self)
		sync(self)
		local txt = ""
		if st.noteWhy then
			txt = W.Lf("Not saved: %s", st.noteWhy)
		elseif DL.Full() then
			txt = LW.noteFull
		end
		stat:SetText(txt)
	end
	f:Sync()
	-- the block that says plainly what riders see, above the starter list row
	local sr
	sr, y = row(drive, y + extra, LW.seenName, LW.seenText, nil, nil, nil, { subSlack = 1.1 }) -- ~190 words: the wrap estimate runs one line short at 1366x768 and 1024x768
	return y
end

local function buildNotesSwitch(c, y)
	local LW = LISTWORDS
	return toggleRow(c, y, "showDriverNotes", LW.showName, LW.showDesc, LW.showTip,
		function() return db().showDriverNotes ~= false end,
		function(on)
			if on then set("showDriverNotes", nil) else set("showDriverNotes", false) end
			if type(UI.Refresh) == "function" then UI.Refresh(true) end
		end)
end

local function ridersWaitingRow(parent, y)
	return toggleRow(parent, y, "ridersWaiting", W.L["Tell me when riders are waiting"], "",
		W.L["When you are not driving and two or more riders are waiting where no driver is open, shows a gold dot on the minimap button and the Drive tab, and at most one note every 2 hours (twice a day), never in combat or in an instance. Off: no dot or note."], -- Tip
		function() return db().ridersWaiting ~= false end,
		function(on) set("ridersWaiting", on and true or false) end)
end

local function keyRow(parent, y)
	local r
	local tip = W.L["Press this key to click the big button, also with Wuber closed. Click Set, then press the key. Clear removes it."]
	-- (design 2) its two buttons sit under the words (a row has one control at its right)
	r, y = row(parent, y, W.L["Key for the big button"], W.L["None set"], tip, 82)
	local set = T.Pill(r, W.L["Set"], "dark", Mod.pillW(W.L["Set"], 84, 28), 28) -- wide enough for "Press..."
	set:SetPoint("BOTTOMLEFT", r, "BOTTOMLEFT", 16, 12)
	local clear = T.Pill(r, W.L["Clear"], "dark", Mod.pillW(W.L["Clear"], 66, 28), 28)
	clear:SetPoint("LEFT", set, "RIGHT", 8, 0)
	local cap = CreateFrame("Frame", nil, r)
	cap:SetAllPoints(r)
	cap:EnableKeyboard(false)
	-- Clear, hiding Settings and the start of a fight all end a capture the player walked away from
	local function cancelCapture()
		if not st.capturing then return end
		st.capturing = nil
		Try(cap, "EnableKeyboard", false)
		set:SetLabel(W.L["Set"])
	end
	st.cancelCapture = cancelCapture
	-- (#203) a press anywhere but on Set ends a capture the player walked away from: the keyboard goes back to the game
	pcall(cap.RegisterEvent, cap, "GLOBAL_MOUSE_DOWN")
	safeScript(cap, "OnEvent", function()
		if not st.capturing then return end
		local foci
		if type(GetMouseFoci) == "function" then
			local okf, list = pcall(GetMouseFoci)
			if okf and type(list) == "table" then foci = list end
		elseif type(GetMouseFocus) == "function" then
			local okf, one = pcall(GetMouseFocus)
			if okf and one then foci = { one } end
		end
		for _, fr in ipairs(foci or {}) do
			if fr == set then return end
		end
		cancelCapture()
	end)
	safeScript(cap, "OnHide", cancelCapture)
	safeScript(set, "OnClick", function()
		if inCombat() then UI.Toast(W.L["After the fight"], "warn") return end
		st.capturing = true
		set:SetLabel(W.L["Press..."])
		Try(cap, "EnableKeyboard", true)
		Try(cap, "SetPropagateKeyboardInput", false)
	end)
	safeScript(cap, "OnKeyDown", function(_, key)
		key = S(key)
		if not st.capturing or not key then return end
		if key == "LSHIFT" or key == "RSHIFT" or key == "LCTRL" or key == "RCTRL" or key == "LALT" or key == "RALT" then return end
		st.capturing = nil
		Try(cap, "EnableKeyboard", false)
		set:SetLabel(W.L["Set"])
		if key == "ESCAPE" then return end
		local mods = ""
		if call(IsAltKeyDown) == true then mods = mods .. "ALT-" end
		if call(IsControlKeyDown) == true then mods = mods .. "CTRL-" end
		if call(IsShiftKeyDown) == true then mods = mods .. "SHIFT-" end
		local d = DR()
		if type(d.SetKey) == "function" then call(d.SetKey, mods .. key) else btn().key = mods .. key end
		UI.Toast(W.Lf("The big button is on %s", mods .. key), "info")
		UI.UpdateSettings()
	end)
	-- the client turns keyboard input ON for a frame once OnKeyDown is set (and propagate is off), so the cover would eat every
	-- key: switch it off AFTER the script is set, and again whenever the row shows (only a capture takes keys)
	Try(cap, "EnableKeyboard", false)
	safeScript(cap, "OnShow", function() if not st.capturing then Try(cap, "EnableKeyboard", false) end end)
	safeScript(clear, "OnClick", function()
		cancelCapture()
		local d = DR()
		if type(d.SetKey) == "function" then call(d.SetKey, nil) else btn().key = nil end
		UI.UpdateSettings()
	end)
	T.Tip(set, W.L["Set a key"], W.L["Click, then press the key you want (Shift, Ctrl or Alt with it is fine). Esc cancels."])
	T.Tip(clear, W.L["Clear"], W.L["No key for the big button."])
	st.keyRow = r
	st.controls["drive.key"] = set
	return ridersWaitingRow(parent, y)
end

local function buildDriving(drive, dy)
	dy = section(drive, dy, W.L["Driving: inviting"])
	-- (2.3.2) off by default; turning it on asks first (DR.SetAutoPublic's warning),
	-- so the switch stays off until Yes, and Cancel leaves it off
	dy = toggleRow(drive, dy, "drive.autoPublic", W.L["Invite public chat riders"], W.L["Public chat channels you read, not whispers."],
		W.L["On: invites riders in the public chat channels you read (see Chat channels) who name your place. Wuber can misread chat, so it asks you once when you switch this on. Off: click a name to invite."],
		function() return dopts().autoPublic == true end,
		function(on, t)
			local d = DR()
			if not on or type(d.SetAutoPublic) ~= "function" then return setOpt("autoPublic", on) end
			-- the click's own slide to "on" is still running: SetOn(false) alone left the
			-- knob ticked and the track grey once the slide ended. Settle on the real value now, when
			-- the answer comes, and when the popup goes away without one (Escape, another popup).
			local function settle()
				local tg = st.controls["drive.autoPublic"] or t
				if not tg then return end
				local real = dopts().autoPublic == true
				T.Tween(tg, 0, 0, function() end) -- from == to ends a running slide
				tg:SetOn(real)
				UI.UpdateSettings()
			end
			local function watch(n)
				W.After(0.25, function()
					local find = rawget(_G, "StaticPopup_FindVisible")
					if n < 400 and type(find) == "function" and find(d.PUBLIC_POPUP) then return watch(n + 1) end
					settle()
				end)
			end
			if dopts().autoPublic ~= true then settle() end
			local res = call(d.SetAutoPublic, true, settle)
			if res == "asked" then watch(0) end
			-- (review #6) no popup to ask with: say so, as /wuber drive market does
			if res == nil then UI.Toast(W.L["Invite public chat riders: off (the warning can't be shown right now)."], "warn") end
		end)
	dy = buildNoteRows(drive, dy)
	dy = toggleRow(drive, dy, "starter", W.L["List me in Wuber's starter list"], W.L["Your name ships in the next Wuber release so new riders can find you."],
		W.L["On: your character's name may be written into the next Wuber release, as a driver new riders can ask. Off: it is left out of the next release; a release already out keeps it until the one after. New Wuber users start with a short list of drivers to ask. On: you can be on it (only your name; riders still see you only when you answer them yourself). Off: you are never put on it. Off also keeps you out of riders' \"Seen in the last 48 hours\" counts."],
		function()
			local ch = type(W.Char) == "function" and call(W.Char)
			return not (type(ch) == "table" and ch.starter == false)
		end, function(on)
			local ch = type(W.Char) == "function" and call(W.Char)
			if type(ch) ~= "table" then return end
			ch.starter = on and true or false
			W.Fire("SETTINGS", "starter")
			if type(W.SendBeacon) == "function" then call(W.SendBeacon) end
		end)
	local beforeStarterH = st.controls["starter"] and st.controls["starter"].row and (N(st.controls["starter"].row:GetHeight()) or 0) or 0
	if type(Mod.syncStarterNote) == "function" then Mod.syncStarterNote() end
	local afterStarterH = st.controls["starter"] and st.controls["starter"].row and (N(st.controls["starter"].row:GetHeight()) or 0) or 0
	dy = dy + (afterStarterH - beforeStarterH)
	-- (Group Finder, B1) off by default; its words are drafts kept in W.GroupFinder.DRAFT_WORDS
	if type(W.GroupFinder) == "table" and type(W.GroupFinder.DRAFT_WORDS) == "table" then
		local gw = W.GroupFinder.DRAFT_WORDS
		dy = toggleRow(drive, dy, "groupFinder", gw.settingName, gw.settingHint, gw.settingHint,
			function() return db().groupFinder == true end, function(on) set("groupFinder", on and true or false) end)
	end
	dy = sliderRow(drive, dy, "drive.maxGroup", W.L["Group size"], W.L["auto: 5, or 10 with a crew of 3+"],
		W.L["One rider at a time; the next after the last pays. Size includes your crew. Over 5, the game asks once for a raid."],
		{ min = 1, max = 40, step = 1, value = 2, live = false, labelW = 90,
			get = function()
				local o = dopts()
				if o.oneAtATime == true then return 1 end
				local v = N(o.maxGroup) or 0
				if v < 3 then return 2 end
				return math.min(40, math.floor(v))
			end,
			format = function(v)
				v = math.floor((N(v) or 2) + 0.5)
				if v <= 1 then return W.L["One at a time"] end
				if v == 2 then return W.L["Auto"] end
				return W.Lf("%d people", v)
			end,
			onChange = function(v)
				v = math.floor((N(v) or 2) + 0.5)
				if v <= 1 then
					setOpt("oneAtATime", true)
				elseif v == 2 then
					setOpt("oneAtATime", false)
					setOpt("maxGroup", 0)
				else
					setOpt("oneAtATime", false)
					setOpt("maxGroup", v)
				end
			end })
	dy = optToggle(drive, dy, "autoReply", W.L["Whisper back to public requests"], W.L["Advanced: one whisper, then they whisper you."],
		W.L["Whispers once to a clear public request for your place. Once an hour per person; never in combat, a raid, an instance or a ride."])
	st.notes = st.notes or {}
	dy, st.notes.autoReply = noteUnder(st.controls["drive.autoReply"], dy, NOTES.replyNote) -- (quick wins)
	-- (localisation) only on a translated client: an English client writes English anyway and has no such row
	if W.Locale.Active() then dy = optToggle(drive, dy, "writeEnglish", W.L["Write to other players in English"], W.L["Whispers and group lines Wuber writes for you go out in English, for realms with players of many languages."], "") end
	local function syncPortalRow()
		local sw = st.controls and st.controls["drive.answerPortals"]
		if not sw then return end
		local replyOn = dopts().autoReply ~= false
		local on = dopts().answerPortals ~= false
		if sw.on ~= on then sw:SetOn(on) end
		sw.disabled = not replyOn
		Try(sw, "EnableMouse", replyOn)
		local r = sw.row or sw:GetParent()
		if r then Try(r, "SetAlpha", replyOn and 1 or 0.4) end
	end
	dy = toggleRow(drive, dy, "drive.answerPortals", W.L["Also answer portal requests"], "",
		W.L["Treats someone asking a mage for a portal to your place like any summon request: the same whisper and the same invite. Needs Whisper back to public requests."],
		function() return dopts().answerPortals ~= false end,
		function(on)
			if dopts().autoReply == false then return end
			setOpt("answerPortals", on)
		end)
	syncPortalRow()
	if not st.portalSyncHooked then
		st.portalSyncHooked = true
		W.Listen("SETTINGS", function(key)
			if key == "drive.autoReply" then
				local ar = st.controls and st.controls["drive.autoReply"]
				if ar and ar.SetOn and ar.on ~= (dopts().autoReply ~= false) then ar:SetOn(dopts().autoReply ~= false, true) end
			end
			if key == "drive.autoReply" or key == "drive.answerPortals" then syncPortalRow() end
		end)
	end
	dy = toggleRow(drive, dy, "drive.skipLowOffers", W.L["Skip requests that offer less than my price"], "",
		W.L["Wuber does not invite or whisper someone in public chat or in a whisper who offers less than your price, like 70s when you ask 1g. A request with no price still counts."],
		function() return dopts().skipLowOffers ~= false end,
		function(on) setOpt("skipLowOffers", on) end)
	-- (accept lower price) the lowest price taken from someone who names their own; only with the skip switch off
	local function lowGet()
		local ch = W.Char and W.Char()
		local v = type(ch) == "table" and tonumber(ch.lowestPrice) or nil
		return (v and v > 0) and W.Money(v) or ""
	end
	dy = fieldRow(drive, dy, "drive.lowestPrice", W.L["Lowest price I accept"], W.L["Empty: off."],
		W.L["Someone in public chat or in a whisper who offers less than your price, but at least this, gets the ride for what they offered, and the whisper back names their price. Less than this is skipped. Needs Skip requests that offer less than my price off. Empty: off."],
		lowGet, function(t)
			t = S(t) or ""
			if t:gsub("%s", "") == "" then
				call(DR().SetLowestPrice, nil)
			else
				local copper = W.ParseMoney(t)
				if copper then call(DR().SetLowestPrice, copper) end
			end
			W.Fire("SETTINGS", "drive.lowestPrice")
		end, { max = 16, placeholder = "70s" })
	local function syncLowRow()
		local f = st.controls and st.controls["drive.lowestPrice"]
		if not f then return end
		local usable = dopts().skipLowOffers == false
		f.disabled = not usable
		if f.edit then
			Try(f.edit, "EnableMouse", usable)
			if not usable then Try(f.edit, "ClearFocus") end
		end
		local r = f:GetParent()
		if r then Try(r, "SetAlpha", usable and 1 or 0.4) end
	end
	syncLowRow()
	if not st.lowSyncHooked then
		st.lowSyncHooked = true
		W.Listen("SETTINGS", function(key)
			if key == "drive.skipLowOffers" or key == "drive.lowestPrice" then syncLowRow() end
		end)
	end
	-- (regulars, step 1) a lower price for a rider who has had enough rides from this driver; off until both numbers are set
	local function regGet(which)
		return function()
			local ch = W.Char and W.Char()
			local r = type(ch) == "table" and ch.regulars or nil
			local v = type(r) == "table" and tonumber(r[which]) or nil
			return v and tostring(v) or ""
		end
	end
	local function regPut(which)
		return function(t)
			t = S(t) or ""
			call(DR().SetRegularsPart, which, tonumber((t:gsub("%s", ""))))
			W.Fire("SETTINGS", "drive.regulars")
			local f = st.controls and st.controls[which == "after" and "drive.regularsAfter" or "drive.regularsOff"]
			if f and f.Sync then f:Sync() end
		end
	end
	local REG_TIP = W.L["Give a lower price to a rider who has already had enough rides from you. Set both numbers: how many rides they need (1 to 99) and how much off your price, in percent (1 to 50). Wuber counts the rides in your own earnings log, never goes under its lowest fare, and a lower price the rider typed and you accepted still wins. The rider gets no new line about it: the lower price simply appears in your normal price message. Empty: off."]
	dy = fieldRow(drive, dy, "drive.regularsAfter", W.L["Regulars: rides needed"], W.L["Empty: off."], REG_TIP,
		regGet("after"), regPut("after"), { max = 2, placeholder = "5" })
	dy = fieldRow(drive, dy, "drive.regularsOff", W.L["Regulars: percent off"], W.L["Empty: off."], REG_TIP,
		regGet("off"), regPut("off"), { max = 2, placeholder = "10" })
	dy = toggleRow(drive, dy, "drive.autoPause", W.L["Pause driving when I am away, in an instance or on a flight"], "",
		W.L["While you are away (AFK), inside a dungeon, raid, battleground or arena, or on a flight path, Wuber does not invite or whisper riders for you. It carries on by itself when you are back. Whether you are online as a driver is not changed."],
		function() return dopts().autoPause ~= false end,
		function(on) setOpt("autoPause", on) end)
	-- (2.5.1) power users with several Warlocks: off by default (Drive.Service's DR.CrewParked)
	dy = toggleRow(drive, dy, "drive.clickersOffline", W.L["Keep driving with clickers offline"], "",
		W.L["For power users: stay open and take riders while your clickers are logged out. Log them in when a rider is waiting; nothing is summoned until enough of them can click."],
		function() return dopts().clickersOffline == true end,
		function(on) setOpt("clickersOffline", on) end)
	-- (2.6.2) "Open with my crew on call": off by default, needs at least 2 saved Crew members
	local function hasTwoSavedCrew()
		local dr = DR()
		if type(dr) ~= "table" or type(dr.Crew) ~= "function" then return false end
		local n = 0
		for _, m in ipairs(dr.Crew()) do
			if not m.me then n = n + 1 end
		end
		return n >= ((dr.CREW_NEED or 3) - 1)
	end
	local onCallLabel = W.L["Open with my crew on call"]
	local onCallTip = W.L["For when your clickers are friends nearby. Riders see you as busy until two clickers are in your group."]
	local onCallNeedTip = W.L["Save two crew members in Crew first."]
	local onCallRow
	local function syncCrewOnCallRow()
		local sw = st.controls and st.controls["drive.crewOnCall"]
		if not sw then return end
		local okCrew = hasTwoSavedCrew()
		local on = dopts().crewOnCall == true
		if sw.on ~= on then sw:SetOn(on) end
		sw.disabled = not okCrew
		Try(sw, "EnableMouse", okCrew)
		local r = sw.row or sw:GetParent()
		if r then Try(r, "SetAlpha", okCrew and 1 or 0.4) end
	end
	dy, onCallRow = toggleRow(drive, dy, "drive.crewOnCall", onCallLabel, "", onCallTip,
		function() return dopts().crewOnCall == true end,
		function(on)
			if not hasTwoSavedCrew() then return end
			setOpt("crewOnCall", on)
		end)
	local onCallTipFn = function() return hasTwoSavedCrew() and onCallTip or onCallNeedTip end
	T.Tip(onCallRow, onCallLabel, onCallTipFn)
	T.Tip(onCallRow and onCallRow.switch, onCallLabel, onCallTipFn)
	syncCrewOnCallRow()
	if not st.crewOnCallHooked then
		st.crewOnCallHooked = true
		W.Listen("DRIVE_CREW", syncCrewOnCallRow)
		W.Listen("SETTINGS", function(key)
			if key == "drive.crewOnCall" then syncCrewOnCallRow() end
		end)
	end
	local cr
	local watchTip = W.L["The public channels Wuber reads for riders. Usually: services, trade, lookingforgroup, world, general."]
	local adTip = W.L["Where your adverts go, in turn: the one posted to longest ago first. Usually services, trade, lookingforgroup."]
	cr, dy = row(drive, dy, W.L["Chat channels"], "", watchTip .. " " .. adTip, 164)
	local lbl1 = T.Text(cr, "caption", "muted", "LEFT", "medium")
	lbl1:SetWidth(INNER - 32)
	lbl1:SetText(W.L["Read these"])
	lbl1:SetPoint("BOTTOMLEFT", cr, "BOTTOMLEFT", 16, 102)
	local wfGet = function() return listText(dopts().watchChannels) end
	local wf = T.Field(cr, INNER - 16, 30, {
		max = 120, placeholder = "", size = "caption",
		get = wfGet, onCommit = function(t) setOpt("watchChannels", t) end,
	})
	wf:SetPoint("BOTTOMLEFT", cr, "BOTTOMLEFT", 8, 68)
	wf.edit:ClearAllPoints()
	wf.edit:SetPoint("TOPLEFT", wf, "TOPLEFT", 10, 0)
	wf.edit:SetPoint("BOTTOMRIGHT", wf, "BOTTOMRIGHT", -10, 0)
	T.Tip(wf.edit, W.L["Read these"], watchTip)
	wf.get = wfGet
	st.controls["drive.watchChannels"] = wf
	st.fields[#st.fields + 1] = wf
	local lbl2 = T.Text(cr, "caption", "muted", "LEFT", "medium")
	lbl2:SetWidth(INNER - 32)
	lbl2:SetText(W.L["Advertise in these"])
	lbl2:SetPoint("BOTTOMLEFT", cr, "BOTTOMLEFT", 16, 46)
	local afGet = function() return listText(dopts().adChannels) end
	local af = T.Field(cr, INNER - 16, 30, {
		max = 120, placeholder = "", size = "caption",
		get = afGet, onCommit = function(t) setOpt("adChannels", t) end,
	})
	af:SetPoint("BOTTOMLEFT", cr, "BOTTOMLEFT", 8, 12)
	af.edit:ClearAllPoints()
	af.edit:SetPoint("TOPLEFT", af, "TOPLEFT", 10, 0)
	af.edit:SetPoint("BOTTOMRIGHT", af, "BOTTOMRIGHT", -10, 0)
	T.Tip(af.edit, W.L["Advertise in these"], adTip)
	af.get = afGet
	st.controls["drive.adChannels"] = af
	st.fields[#st.fields + 1] = af
	dy = fieldRow(drive, dy, "drive.keywords", W.L["Request words"], W.L["A whisper with one of these is a request."],
		W.L["Words that make a whisper a request, separated by spaces: summon summons summ sum inv invite ride taxi."],
		function() return listText(dopts().keywords) end, function(t) setOpt("keywords", t) end)

	dy = section(drive, dy + 4, W.L["Driving: whispers and trades"])
	local wr
	wr, dy = row(drive, dy, W.L["How whispers leave"], W.L["Button: your click sends them."],
		W.L["Button: each whisper goes out when you click the big button (the safe way). Chat box: Wuber types it, you press Enter. Off: riders are told nothing."], 84)
	local seg = Mod.segmented(wr, {
		{ value = "auto", label = "Button", tip = W.L["Your big-button click sends each whisper (falls back to the chat box if your whispers do not go through)."] },
		{ value = "box", label = W.L["Chat box"], tip = W.L["Wuber puts each whisper in the chat box; Enter sends it."] },
		{ value = "off", label = W.L["Off"], tip = W.L["No whispers at all."] },
	}, "auto", function(v) setOpt("whisperMode", v) end, INNER - 28, 30)
	seg:SetPoint("BOTTOMLEFT", wr, "BOTTOMLEFT", 16, 12)
	st.controls["drive.whisperMode"] = seg
	dy = optToggle(drive, dy, "acceptUnder", W.L["Count a smaller payment as paid"], W.L["Off: they're asked for the rest."],
		W.L["Off: the big button never accepts less than your price; the rider is asked for the rest. On: any payment counts."])
	-- a crew window follows its captain's setting here, like "Show ride passphrase": a click there changes nothing
	local kr
	local kickNowTip = W.L["Your thank-you click also removes the rider."]
	local kickFullTip = W.L["Only when the group is full and another rider is waiting."]
	local kickOffTip = W.L["Riders stay until they leave."]
	local function kickMode()
		local ko = dopts()
		if ko.kickAfter == false then return "off" end
		return ko.kickNow == true and "now" or "full"
	end
	kr, dy = row(drive, dy, W.L["Remove riders after the thanks"], W.L["Shared with your crew."], kickFullTip .. " " .. W.L["Shared with your crew."], 84)
	local kseg = Mod.segmented(kr, {
		{ value = "now", label = W.L["At once"], tip = kickNowTip },
		{ value = "full", label = W.L["When full"], tip = kickFullTip },
		{ value = "off", label = W.L["Off"], tip = kickOffTip },
	}, kickMode(), function(v, self)
		if crewWindow() then
			if self then self:SetValue(kickMode()) end
			return
		end
		dopts().kickNow = (v == "now")
		setOpt("kickAfter", v ~= "off")
	end, INNER - 28, 30)
	kseg:SetPoint("BOTTOMLEFT", kr, "BOTTOMLEFT", 16, 12)
	kseg.row = kr
	st.controls["drive.kickAfter"] = kseg
	local lr
	local blkTip = W.L["A rider who was summoned, landed and left the group owing gold is blocked by themselves (Undo for 10 seconds)."]
	local tellTip = W.L["A blocked player who asks again gets one whisper saying why (at most once every ten minutes)."]
	local lo = dopts()
	local lv0 = lo.autoBlock ~= true and "off" or (lo.tellBlocked == true and "tell" or "quiet")
	lr, dy = row(drive, dy, W.L["Riders who leave without paying"], W.L["You get a toast with Undo."], blkTip .. " " .. tellTip, 84)
	local lseg = Mod.segmented(lr, {
		{ value = "tell", label = W.L["Block and tell them"], tip = blkTip .. " " .. tellTip },
		{ value = "quiet", label = W.L["Block quietly"], tip = blkTip },
		{ value = "off", label = W.L["Do nothing"], tip = W.L["Nothing happens: the rider stays unblocked and you only get a toast."] },
	}, lv0, function(v)
		if v == "tell" then
			setOpt("autoBlock", true)
			setOpt("tellBlocked", true)
		elseif v == "quiet" then
			setOpt("autoBlock", true)
			setOpt("tellBlocked", false)
		else
			setOpt("autoBlock", false)
		end
	end, INNER - 12, 30, { byLabel = true, pad = 6 })
	lseg:SetPoint("BOTTOMLEFT", lr, "BOTTOMLEFT", 6, 12)
	st.controls["drive.leavers"] = lseg

	if W.SCROLL_HOP_ON == true then
		dy = toggleRow(drive, dy, "drive.allowScrollHop", W.L["Allow Scroll of Liminal Passage hops"],
			W.L["Let Mages with Wuber book a resting scroll hop to you."], -- row desc (T.Para)
			W.L["Let Mages with Wuber book a resting scroll hop to you."], -- row tip
			function() return dopts().allowScrollHop == true end,
			function(on) setOpt("allowScrollHop", on) end)
		dy = fieldRow(drive, dy, "drive.scrollHopFee", W.L["Hop fee"],
			W.L["Gold asked by trade for a Scroll Hop or scroll arrival."], -- row desc (T.Para)
			W.L["Gold asked by trade for a Scroll Hop or scroll arrival."], -- row tip
			function()
				local v = (DR() and type(DR().Opt) == "function" and tonumber(DR().Opt("scrollHopFee"))) or tonumber(dopts().scrollHopFee) or 5000
				return W.Money(v)
			end,
			function(t)
				t = S(t) or ""
				if t:gsub("%s", "") == "" then
					setOpt("scrollHopFee", 5000)
				else
					local copper = W.ParseMoney(t)
					if copper then setOpt("scrollHopFee", copper) end
				end
				W.Fire("SETTINGS", "drive.scrollHopFee")
				local f = st.controls and st.controls["drive.scrollHopFee"]
				if f and f.Sync then f:Sync() end
			end, { max = 16, placeholder = "50s" })
	end
	dy = toggleRow(drive, dy, "drive.scrollProtection", W.L["Auto-block summon scroll abusers"],
		W.L["Only when a scroll cast is seen during a summon."], -- row desc (T.Para)
		W.L["Only when a scroll cast is seen during a summon."], -- row tip
		function() return dopts().scrollProtection ~= false end,
		function(on) setOpt("scrollProtection", on) end)

	dy = section(drive, dy + 4, W.L["Driving: summoning"])
	dy = sliderRow(drive, dy, "drive.lowShards", W.L["Warn me at this many shards"], W.L["0: never"],
		W.L["A warning when your Soul Shards drop to this many, and each one lower."],
		{ min = 0, max = 10, step = 1, value = 3, get = function() return N(dopts().lowShards) or 3 end,
			format = function(v) return v == 0 and W.L["never"] or W.Plural(math.floor(v), "%d shard", "%d shards") end,
			onChange = function(v) setOpt("lowShards", v) end })
	dy = fieldRow(drive, dy, "drive.ritual", W.L["Summoning spell name"], W.L["Advanced: only if the button won't cast."],
		W.L["The summoning spell's name as your game shows it, if the button can't find it (another language). Empty: found by itself."],
		function() return S(dopts().ritual) or "" end, function(t) setOpt("ritual", t) end, { placeholder = W.L["Found by itself"] })

	dy = section(drive, dy + 4, W.L["Driving: adverts"])
	dy = sliderRow(drive, dy, "drive.adEvery", W.L["Advert reminder"], W.L["0: never"],
		W.L["The Advertise button turns violet and rings after this many minutes (15 at least). It never posts by itself."],
		{ min = 0, max = 60, step = 5, value = 15, labelW = 100, get = function() return N(dopts().adEvery) or 15 end,
			format = function(v) return v == 0 and W.L["never"] or W.Lf("every %d min", math.floor(math.max(15, v))) end,
			onChange = function(v) if v > 0 and v < 15 then v = 15 end setOpt("adEvery", v) end })
	-- (line tester) "What would this line do?": a dry run. DR.WouldDo only reads; the line and the source are kept for this
	-- window only (st.lineTest), never saved, and nothing is sent.
	local LT_LABEL = { invite = W.L["Would invite"], lead = W.L["Would hold as a lead"], skip = W.L["Would skip"], ignore = W.L["Would ignore"] }
	local LT_TIP = W.L["Type or paste a chat line and choose where it came from. Wuber says what Auto mode would do with it, and why: invite, hold as a lead, skip or ignore. It follows your own settings, your price, Lowest price I accept and the pause. Nothing is sent, nobody is invited and nothing is saved."]
	st.lineTest = st.lineTest or { text = "", source = "public" }
	local lt = st.lineTest
	local lr
	lr, dy = row(drive, dy, W.L["What would this line do?"], W.L["Nothing is sent or saved."], LT_TIP, 178)
	local ltResult = T.Para(lr, "caption", "muted", INNER - 32, "regular")
	ltResult:SetPoint("BOTTOMLEFT", lr, "BOTTOMLEFT", 16, 12)
	local function ltShow()
		local d = DR()
		local line = S(lt.text) or ""
		local shown = ""
		local r = line:gsub("%s", "") ~= "" and type(d.WouldDo) == "function" and call(d.WouldDo, line, lt.source) or nil
		if type(r) == "table" then
			local what = LT_LABEL[r.action] or W.L["Would ignore"]
			if r.note then
				shown = W.Lf("%s: %s (%s).", what, tostring(r.reason or ""), tostring(r.note))
			else
				shown = W.Lf("%s: %s.", what, tostring(r.reason or ""))
			end
		end
		st.lineTestShown = shown -- (for tests)
		ltResult:SetPara(shown)
	end
	local ltField = T.Field(lr, INNER - 16, 30, {
		max = 200, placeholder = W.L["Paste a chat line"], size = "caption",
		get = function() return lt.text end,
		onCommit = function(text) lt.text = S(text) or "" ltShow() end,
	})
	ltField:SetPoint("BOTTOMLEFT", lr, "BOTTOMLEFT", 8, 48)
	ltField.edit:ClearAllPoints()
	ltField.edit:SetPoint("TOPLEFT", ltField, "TOPLEFT", 10, 0)
	ltField.edit:SetPoint("BOTTOMRIGHT", ltField, "BOTTOMRIGHT", -10, 0)
	T.Tip(ltField.edit, W.L["What would this line do?"], LT_TIP)
	ltField.get = function() return lt.text end
	st.controls["drive.lineTest"] = ltField
	st.fields[#st.fields + 1] = ltField
	local ltSeg = T.Segmented(lr, {
		{ value = "public", label = W.L["Public chat"], tip = W.L["The line was said in a public channel you read."] },
		{ value = "whisper", label = W.L["Whisper"], tip = W.L["The line was whispered to you."] },
	}, lt.source, function(v) lt.source = v == "whisper" and "whisper" or "public" ltShow() end, INNER - 28, 30)
	ltSeg:SetPoint("BOTTOMLEFT", lr, "BOTTOMLEFT", 16, 86)
	st.controls["drive.lineTestSource"] = ltSeg
	return dy
end

-- the big button and the alert character
local function buildDriving2(drive, dy)
	dy = section(drive, dy + 4, W.L["Driving: the big button"])
	dy = sliderRow(drive, dy, "drive.scale", W.L["Big button size"], W.L["Fit: sized for your window"],
		W.L["Makes the floating big button bigger or smaller. Fit window sizes it for small screens."],
		{ min = 0.5, max = 3, step = 0.1, value = 1, live = false,
			get = function() return N(call(DR().Scale)) or 1 end,
			format = function(v) return math.floor(v * 100 + 0.5) .. "%" end,
			onChange = function(v)
				local d = DR()
				if type(d.SetScale) == "function" then call(d.SetScale, v) else btn().scale, btn().sizeSet = v, true end
				btnChanged()
			end },
		{ key = "drive.fit", label = W.L["Fit"], width = 52,
			tip = W.L["Sizes the big button for your game window by itself (good for small screens)."],
			onClick = function()
				local d = DR()
				if type(d.SetScale) == "function" then call(d.SetScale, nil) else btn().sizeSet = false end
				btnChanged()
				UI.UpdateSettings()
			end })
	local lockRow
	dy, lockRow = toggleRow(drive, dy, "drive.locked", W.L["Lock the big button"], W.L["No moving it by accident."],
		W.L["Locked: shift-drag doesn't move the floating big button."],
		function() return btn().locked == true end, function(on) btn().locked = on btnChanged() end)
	local _, grew = attachSwitchButton(lockRow, "drive.resetPos", W.L["Reset place"], 90, W.L["Reset place"],
		W.L["Puts the floating big button back where it starts."], function()
			if inCombat() then UI.Toast(W.L["After the fight"], "warn") return end
			local was = btn().pos -- (decisions N) kept only in the Undo
			call(DR().ResetPosition)
			resetDone(was ~= nil and 1 or 0, function()
				btn().pos = was
				local B = DR().Button
				if type(B) == "table" then call(B.Place) end
				btnChanged()
			end, W.L["The big button is back in place"])
		end)
	dy = dy + grew -- (k4) the row grew when longer words wrapped beside the pill (else 0)
	local orow
	local showTip = W.L["Shows the floating big button (with the mini list under it) while the Wuber window is closed."]
	local keepTip = W.L["Keeps the big button on screen while you're closed and whether or not anyone is in your list."]
	local b0 = btn()
	local os0 = b0.shown == false and "wuber" or (b0.keepClosed == true and "always" or "waiting")
	orow, dy = row(drive, dy, W.L["Big button on screen"], "", showTip .. " " .. keepTip, 84)
	local oseg = Mod.segmented(orow, {
		{ value = "always", label = W.L["Always"], tip = showTip .. " " .. keepTip },
		{ value = "waiting", label = W.L["When riders wait"], tip = showTip },
		{ value = "wuber", label = W.L["Only in Wuber"], tip = W.L["Hidden when Wuber is closed."] },
	}, os0, function(v)
		local b = btn()
		if v == "always" then
			b.shown = true
			b.keepClosed = true
		elseif v == "waiting" then
			b.shown = true
			b.keepClosed = false
		else
			b.shown = false
		end
		btnChanged()
	end, INNER - 16, 30, { byLabel = true, pad = 3, stackIfTight = true })
	local oh = N(oseg:GetHeight()) or 30
	if oh > 30 then dy = dy + grow(orow, oh - 30) end
	oseg:SetPoint("BOTTOMLEFT", orow, "BOTTOMLEFT", 8, 12)
	st.controls["drive.onScreen"] = oseg

	dy = section(drive, dy + 4, W.L["Driving: more"])
	local bellY = dy
	local bellField, bellRow
	local BELL_TIP = W.L["A character you have logged in on another account: it flashes, beeps and shows a banner when one of your windows needs a click. Empty: off."]
	dy, bellField, bellRow = fieldRow(drive, dy, "drive.bell", W.L["Alert character"], W.L["A character on another account."],
		BELL_TIP,
		function()
			local db = W.db and W.db.drive
			return type(db) == "table" and type(db.bell) == "table" and S(db.bell.name) or ""
		end, function(t)
			local d = DR()
			if type(d.BellSet) == "function" then
				local ok, why = call(d.BellSet, t)
				if ok == false and why then UI.Toast(tostring(why), "warn") end
			end
			UI.UpdateSettings()
		end, { placeholder = W.L["Name-Realm (empty: off)"], max = 40 })
	st.bellY = bellY
	T.Tip(bellField.edit, W.L["Alert character"], function()
		if soundInBgOff() then
			return BELL_TIP .. "\n" .. W.L["Sound in Background is off in the game's sound settings, so the bell is silent while another window is in front"]
		end
		return BELL_TIP
	end)
	dy = dy + grow(bellRow, 36)
	bellField:ClearAllPoints()
	bellField:SetPoint("BOTTOMLEFT", bellRow, "BOTTOMLEFT", 8, 48)
	local bellTest = T.Pill(bellRow, W.L["Test"], "dark", Mod.pillW(W.L["Test"], 64, 28), 28)
	bellTest:SetPoint("BOTTOMLEFT", bellRow, "BOTTOMLEFT", 16, 12)
	bellTest.fill:SetColor("raised")
	bellTest:HookScript("OnLeave", function(self) self.fill:SetColor("raised") end)
	safeScript(bellTest, "OnClick", function()
		local ok, why = call(DR().BellTest)
		if ok and why == "here" then return end -- this is the alert character: the banner is the answer
		UI.Toast(ok and W.L["Test sent"] or (S(why) or W.L["No alert character set"]), ok and "info" or "warn")
	end)
	T.Tip(bellTest, W.L["Test"], W.L["Sends one test alert to your alert character: it should flash, beep and show a banner."])
	st.controls["drive.bellTest"] = bellTest
	local bellForget = T.Pill(bellRow, W.L["Forget"], "dark", Mod.pillW(W.L["Forget"], 74, 28), 28)
	bellForget:SetPoint("LEFT", bellTest, "RIGHT", 8, 0)
	bellForget.fill:SetColor("raised")
	bellForget:HookScript("OnLeave", function(self) self.fill:SetColor("raised") end)
	safeScript(bellForget, "OnClick", function()
		call(DR().BellForget)
		UI.Toast(W.L["Forgotten"], "info")
	end)
	T.Tip(bellForget, W.L["Forget"], W.L["On your alert character: forget which drivers it listens to (it learns again from the next hello)."])
	st.controls["drive.bellForget"] = bellForget
	dy = toggleRow(drive, dy, "drive.alertWindow", W.L["This is my alert window"], "",
		W.L["On: this window takes the first crew hello only from your own driver, so nobody else can make your alert ring. Turn it on in the window you keep for alerts."],
		function()
			local d = DR()
			if type(d.AlertWindow) == "function" then return call(d.AlertWindow) == true end
			local c = W.Char and W.Char()
			return type(c) == "table" and c.alertWindow == true
		end, function(on)
			local d = DR()
			if type(d.SetAlertWindow) == "function" then
				call(d.SetAlertWindow, on and true or false)
			else
				local c = W.Char and W.Char()
				if type(c) == "table" then c.alertWindow = on and true or false end
				W.Fire("SETTINGS", "alertWindow")
			end
		end)
	return dy
end

---------------------------------------------------------------------------
-- Round 8: the new rows. Riding: the flight master tip (5.11). This window: wide pages
-- and their reset (the Fold, section 2; UI.WindowWide / UI.Fold.Reset are UI.Fold's). Driving:
-- the fair split (5.5) and what riders want (5.3).
---------------------------------------------------------------------------

-- Round 25 (T2): "Login tips". UI.Tips (later module) owns the switch; without it the saved flag is set directly.
local function tipsOn()
	local m = W.Mod("UI.Tips")
	if type(m) == "table" and type(m.IsOn) == "function" then return m.IsOn() and true or false end
	return db().tipsOn ~= false
end

local function setTips(on)
	local m = W.Mod("UI.Tips")
	if type(m) == "table" and type(m.SetOn) == "function" then
		call(m.SetOn, on and true or false)
	else
		db().tipsOn = on and true or false
	end
end

local function buildRiding8(c, y)
	local tipsRow
	y, tipsRow = toggleRow(c, y, "tips", W.L["Login tips"], W.L["A short tip inside Wuber the next time you open it."],
		W.L["On: a small tip card shows when you open Wuber after login, each tip once. Off: none. Type /wuber tips for one now."],
		tipsOn, setTips)
	local _, grew = attachSwitchButton(tipsRow, "coach", W.L["Replay"], 64, W.L["Replay"],
		W.L["Shows the first-open tips again, from the first: how to find a driver, how paying works and where to sell summons."],
		function() if UI.ReplayCoach then UI.ReplayCoach() end end)
	y = y + grew -- (k4) as above
	y = toggleRow(c, y, "flightOffers", W.L["Flight offers"], W.L["A summon that beats flying: beside the flight map, on it, and while you fly."],
		W.L["Shows a faster summon at a flight master's map, and once mid-flight. Never in combat or during a ride. Off: no cards."],
		function()
			local d = db()
			return d.birdTip ~= false and d.flightOffers ~= false
		end, function(on)
			on = on and true or false
			if on then db().midFlight = nil end
			set("birdTip", on)
			set("flightOffers", on)
		end)
	-- (2.6.0) a favourite starts driving: one quiet toast with a Ride button (Net.Favourites, on by default)
	y = toggleRow(c, y, "favOnline", W.L["Favourite drivers online"], W.L["A note with a Ride button when a favourite starts driving."],
		W.L["Shows a small note with a Ride button when a driver you gave a heart starts driving. At most once per driver every 2 hours, never in combat or in an instance. Off: no note."],
		function() return db().favOnline ~= false end, function(on) set("favOnline", on and true or false) end)
	-- (2.6.0) the weekly recap card on the first login of each week (UI.Weekly, on by default)
	y = toggleRow(c, y, "weeklyRecap", W.L["Weekly recap"], W.L["A card with your last week, on your first login each Monday."],
		W.L["On your first login after Monday 00:00, shows a card with your last week: rides, time saved, top driver and medals, and for drivers summons, riders served and title progress. Never in combat or in an instance. Nothing is sent. Off: no card; Show my week on the Trips tab still works."],
		function() return db().weeklyRecap ~= false end, function(on) set("weeklyRecap", on and true or false) end)
	-- (2.6.3 05a) "For you" suggestions on Ride home (on by default; stays in Simple)
	y = toggleRow(c, y, "suggestions", W.L["Suggestions"], W.L["Suggest places you might want to go on Ride home."],
		W.L["Shows suggestions on Ride home: your Hearthstone city while on cooldown, zones with your quests, and where your guide or arrow is sending you. Nothing is sent. Off: no suggestions."],
		function() return db().suggestions ~= false end, function(on) set("suggestions", on and true or false) end)
	y = buildNotesSwitch(c, y)
	-- (Heard in chat, on by default when no Wuber driver is open) sellers heard in public chat, listed for a few minutes: never drivers
	y = toggleRow(c, y, "heardSellers", W.L["Show sellers heard in chat"], W.L["List players who offer a summon in public chat. They are not Wuber drivers."],
		W.L["Lists players who offer a summon in public chat you can already see, even if they don't use Wuber. They are not Wuber drivers and Wuber can't check them. Nothing about them is saved or sent. A row lasts 5 minutes. Off: nothing is listed."],
		function() return db().heardSellers == true end, function(on) set("heardSellers", on and true or false) end)
	y = Mod.eatsRow(c, y)
	-- (2.6.3, 263-D3) rider price limit for one-tap place booking: 1g..20g, default 10g
	local limitRow
	limitRow, y = row(c, y, W.L["Most I'll pay for a one-tap ride"], W.L["per summon"], W.L["Wuber only asks open drivers at or under this amount when you book a place. Drag to set from 1g to 20g."], "slider")
	local bookMax = T.Slider(limitRow, INNER - 28, {
		min = 1, max = 20, step = 1,
		value = math.max(1, math.min(20, math.floor((N(db().bookMaxGold) or 10) + 0.5))),
		format = function(v) return W.Money(math.floor((tonumber(v) or 10) + 0.5) * 10000) end,
		labelW = 100,
		onChange = function(v) set("bookMaxGold", math.max(1, math.min(20, math.floor((tonumber(v) or 10) + 0.5)))) end,
	})
	bookMax.holder:SetPoint("TOPLEFT", limitRow.below, "TOPLEFT", 0, 0)
	T.Tip(bookMax, W.L["Most I'll pay for a one-tap ride"], W.L["Drag to set the most you'll pay for a one-tap ride, from 1g to 20g."])
	st.controls.bookMaxGold = bookMax
	return y
end

-- (2.6.3 11c) Riding rows shown only in Advanced mode: "Share drivers with my guild and group" and "Show the Clickers board"
local function buildRidingAdv(c, y)
	-- (2.6.0, Net.GroupRoute, on by default) the hidden question to the guild and group
	y = toggleRow(c, y, "groupShare", W.L["Share drivers with my guild and group"], W.L["Hidden messages ask your guild and group which Wuber drivers they know. Nothing shows in chat."],
		W.L["Wuber sends your guild, and your group when strangers are in it, one small hidden message about every 10 minutes: a question about which Wuber drivers they know, or the names of drivers you heard yourself. Drivers who hear the question answer you by whisper. Names you hear this way show only once each driver answers. Nothing shows in chat, and nothing is sent in combat or in an instance. Off: nothing is sent or answered this way."], -- (the Row's Tip: the tooltip sizes itself)
		function() return db().groupShare ~= false end, function(on) set("groupShare", on and true or false) end)
	-- (2.5.0) the Clickers board (Net.Clickers, on by default): only when the feature is built
	if not (type(W.Clickers) == "table" and W.Clickers.Built()) then return y end
	return toggleRow(c, y, "clickersBoard", W.L["Show the Clickers board"], W.L["A tab of Warlocks who need people to click their portal."],
		W.L["Shows the Clickers tab: Warlocks who can't summon yet because they need people to click their portal. You can offer to click for one. They are not drivers you can book. Off: no tab, nothing is kept."],
		function() return db().clickersBoard ~= false end, function(on) set("clickersBoard", on and true or false) end)
end

-- (2.6.0) "Wuber Eats: on/off": Wuber Eats' saved switch (WuberDB.eatsOff, at once, no reload), only when Eats is built
-- (its code switch on: W.Eats is there). The switch goes through W.Eats.SetOn, which tells the Eats modules (EATS).
function Mod.eatsRow(parent, y)
	local Eats = W.Eats
	if not (type(Eats) == "table" and type(Eats.SetOn) == "function") then return y end
	st.eatsY = y
	y = toggleRow(parent, y, "eatsOff", W.L["Wuber Eats: on/off"], W.L["Mages deliver conjured water and food to you."], "",
		function() return db().eatsOff ~= true end, function(on) call(Eats.SetOn, on and true or false) end)
	if type(Eats.IsMage) == "function" and Eats.IsMage() then
		y = buttonRow(parent, y, "eatsMage", W.L["Deliver as a Mage"], nil, "", W.L["Show"], function()
			if not (type(Eats.IsOn) == "function" and Eats.IsOn()) then
				if type(UI.Toast) == "function" then UI.Toast(W.L["Wuber Eats is off (Settings)"], "info") end
				return
			end
			if type(Eats.OpenMage) == "function" then call(Eats.OpenMage) end
		end)
	end
	return y
end

-- (2.5.0, the languages) "Show Wuber in English": only on a client whose language Wuber shows to players, so an
-- English client (and one whose language Wuber has no file for) has no such row. It is there whether Wuber shows
-- that language or English right now: it is the way back too. Core/Locale.lua reads the setting at ADDON_LOADED.
local function languageRow(parent, y)
	if not (type(W.Locale.Offered) == "function" and W.Locale.Offered()) then return y end
	y = toggleRow(parent, y, "showEnglish", W.L["Show Wuber in English"], W.L["Wuber's own text in English instead of your game's language; a change takes effect after a /reload."], "",
		function() return db().showEnglish == true end, function(on) set("showEnglish", on and true or nil) end)
	return y
end

local function foldDB()
	local d = db()
	return type(d.fold) == "table" and d.fold or {}
end

local function buildWindow8(rest, y)
	local wr
	wr, y = row(rest, y, W.L["Wide pages"], W.L["Some pages open out to two panes."],
		W.L["Auto: pages that need room (the drivers, booking, trips, settings and the Drive screens) open wide when your game window has room. Always narrow: Wuber stays phone-sized. The button at the top of the window opens or closes a page too."], 84)
	local resetW = Mod.pillW(W.L["Reset"], 80, 30) -- (gauntlet #43) the label's room is the width less the height: 64 left 34, too little for "Reset" at a big window scale
	local seg = Mod.segmented(wr, {
		{ value = "auto", label = W.L["Auto"], tip = W.L["Open wide where it helps, when there is room."] },
		{ value = "narrow", label = W.L["Always narrow"], tip = W.L["Always phone-sized."] },
	}, foldDB().narrow and "narrow" or "auto", function(v)
		if type(UI.WindowWide) == "function" then
			call(UI.WindowWide, v == "auto")
		else
			local d = db()
			if type(d.fold) ~= "table" then d.fold = { v = 1, pages = {} } end
			d.fold.narrow = v == "narrow"
		end
		W.Fire("SETTINGS", "fold")
	end, INNER - 28 - resetW - 8, 30, { byLabel = true }) -- (#266) segments sized by their words: "Always narrow" is the longer one
	seg:SetPoint("BOTTOMLEFT", wr, "BOTTOMLEFT", 16, 12)
	st.controls.foldWide = seg
	local resetBtn = T.Pill(wr, W.L["Reset"], "dark", resetW, 30)
	resetBtn:SetPoint("LEFT", seg, "RIGHT", 8, 0)
	resetBtn.fill:SetColor("raised")
	resetBtn:HookScript("OnLeave", function(self) self.fill:SetColor("raised") end)
	safeScript(resetBtn, "OnClick", function()
		local F = UI.Fold
		-- (decisions N) what the reset forgets (each page's choice, Always narrow), kept only in the Undo
		local f0, n, pages = foldDB(), 0, {}
		local narrow = f0.narrow == true
		for k, v in pairs(type(f0.pages) == "table" and f0.pages or {}) do pages[k] = v n = n + 1 end
		if narrow then n = n + 1 end
		if type(F) == "table" and type(F.Reset) == "function" then call(F.Reset) end
		if st.controls.foldWide and st.controls.foldWide.SetValue then st.controls.foldWide:SetValue("auto", true) end
		resetDone(n, function()
			local f = foldDB()
			f.pages, f.narrow = pages, narrow
			if type(F) == "table" then call(F.Apply) end
			if st.controls.foldWide and st.controls.foldWide.SetValue then st.controls.foldWide:SetValue(narrow and "narrow" or "auto", true) end
			W.Fire("SETTINGS", "fold")
		end, W.L["Every page is back to Auto"])
	end)
	T.Tip(resetBtn, W.L["Reset"], W.L["Each page remembers whether you opened or closed it with the button at the top. This forgets them all: every page goes back to Auto."])
	st.controls.foldReset = resetBtn
	return y
end

local function buildDriving3(drive, dy)
	-- (round 13, I26) riders and notes
	dy = section(drive, dy + 4, W.L["Driving: riders and notes"])
	-- round 9 (the author): the ride passphrase is off unless the driver turns it on
	dy = toggleRow(drive, dy, "drive.showPass", W.L["Show ride passphrase"], W.L["Two words you and the rider both see."],
		W.L["On: you and a Wuber rider see the same two words, so you know it's the right person. Your crew follows the captain."],
		-- a crew window shows (and follows) its captain's setting; a click there changes nothing
		function() return passOn() end, function(on, t)
			if crewWindow() then
				-- back to the captain's value, retargeting the knob's slide the click started
				if t then t:SetOn(passOn(), true) end
				return
			end
			setOpt("showPass", on)
		end)
	local cmd = T.Text(drive, "caption", "muted", "LEFT", "regular")
	cmd:SetPoint("TOPLEFT", drive, "TOPLEFT", PAD + 4, -(dy + 10))
	cmd.topY = dy + 10
	st.driveCmd = cmd
	cmd:SetWidth(INNER - 8)
	cmd:SetText(W.L["Typed commands: /wuber drive help"])
	return dy + 32
end

local function newerVersion()
	return type(W.NewerVersion) == "function" and S(call(W.NewerVersion)) or nil
end

-- the footer under the window's section (UI.Settings.Panel's st.about)
local function aboutText()
	local v = newerVersion()
	if v then return W.Lf("Wuber %s · Wuber %s is out: see above.\n/wuber opens this app.", tostring(W.VERSION or ""), v) end
	return W.Lf("Wuber %s · summons on demand · no website, no server.\n/wuber opens this app.", tostring(W.VERSION or ""))
end

local function syncUpdates()
	if st.about then st.about:SetText(aboutText()) end
end

local function sync8()
	local c = st.controls or {}
	for _, key in ipairs({ "flightOffers", "tips", "ridersWaiting", "drive.showPass" }) do
		local t = c[key]
		if t and t.get then
			local on = t.get() and true or false
			if t.on ~= on then t:SetOn(on) end
		end
	end
	-- (round 9) a crew window's "Show ride passphrase" is greyed and says it follows the captain
	local member = crewWindow()
	for key, plain in pairs({ ["drive.showPass"] = W.L["Two words you and the rider both see."], ["drive.kickAfter"] = W.L["Shared with your crew."] }) do
		local sp = c[key]
		if sp then
			sp:SetAlpha(member and 0.4 or 1)
			if sp.row and sp.row.desc then
				sp.row.desc:SetText(member and W.L["Follows your captain's setting."] or plain)
			end
		end
	end
	local kseg = c["drive.kickAfter"]
	if kseg and kseg.SetValue then
		local ko = dopts()
		local kv = ko.kickAfter == false and "off" or (ko.kickNow == true and "now" or "full")
		if kseg.value ~= kv then kseg:SetValue(kv) end
	end
	local fw = c.foldWide
	if fw then
		local v = foldDB().narrow and "narrow" or "auto"
		if fw.value ~= v then fw:SetValue(v) end
	end
	if c.bookMaxGold and not c.bookMaxGold.pending then
		local v = math.max(1, math.min(20, math.floor((N(db().bookMaxGold) or 10) + 0.5)))
		if c.bookMaxGold.value ~= v then c.bookMaxGold:Set(v) end
	end
	syncUpdates()
end

-- (round 11) a newer version trusted while Settings is open: its lines say so at once
W.Listen("NEWER_VERSION", function() syncUpdates() end)

-- a fight starting ends a key capture (the keyboard is not ours to hold in combat)
W.On("PLAYER_REGEN_DISABLED", function() if st.cancelCapture then st.cancelCapture() end end)

-- internals other modules use (bound at load by later modules, or called late)
Mod.INNER = INNER
Mod.aboutText = aboutText
Mod.NOTES = NOTES
Mod.noteUnder = noteUnder
Mod.fitNoteUnderPara = fitNoteUnderPara
Mod.KEYWORDS = KEYWORDS
Mod.index = index
Mod.N = N
Mod.PAD = PAD
Mod.S = S
Mod.TOP_H = TOP_H
Mod.WIN_W = WIN_W
Mod.btn = btn
Mod.buildDriving = buildDriving
Mod.keyRow = keyRow
Mod.optToggle = optToggle
Mod.buildDriving2 = buildDriving2
Mod.buildDriving3 = buildDriving3
Mod.buildRiding8 = buildRiding8
Mod.buildRidingAdv = buildRidingAdv
Mod.buildWindow8 = buildWindow8
Mod.languageRow = languageRow
Mod.sync8 = sync8
Mod.buttonRow = buttonRow
Mod.call = call
Mod.db = db
Mod.dopts = dopts
Mod.hiddenCount = hiddenCount
Mod.inCombat = inCombat
Mod.isWarlock = isWarlock
Mod.row = row
Mod.grow = grow
Mod.headingText = headingText
Mod.runCheck = runCheck
Mod.resetDone, Mod.SENDING, Mod.sendingRow, Mod.thankRows = resetDone, SENDING, sendingRow, thankRows
Mod.safeScript = safeScript
Mod.section = section
Mod.set = set
Mod.st = st
Mod.tipsOn = tipsOn
Mod.toggleRow = toggleRow
Mod.fieldRow = fieldRow
local function themeRow(parent, y)
	local order = type(T.THEME_ORDER) == "table" and T.THEME_ORDER or { "classic" }
	local cols = #order <= 4 and math.max(1, #order) or 3
	local nRows = math.ceil(#order / cols)
	local gapT, btnH, rowGap = 6, 48, 6
	local belowH = nRows * btnH + math.max(0, nRows - 1) * rowGap + 6
	local tr
	tr, y = row(parent, y, W.L["Theme"], W.L["Look of the Wuber window."],
		W.L["Changes the colours of the Wuber window at once without /reload. Pre-baked bezel art, badges and the floating driver button keep their own look."], 54 + belowH)
	local themeCtl = { buttons = {}, byId = {}, value = T.ThemeId and T.ThemeId() or "classic" }
	local btnW = math.floor((INNER - 28 - gapT * math.max(0, cols - 1)) / cols)
	local function paintThemes()
		local cur = type(T.ThemeId) == "function" and T.ThemeId() or "classic"
		themeCtl.value = cur
		for _, tb in ipairs(themeCtl.buttons) do
			local on = tb.themeId == cur
			tb.selected = on
			tb.ring:SetShown(on)
			tb.bg:SetColor((on or tb.hover) and "hover" or "raised")
		end
	end
	themeCtl.Paint = paintThemes
	function themeCtl.SetValue(self, id)
		if type(T.SetTheme) == "function" then T.SetTheme(id) end
		paintThemes()
	end
	for i, tid in ipairs(order) do
		local th = type(T.THEMES) == "table" and T.THEMES[tid]
		if type(th) == "table" and type(th.c) == "table" then
			local colIdx = (i - 1) % cols
			local rowIdx = math.floor((i - 1) / cols)
			local tb = CreateFrame("Button", nil, tr.below)
			tb:SetSize(btnW, btnH)
			tb:SetPoint("TOPLEFT", tr.below, "TOPLEFT", colIdx * (btnW + gapT), -2 - rowIdx * (btnH + rowGap))
			tb:RegisterForClicks("LeftButtonUp")
			tb.themeId, tb.value = tid, tid
			tb.bg = T.Rounded(tb, "raised", 10, "BACKGROUND", 0)
			tb.ring = T.Outline(tb, "accent", 2)
			tb.ring:SetShown(false)
			tb.chosen = tb.ring
			-- Live preview swatch showing this theme's fixed surface, card, accent and gold colours.
			local sw = CreateFrame("Frame", nil, tb)
			sw:SetSize(btnW - 14, 18)
			sw:SetPoint("TOP", tb, "TOP", 0, -6)
			sw.bg = T.Line(sw, { th.c.black[1], th.c.black[2], th.c.black[3], 1 }, 1, "ARTWORK")
			sw.bg:SetAllPoints(sw)
			sw.card = T.Line(sw, { th.c.card[1], th.c.card[2], th.c.card[3], 1 }, 1, "OVERLAY")
			sw.card:SetSize(math.floor((btnW - 14) * 0.48), 10)
			sw.card:SetPoint("LEFT", sw, "LEFT", 4, 0)
			sw.accent = T.Circle(sw, 8, { th.c.accent[1], th.c.accent[2], th.c.accent[3], 1 }, "OVERLAY")
			sw.accent:SetPoint("RIGHT", sw, "RIGHT", -13, 0)
			sw.gold = T.Circle(sw, 8, { th.c.gold[1], th.c.gold[2], th.c.gold[3], 1 }, "OVERLAY")
			sw.gold:SetPoint("RIGHT", sw, "RIGHT", -3, 0)
			tb.swatch = sw
			tb.label = T.Text(tb, "caption", "white", "CENTER", "medium")
			tb.label:SetPoint("BOTTOM", tb, "BOTTOM", 0, 5)
			tb.label:SetWidth(btnW - 8)
			tb.label:SetText(th.name or tid)
			safeScript(tb, "OnEnter", function(self)
				self.hover = true
				self.bg:SetColor("hover")
			end)
			safeScript(tb, "OnLeave", function(self)
				self.hover = nil
				self.bg:SetColor(self.selected and "hover" or "raised")
			end)
			T.Press(tb, { fill = tb.bg })
			safeScript(tb, "OnClick", function(self)
				if type(T.SetTheme) == "function" then T.SetTheme(self.themeId) end
				paintThemes()
				if type(UI.UpdateSettings) == "function" then UI.UpdateSettings() end
			end)
			T.Tip(tb, th.name or tid, W.Lf("%s Applies at once without /reload. Pre-baked bezel art, badges and the floating driver button keep their own look.", th.desc or ""))
			themeCtl.buttons[#themeCtl.buttons + 1] = tb
			themeCtl.byId[tid] = tb
		end
	end
	paintThemes()
	st.controls.theme = themeCtl
	st.themeRow = tr
	return y
end

Mod.LISTWORDS = LISTWORDS -- (driver list C) the draft words, for tests
Mod.themeRow = themeRow
Mod.friendlyPlatesOn = friendlyPlatesOn
Mod.turnOnPlates = turnOnPlates
