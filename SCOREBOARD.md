# Scoreboard

9 tries, 0 kept.

| When | File | Result | Driver KB/min (before, after) | Rider KB/min (before, after) | Idea | Why |
|---|---|---|---|---|---|---|
| 2026-12-10 03:26 UTC | Wuber/Theme/Tokens.lua | rejected | 25403, 25402 | 16070, 16069 | Replace the per-instance `SetTextColor` and `SetVertexColor` wrapper closures created in `T.Text` and `trackVertex` with two shared file-level functions that re | no score lower by 1% and 200 KB a minute |
| 2026-12-10 03:26 UTC | Wuber/Theme/Tokens.lua | rejected | 25403, 25404 | 16070, 16071 | Replace the five per-instance method wrapper closures allocated in `T.Text` with shared file-level functions that read the original methods from fields on the f | no score lower by 1% and 200 KB a minute |
| 2026-12-10 03:26 UTC | Wuber/Theme/Tokens.lua | rejected | 25403, 25403 | 16070, 16069 | Avoid temporary string concatenations (`cur .. " " .. word`) and redundant `gsub` calls in `measureAt`, `lineCount`, and `wraps` by computing raw unscaled text  | no score lower by 1% and 200 KB a minute |
| 2026-12-10 03:26 UTC | Wuber/Theme/Tokens.lua | rejected | 25403, 25403 | 16070, 15987 | Avoid allocating three temporary tables per call in `Box.leans` by inspecting `pcall` return values directly with `select`. | no score lower by 1% and 200 KB a minute |
| 2026-12-10 03:17 UTC | Wuber/Drive/Places.lua | rejected | 25403, 24915 | 16070, 15787 | Cache `DR.DestNames()` by `(dest, destWords)` with a 64-entry cap, eliminating 2 tables, 1 closure, and ~10–15 `bare()`/`DR.Norm()` string allocations on every  | suite part 16: 188 passed, 1 failed; untouched 189 passed, 0 failed |
| 2026-12-10 02:47 UTC | Wuber/Drive/Places.lua | rejected | 25403, 25292 | 16070, 15984 | Stop `DR.MultiStation` and `DR.StationList` from allocating a temporary `openStations()` table on every call by counting or collecting directly from `DR.Station | no score lower by 1% and 200 KB a minute |
| 2026-12-10 02:47 UTC | Wuber/Drive/Places.lua | promising | 25403, 24915 | 16070, 15787 | Cache `DR.DestNames()` by `(dest, destWords)` with a 64-entry cap, eliminating 2 tables, 1 closure, and ~10–15 `bare()`/`DR.Norm()` string allocations on every  | driver_own 25403 -> 24915 KB a minute; rider_own 16070 -> 15787 KB a minute |
| 2026-12-10 02:47 UTC | Wuber/Drive/Places.lua | rejected | 25403, 25363 | 16070, 16030 | Reuse a single bounded `MINE_KW` table in `DR.PublicWant` and avoid fallback `{}` tables when `DR.opts()` or `o.keywords` is absent, eliminating 1–3 table alloc | no score lower by 1% and 200 KB a minute |
| 2026-12-10 02:47 UTC | Wuber/Drive/Places.lua | rejected | 25403, 25377 | 16070, 16044 | Reuse a single bounded `PUB_WORDS` table and populate it during the first `norm:gmatch("%S+")` pass in `DR.PublicWant`, eliminating a per-chat-line `words` tabl | no score lower by 1% and 200 KB a minute |
| 2026-12-10 02:36 UTC | Wuber/Drive/Places.lua | rejected | 25403, 13786 | 16070, 9350 | Stop `DR.Mentions` from allocating a `names` table and a `found` table for every entry in `PLACES` (~200 tables per call) by scanning `entry` directly from inde | suite part 23: 188 passed, 1 failed; untouched 189 passed, 0 failed |
