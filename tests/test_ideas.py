"""The ideas bank: near misses are kept, repaired, stacked and counted as a reject only when they end unkept."""
import json
import os

import pytest

from driver import ideas, loop
from scorer import ci

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILE = "Wuber/Drive/Places.lua"
OTHER = "Wuber/Theme/Tokens.lua"
UNTOUCHED = "local a = 0\n"
CHANGED = "local a = 1\n"
UNDER = {"driver_own": {"untouched": 1000, "variant": 995}}
CLEARS = {"driver_own": {"untouched": 1000, "variant": 900}}


def goals():
    with open(os.path.join(HERE, "goals.json"), encoding="utf-8") as fh:
        data = json.load(fh)
    data["goals"][0]["state"] = "ready"
    data.pop("wuber_release", None)  # the live pin's release would make the driver fetch Wuber through the fake git
    return data


# ---- what is banked

def test_the_kinds_of_near_miss():
    assert ideas.kind_of("suite part 23: 188 passed, 1 failed; untouched 189 passed, 0 failed", CLEARS) == "failed_tests"
    assert ideas.kind_of("suite part 25: what players see differs", CLEARS) == "failed_tests"
    assert ideas.kind_of("own tests differ: {'passed': 7}, untouched {'passed': 8}", {}) == "failed_tests"
    assert ideas.kind_of("no score lower by 1% and 200 KB a minute", UNDER) == "under_bar"
    assert ideas.kind_of("bad sessions 37 -> 32: not 20% fewer", {"bad_sessions": {"untouched": 37, "variant": 32}}) == "under_bar"
    assert ideas.kind_of("driver memory held at the end (KB) rose from 1 to 2", CLEARS) == "failed_guard"
    assert ideas.kind_of("out of date: the file changed", CLEARS) == "out_of_date"


def test_nothing_gained_or_anything_worse_is_not_banked():
    assert ideas.kind_of("no score lower", {"driver_own": {"untouched": 1000, "variant": 1000}}) is None
    mixed = {"a": {"untouched": 10, "variant": 9}, "b": {"untouched": 10, "variant": 11}}
    assert ideas.kind_of("calls_driver rose", mixed) is None
    assert ideas.kind_of("suite part 3: broken: the untouched part did not finish", CLEARS) != "failed_tests"


def test_gain_is_the_biggest_drop_in_percent():
    assert ideas.gain_pct({"a": {"untouched": 570572.5, "variant": 472236.5}, "b": {"untouched": 10, "variant": 10}}) == 17.2
    assert ideas.gain_pct({}) == 0.0
    assert "calls -10.0% (100 -> 90)" in ideas.gain_words({"calls": {"untouched": 100, "variant": 90}})


def test_the_table_is_sorted_by_gain_and_leaves_out_spent_tries():
    bank = {}
    for vid, s, status in (("a", UNDER, "open"), ("b", CLEARS, "open"), ("c", CLEARS, "spent")):
        e = ideas.make_entry({"id": vid, "file": FILE, "idea": "idea " + vid}, "memory", "under_bar", "why", s)
        e["status"] = status
        bank[vid] = e
    text = ideas.table(bank, "https://github.com/o/garage")
    rows = [l for l in text.splitlines() if l.startswith("| ") and "%" in l.split("|")[1]]
    assert [r.split("|")[8].strip().split("]")[0][1:] for r in rows] == ["b", "a"]
    assert "ideas/memory/b.md" in text
    assert ideas.entry_paths(bank["a"]) == ("ideas/memory/a.md", "ideas/memory/a.diff")
    assert "## Failing tests" in ideas.entry_md(bank["a"], "a.diff")


def test_a_diff_against_the_untouched_file():
    d = ideas.diff_text(FILE, UNTOUCHED, CHANGED)
    assert d.startswith("--- a/" + FILE) and "-local a = 0" in d and "+local a = 1" in d


# ---- choosing second chances

def entry(vid, kind, gain_scores, goal="memory", file=FILE, **kw):
    e = ideas.make_entry({"id": vid, "file": file, "idea": vid, "sha": "s" + vid}, goal, kind, "why", gain_scores)
    e.update(kw)
    return e


