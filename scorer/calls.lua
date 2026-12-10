-- scorer/calls.lua: counts what Wuber asks of the game, in the fake game, without editing Wuber.
-- Run from the root of a Wuber tree:
--   lua5.1 <garage>/scorer/calls.lua --role driver|rider --minutes N --out FILE [--sites]
-- It loads the tree's own tools/perf-audit.lua (the memory goal's driver and rider sessions) with --own, so every call
-- from Wuber's code into a game function is counted (calls_total, calls_<method>), and adds three hooks at load time:
--   * the counting window: perf-audit's own acct.start / acct.stop (the simulated minutes, nothing before or after);
--   * addon messages: the fake game's World:sendAddon is wrapped; each message that a Wuber client sends inside the
--     window adds 1 to msgs_total and #prefix + #text to msg_bytes_total;
--   * with --sites: for every counted call, the Wuber function that made it (file:line where the function starts).
-- A patch point that is missing or found twice stops the run with an error: a changed perf-audit is never half-measured.
local passArgs, outpath, sites = {}, nil, false
do
	local i = 1
	while arg[i] do
		if arg[i] == "--out" then outpath = arg[i + 1] i = i + 1
		elseif arg[i] == "--sites" then sites = true
		else passArgs[#passArgs + 1] = arg[i] end
		i = i + 1
	end
end
assert(outpath, "calls.lua: --out FILE is required")

local fh = assert(io.open("tools/perf-audit.lua", "rb"))
local src = fh:read("*a")
fh:close()
local function patch(old, new)
	local i, j = src:find(old, 1, true)
	if not i or src:find(old, j + 1, true) then error("calls.lua: patch point not found exactly once: " .. old, 0) end
	src = src:sub(1, i - 1) .. new .. src:sub(j + 1)
end
patch("\tfunction acct.start()\n", "\tfunction acct.start()\n\t\tGARAGE_ON(true)\n")
patch("\tfunction acct.stop()\n", "\tfunction acct.stop()\n\t\tGARAGE_ON(false)\n")
patch("if was and name and acct.counting then calls[name] = calls[name] + 1 end",
	"if was and name and acct.counting then calls[name] = calls[name] + 1 if GARAGE_SITE then GARAGE_SITE(name) end end")

local on = false
local msgs, bytes = 0, 0
local msgSites, callSites = {}, {}
function GARAGE_ON(v) on = v end

local getinfo = debug.getinfo
local function wuberSite(from, skipNet)
	local first
	for lvl = from, from + 14 do
		local info = getinfo(lvl, "S")
		if not info then break end
		local s = info.source or ""
		local f = s:match("/(Wuber/.*)$")
		if f then
			local site = f .. ":" .. (info.linedefined or 0)
			if not skipNet or not f:find("^Wuber/Net/") then return site end
			first = first or site
		end
	end
	return first or "(not found)"
end
local function bump(t, site, name)
	local r = t[site]
	if not r then r = { n = 0, by = {} } t[site] = r end
	r.n = r.n + 1
	r.by[name] = (r.by[name] or 0) + 1
end
if sites then
	-- level 1 is this function, 2 the counting wrapper, 3 on up the addon code that made the call
	function GARAGE_SITE(name) bump(callSites, wuberSite(3, false), name) end
end

package.path = "tests/?.lua;" .. package.path
arg[0] = "tests/run.lua"
local H = require("harness")
local realSend = H.World.sendAddon
H.World.sendAddon = function(self, client, prefix, text, chatType, target)
	if on and client and client.W ~= nil then
		msgs = msgs + 1
		bytes = bytes + #tostring(prefix or "") + #tostring(text or "")
		if sites then bump(msgSites, wuberSite(2, true), tostring(prefix)) end
	end
	return realSend(self, client, prefix, text, chatType, target)
end

local chunk = assert(loadstring(src, "@tools/perf-audit.lua"))
arg = { [0] = "tools/perf-audit.lua" }
for _, a in ipairs(passArgs) do arg[#arg + 1] = a end
arg[#arg + 1] = "--own"
arg[#arg + 1] = "--out"
arg[#arg + 1] = outpath
chunk()

local lines = { "msgs_total=" .. msgs, "msg_bytes_total=" .. bytes }
local function dump(prefix, t)
	local keys = {}
	for k in pairs(t) do keys[#keys + 1] = k end
	table.sort(keys, function(a, b) if t[a].n ~= t[b].n then return t[a].n > t[b].n end return a < b end)
	for _, k in ipairs(keys) do
		local by = {}
		for name, n in pairs(t[k].by) do by[#by + 1] = { name, n } end
		table.sort(by, function(a, b) if a[2] ~= b[2] then return a[2] > b[2] end return a[1] < b[1] end)
		local parts = {}
		for i = 1, math.min(#by, 6) do parts[#parts + 1] = by[i][1] .. " " .. by[i][2] end
		lines[#lines + 1] = prefix .. k .. "=" .. t[k].n .. " | " .. table.concat(parts, ", ")
	end
end
if sites then
	dump("site ", callSites)
	dump("msgsite ", msgSites)
end
local f = assert(io.open(outpath, "ab"))
f:write(table.concat(lines, "\n"), "\n")
f:close()
