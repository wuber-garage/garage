# garage

A new Wuber release re-tests everything saved and reopens used-up goals. With "wait_for_release" in the settings the loop waits for that release instead of ending when no goal is left.

A practice garage for [Wuber](https://github.com/WuberAddon/wuber) (a World of Warcraft addon, GPL-3.0).

A coding agent suggests one small change to one file of Wuber, for the goal being worked on (see below), and this
repository tests and scores it on GitHub's standard runners. Players must see no change at all (for the desync goal:
none except fewer broken rides).

- It never writes to Wuber. It reads Wuber at one pinned commit (see `goals.json`).
- Changes come in batches (4 by default), each for a different file, written by several agents at once
  ("parallel_agents" in the settings). Each is pushed as a branch `variant/<id>`. The workflow `score` runs the cheap
  checks and measures each side by side. The untouched file is measured once per Wuber commit (`base/<name>`) and
  reused.
- A change whose numbers do not win is rejected there. Only the best of those that win gets the whole test suite
  (`suite/<id>`); the others wait as "promising".
- A kept change is copied into `winners/`. It reaches Wuber only as an ordinary pull request that someone reviews.
- Results: [SCOREBOARD.md](SCOREBOARD.md).
- Ideas bank ([ideas/](ideas/)): a change that lowered its goal's score at all, or won its numbers but failed tests, is
  never thrown away. Each is saved as `ideas/<goal>/<id>.md` (idea, numbers, why it was not kept, failing tests and
  their lines) and `.diff` (against the untouched file). A change that failed tests gets up to 2 repair tries: the
  coding agent sees the failing tests and fixes the code (tests are never edited). Two or three changes under the bar
  on the same file of the same goal may be merged into one. Each second chance is scored and suite-gated exactly as a
  new idea. A banked change counts as a reject only when it ends unkept.

Goals, in order: memory (done); fewer game calls and messages (used up, `scorer/calls.py` and `scorer/calls.lua`);
desync: fewer rides that end badly when addon messages are lost, doubled, late or out of order, or a player reloads or
logs out mid-ride (running, `scorer/desync.py` and `scorer/desync.lua`: whole rides in Wuber's own fake game with a
seeded fault mix, scored by bad sessions per 1,000); one feature (skipped: the maintainer builds it in the release run);
UI proposals (`scorer/words.py` and `scorer/words.lua`: fewer words on every screen of Wuber Lab's photo tour, every
screen weighing the same, by Wuber's own word rule in `tools/layout-check.lua --words`; the whole layout check in every
window, size and language, the button and probe gates and the whole suite must stay clean). A goal that uses up its
trial (50 rejects in a row) is marked used up and the loop moves on to the next ready goal; it stops when none is left.

Goal 5 changes what players see, so its kept changes are PROPOSALS only: each gets a page in `proposals/` (the texts
before and after on every screen that changed) and a line in [PROPOSALS-UI.md](PROPOSALS-UI.md) for the maintainer's
batch look. Nothing reaches Wuber without that look.

Tests to update (goal 5, `scorer/moved.py`; off until the goal's `tests_to_update` block in `goals.json` says
`"on": true`). Wuber's tests check the exact English of many texts, so a shorter text fails some of them by design.
With the block on, a test that fails on the change and not on the untouched tree does not reject the change when the
gate can tie the failure to a text the change removed: the failure line quotes that text, or the test's own code
quotes it (whole, or a piece of three words or more), or it is a counter the block names that rose by no more than
the texts the change touched. Such tests are listed on the proposal's page ("Tests to update") and counted in
PROPOSALS-UI.md. Everything else rejects as before: a Lua error, any test of the button and probe gates (they stay
exact), a failure nothing ties to the old text, and more tests to update than the block allows. Banked ideas of the
goal that failed tests are gated once more under the new rule before they get their repairs.

Setting it up: [SETUP.md](SETUP.md).

## Which Wuber it tests against

`goals.json` names the commit (`wuber_commit`) and, once it has moved, the release (`wuber_release`). Between batches
the loop looks at Wuber's latest published release (read only). If that release is newer than the pin, the pin moves
to it; ordinary merges never move it, and it never moves backwards. Before any new try, every kept change and every
banked idea is then re-tested on the new version. What still works stays; the rest goes to `retired/` (kept changes)
or the "Retired" part of the ideas bank, with the reason. The old version's winners are moved to `before/`.
Nothing is deleted. Code: `driver/release.py`, `driver/retest.py`.