def test_failing_tests_go_first_the_named_one_before_all():
    bank = {e["id"]: e for e in (entry("big", "failed_tests", {"x": {"untouched": 100, "variant": 50}}),
                                 entry("rows", "failed_tests", CLEARS, priority=0),
                                 entry("u1", "under_bar", UNDER), entry("u2", "under_bar", UNDER))}
    work = ideas.candidates(bank)
    assert [(w, [m["id"] for m in ms]) for w, ms in work] == [
        ("regate", ["rows"]), ("regate", ["big"]), ("stack", ["u1", "u2"])]


def test_known_failures_mean_a_repair_and_only_two():
    e = entry("t", "failed_tests", CLEARS, failures=[{"test": "x", "line": "boom"}])
    assert ideas.candidates({"t": e})[0][0] == "repair"
    e["repairs"] = 2
    assert ideas.candidates({"t": e}) == []


def test_a_stack_never_mixes_goals_or_files_and_takes_at_most_three():
    bank = {e["id"]: e for e in (entry("a", "under_bar", UNDER), entry("b", "under_bar", UNDER, goal="calls-and-messages"),
                                 entry("c", "under_bar", UNDER, file=OTHER))}
    assert ideas.candidates(bank) == []
    for n in range(5):
        bank["m%d" % n] = entry("m%d" % n, "under_bar", {"x": {"untouched": 100, "variant": 99 - n}})
    (what, members), = ideas.candidates(bank)
    assert what == "stack" and [m["id"] for m in members] == ["m4", "m3", "m2"]


def test_an_idea_whose_file_changed_is_stale():
    bank = {"a": entry("a", "under_bar", UNDER, base_hash="old")}
    assert ideas.stale_ones(bank, lambda g, f: "new") == [bank["a"]]
    assert ideas.candidates(bank, lambda g, f: "new") == []


# ---- a whole round against a fake GitHub

@pytest.fixture(autouse=True)
def answers_in_order(monkeypatch):
    monkeypatch.setattr(loop, "as_completed", list)


REPAIR_REPLY = "IDEA: fix the cache\nFILE: %s\n<<<<<<< OLD\nlocal a = 1\n=======\nlocal a = 2\n>>>>>>> NEW\n" % FILE
STACK_REPLY = "IDEA: both savings\nFILE: %s\n<<<<<<< OLD\nlocal a = 0\n=======\nlocal a = 3\n>>>>>>> NEW\n" % FILE


