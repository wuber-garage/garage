# Scoreboard

1 tries, 0 kept.

| When | File | Result | Driver KB/min (before, after) | Rider KB/min (before, after) | Idea | Why |
|---|---|---|---|---|---|---|
| 2026-12-10 02:36 UTC | Wuber/Drive/Places.lua | rejected | 25403, 13786 | 16070, 9350 | Stop `DR.Mentions` from allocating a `names` table and a `found` table for every entry in `PLACES` (~200 tables per call) by scanning `entry` directly from inde | suite part 23: 188 passed, 1 failed; untouched 189 passed, 0 failed |
