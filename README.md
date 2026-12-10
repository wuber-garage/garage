# garage

A practice garage for [Wuber](https://github.com/WuberAddon/wuber) (a World of Warcraft addon, GPL-3.0).

A coding agent suggests one small change to one file so Wuber makes less garbage in memory. This repository tests and
scores it on GitHub's standard runners. Players must see no change at all.

- It never writes to Wuber. It reads Wuber at one pinned commit (see `goals.json`).
- A change is pushed as a branch `variant/<id>`. The workflow `score` runs the cheap checks, then measures the
  untouched file and the changed one, and only if the numbers win runs the whole test suite on both.
- A kept change is copied into `winners/`. It reaches Wuber only as an ordinary pull request that someone reviews.
- Results: [SCOREBOARD.md](SCOREBOARD.md).

Goals, in order: memory; fewer game calls and messages; lost or late messages; one feature; UI proposals.
Only the first can run today. The others wait for their tools.

Setting it up: [SETUP.md](SETUP.md).