class Garage:
    """plan: what each new idea does at the variant stage (None, 'under' or 'clears'); suite: id -> keep or failures."""

    def __init__(self, tmp_path, plan, suite=None, reply=REPAIR_REPLY, files=(FILE, OTHER), **cfg):
        self.repo = tmp_path / "repo"
        (self.repo / "scorer").mkdir(parents=True)
        data = goals()
        data["goals"][0]["files"] = [{"path": p} for p in files]
        (self.repo / "goals.json").write_text(json.dumps(data), encoding="utf-8")
        org = tmp_path / "org.txt"
        org.write_text("some-org")
        self.keepers = tmp_path / "keepers"
        self.keepers.mkdir()
        (self.keepers / "README.md").write_text("| When | Goal | File | Gain | Garage commit |\n|---|---|---|---|---|\n")
        self.cfg = dict({"org_file": str(org), "pause_flags": [str(tmp_path / "pause.flag")],
                         "state_dir": str(tmp_path / "state"), "source_tree": str(tmp_path), "agents": [],
                         "wait_for_wuber_ci": False, "batch": 2, "keepers_dir": str(self.keepers)}, **cfg)
        self.plan, self.suite = list(plan), dict(suite or {})
        self.pushed, self.prompts, self.written, self.reply = [], [], 0, reply
        self.published, self.what = {}, {}
        d = self.d = loop.Driver(self.cfg, repo=str(self.repo), run=lambda cmd, **kw: (0, "", ""),
                                 sleep=lambda s: None, log=lambda m: None)
        d.git = lambda *a, **k: "main"
        d.make_prompt = lambda entry, state, *rest: ("prompt", UNTOUCHED)
        d.ask_agent = self.ask
        d.make_variant = self.make_variant
        d.commit_files = lambda files, parent, message: "sha-" + message.split()[-1]
        d.push = lambda org, refspec: self.pushed.append(refspec.split("refs/heads/")[1])
        d.wait_for_score = self.score
        d.scrub = lambda files: True
        d.ensure_base = lambda *a: ("key", {})
        d.base_key = lambda *a, **k: "key"
        d.untouched_text = lambda rel: UNTOUCHED
        d.variant_text = lambda sha, rel: CHANGED
        d.page_text = lambda goal: "PAGE"
        real_publish = d.publish

        def publish(org, state, message, winner=None, visible=False):
            self.published.update(state.get("bank_files") or {})
            return real_publish(org, state, message, winner, visible)

        d.publish = publish

    def ask(self, prompt):
        self.prompts.append(prompt)
        return self.reply

    def make_variant(self, goal, entry, state, source, reply, number):
        self.written += 1
        item = {"id": "v%d" % self.written, "goal": goal["id"], "file": entry["path"], "idea": "idea %d" % self.written,
                "sha": "", "added": 0, "why": "", "base_hash": ideas.text_hash(UNTOUCHED),
                "diff": ideas.diff_text(FILE, UNTOUCHED, CHANGED)}
        self.what = dict(getattr(self, "what", {}), **{item["id"]: self.plan.pop(0) if self.plan else None})
        return item, CHANGED

    def score(self, org, branch, sha, name):
        kind = branch.split("/")[0]
        got = {"id": name, "sha": sha, "complete": True, "keep": False, "why": "no score lower", "scores": {}}
        if kind == "suite":
            res = self.suite.get(name, "keep")
            if res == "keep":
                got.update(keep=True, why="lower", scores=CLEARS)
            else:
                got.update(why="suite part 3: 1 passed, 1 failed; untouched 2 passed, 0 failed", scores=CLEARS,
                           failures=res)
            return got
        what = self.what.get(name, "clears")  # a second chance clears the bar unless planned otherwise
        if what == "under":
            got.update(why="no score lower by 1% and 200 KB a minute", scores=UNDER)
        elif what == "clears":
            got.update(improved=True, why="lower", scores=CLEARS)
        return got


FAIL = [{"test": "places keep their order", "line": "expected 3, got 4"}]


def test_near_misses_are_banked_and_not_yet_rejects(tmp_path):
    g = Garage(tmp_path, ["under", "clears"], suite={"v2": FAIL})
    g.d.one_try()
    s = g.d.load_state()
    assert set(s["bank"]) == {"v1", "v2"}
    assert s["bank"]["v1"]["kind"] == "under_bar" and s["bank"]["v2"]["kind"] == "failed_tests"
    assert s["bank"]["v2"]["failures"][0]["test"] == "places keep their order"
    assert (s["tries"], s["rejects_in_a_row"]) == (2, 0)
    assert "ideas/memory/v2.diff" in g.published and "+local a = 1" in g.published["ideas/memory/v2.diff"]
    assert s["bank_files"] == {}  # pushed with the scoreboard
    assert "v2" in (g.keepers / "IDEAS.md").read_text()


def test_a_repair_that_passes_is_a_keeper(tmp_path):
    g = Garage(tmp_path, ["clears"], suite={"v1": FAIL}, files=(FILE,))
    g.d.one_try()
    assert g.d.one_try() == "keep"
    s = g.d.load_state()
    assert "places keep their order" in g.prompts[-1] and "expected 3, got 4" in g.prompts[-1]
    assert "Never edit, skip or weaken a test" in g.prompts[-1]
    assert s["bank"]["v1"]["status"] == "kept" and s["bank"]["v1-r1"]["status"] == "spent"
    assert ("v1-r1", "keep") in [(h["id"], h["result"]) for h in s["history"]]
    assert s["kept"] == 1 and s["tries"] == 1  # the repair is not a new try
    assert "repair of banked idea v1" in (g.keepers / "README.md").read_text()
    assert ideas.stats(s["bank"])["repairs_passed"] == 1


