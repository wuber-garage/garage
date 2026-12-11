-- scorer/words.lua: which Wuber file draws the words on each screen of the Lab's photo tour, in the fake game,
-- without editing Wuber. Goal 5 (ui-simple) uses it for the files list and for the coding agent's page; the score
-- itself is the tree's own tools/layout-check.lua --words (scorer/words.py).
-- Run from the root of a Wuber tree:
--   lua5.1 <garage>/scorer/words.lua [--config 1920x1080@1] --out FILE
-- It loads the tree's own layout engine (tests/layout/engine.lua) and tour (tests/layout/run.lua) exactly as
-- tools/layout-check.lua's child run does, and wraps two engine functions at load time:
--   * E.check (one call per screenshot): a new shot starts;
--   * E.countWords (the word rule's counter, called for every text that shows): the text's widget is read from the
--     caller's local "t" (debug.getlocal) and its creating file from the engine's own tag (H.state[obj].lcSrc,
--     "Trips.lua:211" or "Trips.lua:211(Widgets)": the first Wuber file outside Theme/ and FX/Effects).
-- Output, tab-separated, one line each:
--   SHOT <shot id/view> <words, the engine's own count>
--   TEXT <shot id/view> <file name> <line> <words> <text, plain, cut at 120>
--   BROKEN <why>   ERR <Lua error in the fake game>
--   DONE <shots>
-- A patch point that is missing stops the run with an error: a changed engine is never half-measured.
local outpath, cfgText = nil, "1920x1080@1"
do
	local i = 1
	while arg[i] do
		if arg[i] == "--out" then outpath = arg[i + 1] i = i + 1
		elseif arg[i] == "--config" then cfgText = arg[i + 1] i = i + 1
		else error("words.lua: unknown argument " .. tostring(arg[i]), 0) end
		i = i + 1
	end
end
assert(outpath, "words.lua: --out FILE is required")

local function parseConfig(s)
	local w, h, sc = tostring(s):match("^(%d+)x(%d+)@([%d.]+)$")
	if not w then error("words.lua: --config WxH@scale (" .. tostring(s) .. ")", 0) end
	w, h, sc = tonumber(w), tonumber(h), tonumber(sc)
	local ui = 1.0
	if w == 2662 and h == 2089 then ui = 0.7353 end -- (tools/layout-check.lua WINDOWS)
	return { w = w, h = h, ui = ui, scale = sc, id = s }
end

local root = "."
package.path = root .. "/tests/?.lua;" .. package.path
arg = { [0] = root .. "/tests/run.lua" }
local H = require("harness")
H.ADDONS.WuberLab = root .. "/lab/WuberLab"
local E = assert(loadfile(root .. "/tests/layout/engine.lua"))(H)
if type(E.check) ~= "function" or type(E.countWords) ~= "function" then
	error("words.lua: the layout engine has no E.check or E.countWords", 0)
end

local where = setmetatable({}, { __mode = "k" }) -- widget -> { full path of the file that made it, line }
local shots = {} -- one per E.check call: { n = the engine's count, texts = { {file, line, words, text} } }
local cur
local check, countWords = E.check, E.countWords
E.check = function(c, o)
	cur = { texts = {} }
	shots[#shots + 1] = cur
	local r = { check(c, o) }
	cur.n = r[3]
	cur = nil
	return unpack(r)
end
local getlocal = debug.getlocal
E.countWords = function(text)
	local n = countWords(text)
	if cur and n > 0 then
		local obj
		for i = 1, 250 do
			local name, v = getlocal(2, i)
			if not name then break end
			if name == "t" and type(v) == "table" and v.obj ~= nil and v.text == text then obj = v.obj end
		end
		local s = obj and H.state[obj]
		local src = s and s.lcSrc or (s and s.lcTag) or "?"
		local file, line = tostring(src):match("^([^:(]+):(%d+)")
		local full = obj and where[obj]
		if full then file, line = full[1], full[2] end
		cur.texts[#cur.texts + 1] = { file or tostring(src), line or "0", n, E.plain(text):gsub("[\t\r\n]+", " "):sub(1, 120) }
	end
	return n
end

-- the full path of the file that made each widget (the engine's tag keeps only the file name, and Wuber has two
-- Rows.lua and two Console.lua): the same rule as the engine's tagger, wrapped beneath it before run.lua installs it
local wuberDir = tostring(H.ADDONS.Wuber or "Wuber"):gsub("\\", "/")
local newWidget = H.newWidget
if type(newWidget) ~= "function" then error("words.lua: the harness has no H.newWidget", 0) end
H.newWidget = function(client, otype, name, parent, kind)
	local obj = newWidget(client, otype, name, parent, kind)
	for level = 2, 40 do
		local info = debug.getinfo(level, "Sl")
		if not info then break end
		local src = tostring(info.source or ""):gsub("\\", "/")
		local at = src:find(wuberDir, 1, true)
		if at then
			local f = src:sub(at + #wuberDir + 1)
			if not (f:find("Theme/", 1, true) or f:find("FX/Effects", 1, true)) then
				where[obj] = { "Wuber/" .. f, tostring(info.currentline) }
				break
			end
		end
	end
	return obj
end

local Run = assert(loadfile(root .. "/tests/layout/run.lua"))(H, E, root)
local ok, res = pcall(Run.config, parseConfig(cfgText), { scenes = false })
local out = {}
if not ok then
	out[#out + 1] = "BROKEN\t" .. tostring(res):gsub("[\r\n]+", " / ")
	res = { words = {}, broken = {}, errors = {}, shots = 0 }
end
-- res.words holds one row per shot whose check gave a count, in the order of the screenshots
local k = 0
for _, row in ipairs(res.words or {}) do
	repeat k = k + 1 until not shots[k] or shots[k].n ~= nil
	local sh = shots[k]
	out[#out + 1] = table.concat({ "SHOT", row.shot, tostring(row.n) }, "\t")
	if sh then
		if sh.n ~= row.n then out[#out + 1] = "BROKEN\tshot " .. row.shot .. ": counted " .. tostring(sh.n) .. ", the tour says " .. tostring(row.n) end
		for _, t in ipairs(sh.texts) do
			out[#out + 1] = table.concat({ "TEXT", row.shot, t[1], t[2], tostring(t[3]), t[4] }, "\t")
		end
	end
end
for _, e in ipairs(res.errors or {}) do out[#out + 1] = "ERR\t" .. tostring(e):gsub("[\r\n]+", " / ") end
for _, b in ipairs(res.broken or {}) do out[#out + 1] = "BROKEN\t" .. tostring(b):gsub("[\r\n]+", " / ") end
out[#out + 1] = "DONE\t" .. tostring(#(res.words or {}))
local fh = assert(io.open(outpath, "wb"))
fh:write(table.concat(out, "\n") .. "\n")
fh:close()
os.exit(0)