def test_two_failed_repairs_end_it_and_only_then_it_counts(tmp_path):
    g = Garage(tmp_path, ["clears"], suite={"v1": FAIL, "v1-r1": FAIL, "v1-r2": FAIL}, files=(FILE,))
    g.d.one_try()
    assert g.d.load_state()["rejects_in_a_row"] == 0  # banked, not a reject yet
    g.d.one_try()
    s = g.d.load_state()
    assert s["bank"]["v1"]["status"] == "open" and s["bank"]["v1"]["repairs"] == 1 and s["rejects_in_a_row"] == 0
    g.reply = REPAIR_REPLY.replace("local a = 2", "local a = 5")
    g.d.one_try()
    s = g.d.load_state()
    assert s["bank"]["v1"]["status"] == "unkept" and s["rejects_in_a_row"] == 1 and s["tries"] == 1
    assert ideas.stats(s["bank"])["repairs_tried"] == 2


def two_under_on_one_file(tmp_path):
    g = Garage(tmp_path, ["under", "under"], reply=STACK_REPLY, files=(FILE,))
    g.d.one_try()
    g.d.one_try()  # one idea under the bar waits alone: the next try is a new idea
    s = g.d.load_state()
    assert sorted(s["bank"]) == ["v1", "v2"] and s["rejects_in_a_row"] == 0
    return g


def test_ideas_under_the_bar_on_one_file_are_stacked(tmp_path):
    g = two_under_on_one_file(tmp_path)
    assert g.d.one_try() == "keep"
    s = g.d.load_state()
    stack = next(e for e in s["bank"].values() if e["origin"] == "stack")
    assert stack["members"] == ["v1", "v2"] and stack["status"] == "kept"
    assert s["bank"]["v1"]["status"] == s["bank"]["v2"]["status"] == "kept"
    assert "idea 1" in g.prompts[-1] and "idea 2" in g.prompts[-1] and "The untouched file" in g.prompts[-1]


def test_a_stack_that_fails_counts_each_of_its_ideas(tmp_path):
    g = two_under_on_one_file(tmp_path)
    g.d.wait_for_score = lambda org, branch, sha, name: {
        "id": name, "sha": sha, "complete": True, "keep": False, "why": "no score lower", "scores": {}}
    g.d.one_try()
    s = g.d.load_state()
    assert s["bank"]["v1"]["status"] == s["bank"]["v2"]["status"] == "unkept" and s["rejects_in_a_row"] == 2


def test_a_second_chance_for_an_older_goal_runs_and_counts_there(tmp_path):
    g = Garage(tmp_path, [])
    state = loop.fresh_state()
    state["goal"] = "calls-and-messages"
    e = entry("old", "failed_tests", CLEARS, failures=FAIL, base_hash=ideas.text_hash(UNTOUCHED))
    state["bank"] = {"old": e}
    g.d.save_state(state)
    data = goals()
    data["goals"][0]["state"] = "done"
    data["goals"][0]["files"] = [{"path": FILE}]
    (g.repo / "goals.json").write_text(json.dumps(data), encoding="utf-8")
    g.d.one_try()
    s = g.d.load_state()
    assert s["bank"]["old"]["status"] == "kept"
    assert s["past_goals"]["memory"]["kept"] == 1 and s["kept"] == 0


def test_retire_keeps_second_chances_of_a_done_goal(tmp_path):
    g = Garage(tmp_path, [])
    state = loop.fresh_state()
    item = {"id": "x-g", "goal": "memory", "file": FILE, "idea": "i", "bank_kind": "regate"}
    state["pending"] = {"phase": "measure", "goal": "memory", "items": [item], "bank": True}
    state["promising"] = [dict(item, id="y-g")]
    data = goals()
    data["goals"][0]["state"] = "done"
    g.d.retire_stale(data, state)
    assert state["pending"]["items"] == [item] and len(state["promising"]) == 1


def test_a_stale_idea_ends_and_counts(tmp_path):
    g = Garage(tmp_path, [])
    state = loop.fresh_state()
    state["bank"] = {"a": entry("a", "under_bar", UNDER, base_hash="old")}
    assert g.d.bank_round("o", goals(), state) is False
    assert state["bank"]["a"]["status"] == "stale" and state["rejects_in_a_row"] == 1


def test_when_the_day_is_used_waiting_changes_still_get_their_suite(tmp_path):
    g = Garage(tmp_path, ["clears", "clears"], tries_per_day=2, suite={"v1": FAIL})
    g.d.one_try()  # v1 and v2 clear the bar: v1 gets the suite (fails, banked), v2 waits
    s = g.d.load_state()
    s["bank_today"], s["bank_day"] = 99, __import__("time").strftime("%Y-%m-%d")  # no second chances today either
    g.d.save_state(s)
    assert [i["id"] for i in s["promising"]] in (["v2"], ["v1"])
    g.d.one_try()
    assert len([b for b in g.pushed if b.startswith("suite/")]) == 2
    with pytest.raises(loop.DayUsed):
        g.d.one_try()


def test_the_loop_waits_for_tomorrow_instead_of_stopping(tmp_path):
    g = Garage(tmp_path, [], tries_per_day=0)
    naps = []

    def nap(seconds):
        naps.append(seconds)
        raise loop.Paused("flag")

    g.d.nap = nap
    g.d.loop()
    assert naps and naps[0] >= 60 and g.d.load_state()["stopped"] is None


# ---- the gate names the failing tests

def test_failure_lines_are_read_from_a_run():
    out = "PASS  one\nFAIL  places keep their order\n      expected 3, got 4\n      at line 9\nPASS  two\n"
    assert ci.failure_lines(out) == [{"test": "places keep their order", "line": "expected 3, got 4 | at line 9"}]


def test_the_score_carries_the_failures():
    meta = {"id": "v", "file": FILE}
    s = ci.final_score(meta, {"ok": False, "why": "own tests differ", "failures": FAIL}, None, [], "abc", "variant")
    assert s["failures"] == FAIL
    nums = {"keep": True, "why": "lower", "scores": CLEARS}
    parts = [{"group": 1, "groups": 1, "parts": {"1": None, "2": "1 passed, 1 failed; untouched 2 passed, 0 failed"},
              "failures": {"2": FAIL}}]
    s = ci.final_score(meta, {"ok": True}, nums, parts, "abc", "suite")
    assert s["why"].startswith("suite part 2") and s["failures"][0]["test"] == FAIL[0]["test"]


def test_a_long_line_shows_where_it_differs():
    head = "x" * 300
    base = ("=== t\n" + head + " Texture=10\n").encode()
    mine = ("=== t\n" + head + " Texture=11\n").encode()
    (got,) = ci.transcript_diffs(base, mine)
    assert "Texture=11" in got["line"] and "Texture=10" in got["line"] and got["line"].startswith("line 2")


def test_a_repair_prompt_states_the_line_budget():
    words = ideas.budget_words(38, 40)
    assert "at most 40" in words and "adds 38 now" in words and "at most 2 more" in words
    assert words in ideas.repair_prompt("PAGE", FILE, "i", "w", FAIL, "diff", "text", words)


def test_a_test_that_fails_by_chance_does_not_reject():
    flaky = {"quick-check skips": "git state"}
    assert ci.chance_split({}, flaky, {}, {}) == ([], ["quick-check skips"])
    assert ci.chance_split(flaky, {}, {}, {}) == ([], ["quick-check skips"])
    assert ci.chance_split({}, {"rows fit": "e"}, {}, {"rows fit": "e"}) == (["rows fit"], [])
    assert ci.chance_split({}, {"x": "e"}, {"x": "e"}, {"x": "e"}) == ([], ["x"])  # fails untouched too


def test_transcript_differences_name_the_test():
    base = b"=== one\nsays hello\n=== two\nsays bye\n"
    mine = b"=== one\nsays hello\n=== two\nsays BYE\n"
    got = ci.transcript_diffs(base, mine)
    assert [g["test"] for g in got] == ["two"] and "BYE" in got[0]["line"]
