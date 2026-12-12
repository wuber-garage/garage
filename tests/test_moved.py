"""Tests to update (scorer/moved.py): a visible goal's change that shortens a text is not rejected by the tests that
only check the old wording; they are listed in the proposal. Real failures still reject."""
import json
import os

import pytest

from driver import ideas, loop, prompting
from scorer import ci, moved

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILE = "Wuber/UI/Driver/Earnings.lua"
OLD = ('local t = W.L["Best hours, last 7 days"]\n'
       'local chip = W.Lf("%s ride with you", nth)\n'
       'local hint = W.L["tap a square"]\n'
       'local tip = W.L["One note per rider. Only you and your own windows see it."]\n'
       'local line = W.L["Only you and your own windows see notes. Never the rider."]\n'
       'local sort = W.L["Free only"]\n')
NEW = ('local t = W.L["Best hours"]\n'
       'local chip = W.Lf("%s ride", nth)\n'
       'local tip = W.L["One note per rider. Only you and your own windows see it."]\n'
       'local line = W.L["Private: your windows only."]\n'
       'local sort = W.L["Free"]\n')
TEXTS = moved.change_texts(OLD, NEW)
BLOCK = {"on": True, "max_tests": 3, "exact": ["tests/buttons/"],
         "ratchets": [{"pattern": r"(\d+) keys are not covered, the ratchet says at most (\d+)", "what": "fit count"}]}
GOAL = {"id": "ui-simple", "kind": "visible", "tests_to_update": BLOCK,
        "gate_tests": {"kind": "files", "value": "probes2/b20_probe_gate_test,locale/locale_test"}}

TEST_FILE = '''-- shared setup
local T = require("tests.harness")
local CHIP = "2nd ride with you"
local function has(r, text) return #r:findText(text) > 0 end
local function chipRow(w)
	local r = row(w)
	eq(r.chip:GetText(), CHIP, "the chip's words")
	return r
end

-- the heatmap title
test("earnings: the title", function()
	eq(title(), "Best hours, last 7 days", "the heatmap title")
end)

-- (round 9) the row is 44 high while "2nd ride with you" fits beside the button
test("rows: the row keeps its height", function()
	eq(row.height, 44, "setup: 20 over the chip")
end)

test("rows: clicking Advertise sends one line", function()
	click("Advertise")
	eq(#sent, 1, "one line goes out")
end)

test("customers: the privacy line stays", function()
	ok(texts(a):find("Only you and your own windows", 1, true), "the privacy line stays")
	ok(texts(a):find("Free only", 1, true), "the chip")
end)
'''


def fail(line, name="some test"):
    return {"test": name, "line": line + " | stack traceback: | [C]: in function 'error' | tests/run.lua:190: in function 'eq'"}


def read(path):
    return TEST_FILE if path == "tests/x/rows_test.lua" else None


# ---- the switch

def test_only_a_visible_goal_with_the_block_on_lists_tests():
    assert moved.settings(GOAL) is BLOCK and moved.on(GOAL, "cheap") and moved.on(GOAL, "suite") and moved.most(GOAL) == 3
    assert moved.settings(dict(GOAL, tests_to_update=dict(BLOCK, on=False))) is None
    assert moved.settings(dict(GOAL, kind="invisible")) is None
    assert moved.settings({"id": "memory"}) is None and moved.most({"id": "memory"}) is None
    only_suite = dict(GOAL, tests_to_update=dict(BLOCK, stages=["suite"]))
    assert not moved.on(only_suite, "cheap") and moved.on(only_suite, "suite")
    assert moved.exact_paths(GOAL) == ["tests/buttons/", "tests/probes2/b20_probe_gate_test.lua", "tests/locale/locale_test.lua"]


def test_the_garage_ships_the_block_complete_and_its_patterns_work():
    with open(os.path.join(HERE, "goals.json"), encoding="utf-8") as fh:
        goals = json.load(fh)
    ui = next(g for g in goals["goals"] if g["id"] == "ui-simple")
    block = ui["tests_to_update"]
    assert block["on"] in (True, False) and set(block["stages"]) <= set(moved.STAGES) and block["max_tests"] >= 1
    assert all(p.startswith("tests/") for p in block["exact"])
    live = dict(ui, tests_to_update=dict(block, on=True))
    line = ("tests/locale/fit_slots_test.lua:630: 1810 keys are not covered, the ratchet says at most 1809: a new key "
            "outside the sweep")
    got = moved.for_goal(live, OLD, NEW, [fail(line, "text fit coverage")])
    assert [u["why"] for u in got[0]] == ["ratchet"] and got[1] == []
    assert "tests/buttons/google_b4_button_gate_test.lua" in moved.exact_paths(live)  # the gate tests stay exact
    # no other goal has the block: only the visible goal can list tests
    assert [g["id"] for g in goals["goals"] if "tests_to_update" in g] == ["ui-simple"]


# ---- the change's texts

def test_the_texts_a_change_removed_and_what_stands_in_for_them():
    assert TEXTS["gone"][0] == "Only you and your own windows see notes. Never the rider."  # the longest first
    assert set(TEXTS["gone"]) == {"Best hours, last 7 days", "%s ride with you", "tap a square", "Free only",
                                  "Only you and your own windows see notes. Never the rider."}
    assert TEXTS["now"]["Best hours, last 7 days"] == "Best hours" and TEXTS["now"]["%s ride with you"] == "%s ride"
    assert TEXTS["touched"] == 9


def test_a_removed_text_that_still_reads_inside_a_new_one_proves_nothing():
    t = moved.change_texts('x = W.L["Search by name"]\n', 'x = W.L["Search by name or place"]\ny = "a b"\n')
    assert t["gone"] == []


def test_a_text_is_found_as_shown_with_its_places_filled():
    pat = moved.text_pattern("%s ride with you")
    assert pat.search("expected 2nd ride with you, got 2nd ride") and not pat.search("a ride with yours")
    assert moved.text_pattern("|cffffd100%d|r open \\226\\128\\162 {n} online").search("3 open • 12 online")
    assert moved.text_pattern("%s") is None and moved.weight("%s to %s") == (1, 2)
    assert moved.weight("Best hours, last 7 days") == (5, 18)


# ---- one failing test

def test_a_failure_that_quotes_the_old_text_is_a_test_to_update():
    got = moved.explain(fail("tests/v24/rem_words_c_test.lua:148: the heatmap title: expected Best hours, last 7 days, "
                             "got Best hours", "v24 words c"), TEXTS)
    assert got["why"] == "quotes" and got["was"] == "Best hours, last 7 days" and got["now"] == "Best hours"
    assert (got["file"], got["at"]) == ("tests/v24/rem_words_c_test.lua", 148)
    assert got["says"].endswith("got Best hours") and "traceback" not in got["says"]
    assert moved.why_words(got) == 'its failure quotes the old text "Best hours, last 7 days" (now "Best hours")'
    got = moved.explain(fail("tests/r244/playtest_q4_test.lua:40: the nth ride: expected 2nd ride with you, got 2nd ride"), TEXTS)
    assert got["why"] == "quotes" and got["was"] == "%s ride with you"
    got = moved.explain(fail("tests/v24/rem_words_c_test.lua:149: its second line: expected tap a square, got "), TEXTS)
    assert got["why"] == "quotes" and moved.why_words(got).endswith("(now gone)")
    # raised in the shared harness: the test is the next file named
    got = moved.explain({"test": "t", "line": "tests/harness.lua:5729: no visible text Free only | stack traceback: | "
                         "tests/driverlist/b_ui_test.lua:151: in function <tests/driverlist/b_ui_test.lua:141>"}, TEXTS)
    assert got["why"] == "quotes" and got["file"] == "tests/driverlist/b_ui_test.lua" and got["at"] == 151


def test_a_test_whose_own_code_quotes_the_old_text_is_a_test_to_update():
    # its body quotes it
    got = moved.explain(fail("tests/x/rows_test.lua:13: the title is drawn: expected a, got b"), dict(TEXTS, gone=["Best hours, last 7 days"]), read)
    assert got["why"] == "built"
    # a layout check: the comment right above the test names the text
    got = moved.explain(fail("tests/x/rows_test.lua:18: setup: 20 over the chip: expected 20, got 22"), TEXTS, read)
    assert got["why"] == "built" and got["was"] == "%s ride with you"
    # a piece of the old text (text:find), of three words or more, although the tooltip still has those words
    got = moved.explain(fail("tests/x/rows_test.lua:27: the privacy line stays"), dict(TEXTS, gone=[TEXTS["gone"][0]]), read)
    assert got["why"] == "built" and got["was"].startswith("Only you and your own windows see notes")
    # its name quotes it
    got = moved.explain(fail("tests/gone_test.lua:3: nope", "a returning rider's row says '3rd ride with you'"), TEXTS, read)
    assert got["why"] == "built"


def test_a_real_failure_stays_a_failure():
    texts = dict(TEXTS, gone=["Best hours, last 7 days"])
    # nothing ties it to the old text: another test of the same file, whose shared setup quotes old texts it never uses
    assert moved.explain(fail("tests/x/rows_test.lua:23: one line goes out: expected 1, got 0"), texts, read) is None
    assert moved.explain(fail("tests/x/rows_test.lua:23: one line goes out: expected 1, got 0"), TEXTS, read) is None
    # a Lua error, also where the line quotes the old text
    assert moved.explain(fail("tests/x/rows_test.lua:13: attempt to index a nil value (Best hours, last 7 days)"), texts, read) is None
    assert moved.explain(fail("tests/x/rows_test.lua:13: no Lua errors: Earnings.lua:5: boom: expected 0, got 1"), texts, read) is None
    # the button and probe gates stay exact, whatever they quote
    quote = "control found: Best hours, last 7 days <Button>"
    assert moved.explain(fail("tests/buttons/google_b4_driver_probes_test.lua:63: " + quote), texts, read, ["tests/buttons/"]) is None
    assert moved.explain(fail("tests/buttons/lib.lua:373: 1 problem(s): " + quote), texts, read, ["tests/buttons/"]) is None
    assert moved.explain(fail("tests/v24/x_test.lua:63: " + quote), texts, read, ["tests/buttons/"])["why"] == "quotes"
    # no test file named, or the test file cannot be read
    assert moved.explain({"test": "t", "line": "(part 7) the part did not finish"}, texts, read) is None
    assert moved.explain(fail("tests/missing_test.lua:5: the title shows"), texts, read) is None
    # one short word proves nothing in a test's code, and two words only when the changed file lost them
    assert moved.explain(fail("tests/x/rows_test.lua:28: the chip"), dict(TEXTS, gone=["Free only"]), read)["why"] == "built"
    kept = moved.change_texts('a = W.L["Free only"]\nb = W.L["Turn Free only off."]\n', 'b = W.L["Turn Free only off."]\n')
    assert moved.explain(fail("tests/x/rows_test.lua:28: the chip"), dict(kept, gone=["Turn Free only off.", "last"]), read) is None


def test_shared_setup_counts_only_for_the_tests_that_use_it():
    # the test calls chipRow, but chipRow only names the constant CHIP: one step is followed, not two
    code = TEST_FILE + 'test("rows: the chip row is 44 high", function()\n\tlocal r = chipRow(w)\n\teq(r.height, 44, "44 high")\nend)\n'
    n = len(code.split("\n")) - 2
    texts = dict(TEXTS, gone=["%s ride with you"])
    assert moved.explain(fail("tests/x/rows_test.lua:%d: 44 high: expected 44, got 52" % n), texts, lambda p: code) is None
    direct = code.replace('eq(r.chip:GetText(), CHIP, "the chip\'s words")', 'eq(r.chip:GetText(), "2nd ride with you", "the chip\'s words")')
    assert moved.explain(fail("tests/x/rows_test.lua:%d: 44 high: expected 44, got 52" % n), texts, lambda p: direct)["why"] == "built"
    # a failure raised inside the helper itself: the helper is the code to look at
    at = fail("tests/x/rows_test.lua:7: the chip's words: expected a, got b")
    assert moved.explain(at, texts, lambda p: direct)["why"] == "built" and moved.explain(at, texts, lambda p: code) is None
    assert [b[0] for b in moved.shared_blocks(moved.test_code(TEST_FILE, 1)[1])] == ["", "T", "CHIP", "has", "chipRow"]


def test_a_ratchet_may_rise_by_the_texts_the_change_touched_and_no_more():
    rules_ = BLOCK["ratchets"]
    line = "tests/locale/fit_slots_test.lua:630: %d keys are not covered, the ratchet says at most 1809: a new key"
    few = moved.change_texts('x = W.L["tap a square now"]\n', 'x = W.L["tap a square"]\n')
    got = moved.explain(fail(line % 1811), few, None, (), rules_)
    assert got["why"] == "ratchet" and moved.why_words(got) == "fit count"
    assert moved.explain(fail(line % 1812), few, None, (), rules_) is None
    assert moved.explain(fail(line % 1809), few, None, (), rules_) is None
    assert moved.explain(fail(line % 1811), few, None, (), ()) is None  # no ratchet named: a real failure


def test_the_code_of_a_test_ends_where_the_next_one_starts():
    body, shared = moved.test_code(TEST_FILE, 13)
    assert body.startswith("-- the heatmap title\ntest(") and "2nd ride with you" not in body and 'CHIP = "2nd ride with you"' in shared
    body, _ = moved.test_code(TEST_FILE, 18)
    assert body.startswith("-- (round 9)") and "Advertise" not in body
    assert moved.test_code(TEST_FILE, 2) == ("", shared)


def test_the_count_reads_as_english():
    assert moved.count_words(1) == "1 test to update" and moved.count_words(3) == "3 tests to update"


def test_split_sorts_the_failures_and_merge_names_each_test_once():
    fails = [fail("tests/a_test.lua:1: expected tap a square, got ", "one"), fail("tests/a_test.lua:9: expected 1, got 2", "two")]
    update, real = moved.split(fails, TEXTS)
    assert [u["test"] for u in update] == ["one"] and real == [fails[1]]
    again = dict(update[0], why="built")
    assert moved.merge(update, [again, {"test": "three"}], None) == [update[0], {"test": "three"}]


# ---- the gate

def counts(passed, failed):
    return {"passed": passed, "failed": failed, "pending": 0, "skipped": 3}


def test_the_cheap_step_passes_only_when_every_new_failure_is_a_test_to_update():
    u = [{"test": "a"}, {"test": "b"}]
    assert ci.cheap_verdict(counts(10, 0), counts(8, 2), u, [], 3) is None
    assert ci.cheap_verdict(counts(10, 0), counts(8, 2), u, [{"test": "c"}], 3) == ""
    assert ci.cheap_verdict(counts(10, 0), counts(9, 1), [], [], 3) == ""
    assert "not only" in ci.cheap_verdict(counts(10, 0), counts(7, 3), u, [], 3)  # a failure the run did not name
    assert "not only" in ci.cheap_verdict(counts(10, 0), counts(8, 1), u, [], 3)  # a test went missing
    assert "at most 1" in ci.cheap_verdict(counts(10, 0), counts(8, 2), u, [], 1)


def tree(tmp_path, monkeypatch, goal_extra=None, variant_out=None, base_out="12 passed, 0 failed, 0 pending, 3 skipped\n"):
    """A runner's folder for ci.cheap(): goals.json, the change, both trees; Lua is faked."""
    goal = dict(GOAL, diff_rules={"max_added_lines_net_per_try": 40, "max_added_lines_net_per_file_per_run": 60,
                                  "banned_tokens_in_added_lines": [], "no_new_or_changed_player_text": False},
                files=[{"path": FILE, "own_tests": {"kind": "files", "value": "x/rows_test"}}], **(goal_extra or {}))
    (tmp_path / "goals.json").write_text(json.dumps({"goals": [goal]}), encoding="utf-8")
    for name, text in (("base", OLD), ("variant", NEW)):
        d = tmp_path / "work" / name / os.path.dirname(FILE)
        d.mkdir(parents=True)
        (tmp_path / "work" / name / FILE).write_text(text, encoding="utf-8")
        t = tmp_path / "work" / name / "tests" / "x"
        t.mkdir(parents=True)
        (t / "rows_test.lua").write_text(TEST_FILE, encoding="utf-8")
    (tmp_path / "variant").mkdir()
    (tmp_path / "variant" / "meta.json").write_text(json.dumps({"id": "v", "goal": "ui-simple", "file": FILE}))
    monkeypatch.chdir(tmp_path)

    def run(cmd, where, timeout_s=900, extra=None):
        if "tests/run.lua" in cmd:
            return (0, base_out) if where.endswith("base") else (1, variant_out)
        return 0, ""
    monkeypatch.setattr(ci, "run", run)
    return tmp_path


WORDING = ("FAIL  earnings: the title\n      tests/x/rows_test.lua:13: the heatmap title: expected Best hours, last 7 days, got Best hours\n"
           "      stack traceback:\n")
REAL = "FAIL  rows: clicking Advertise sends one line\n      tests/x/rows_test.lua:23: one line goes out: expected 1, got 0\n"


def test_cheap_lists_a_wording_test_and_goes_on_to_measure(tmp_path, monkeypatch):
    tree(tmp_path, monkeypatch, variant_out=WORDING + "11 passed, 1 failed, 0 pending, 3 skipped\n")
    ci.cheap()
    got = json.loads((tmp_path / "out" / "cheap.json").read_text())
    assert got["ok"] is True and got["why"].endswith("11 own tests pass; 1 test to update")
    (u,) = got["tests_to_update"]
    assert u["test"] == "earnings: the title" and u["why"] == "quotes" and u["file"] == "tests/x/rows_test.lua"


def test_cheap_still_rejects_a_real_failure_and_names_it_first(tmp_path, monkeypatch):
    tree(tmp_path, monkeypatch, variant_out=WORDING + REAL + "10 passed, 2 failed, 0 pending, 3 skipped\n")
    ci.cheap()
    got = json.loads((tmp_path / "out" / "cheap.json").read_text())
    assert got["ok"] is False and got["why"].startswith("own tests differ") and "tests_to_update" not in got
    assert [f["test"] for f in got["failures"]] == ["rows: clicking Advertise sends one line", "earnings: the title"]
    assert ideas.kind_of(got["why"], {}) == "failed_tests"


def test_cheap_rejects_as_before_while_the_switch_is_off(tmp_path, monkeypatch):
    tree(tmp_path, monkeypatch, {"tests_to_update": dict(BLOCK, on=False)},
         WORDING + "11 passed, 1 failed, 0 pending, 3 skipped\n")
    ci.cheap()
    got = json.loads((tmp_path / "out" / "cheap.json").read_text())
    assert got["ok"] is False and got["why"] == ("own tests differ: {'passed': 11, 'failed': 1, 'pending': 0, 'skipped': 3}, "
                                                 "untouched {'passed': 12, 'failed': 0, 'pending': 0, 'skipped': 3}")


def test_cheap_leaves_the_suite_only_setting_alone(tmp_path, monkeypatch):
    tree(tmp_path, monkeypatch, {"tests_to_update": dict(BLOCK, stages=["suite"])},
         WORDING + "11 passed, 1 failed, 0 pending, 3 skipped\n")
    ci.cheap()
    assert json.loads((tmp_path / "out" / "cheap.json").read_text())["ok"] is False


def part(passed, failed):
    return {"passed": passed, "failed": failed, "failed_names": []}


def test_a_suite_part_passes_only_when_every_test_the_change_breaks_checks_the_old_text():
    errors = {"title": "tests/x/rows_test.lua:13: the heatmap title: expected Best hours, last 7 days, got Best hours",
              "click": "tests/x/rows_test.lua:23: one line goes out: expected 1, got 0"}
    got = ci.part_update(GOAL, TEXTS, ["title"], errors, part(10, 0), part(9, 1), read)
    assert [u["test"] for u in got] == ["title"]
    assert ci.part_update(GOAL, TEXTS, ["click", "title"], errors, part(10, 0), part(8, 2), read) is None
    assert ci.part_update(GOAL, TEXTS, ["title"], errors, part(10, 0), part(8, 1), read) is None  # a test went missing
    assert ci.part_update(GOAL, TEXTS, [], errors, part(10, 0), part(9, 1), read) is None
    assert ci.part_update(GOAL, TEXTS, ["title"], errors, None, part(9, 1), read) is None


def results(folder, k, total, failed=()):
    """A part's results file as tests/run.lua writes it: T lines (0 = failed) and the E line."""
    out = folder / "tests" / "out"
    out.mkdir(parents=True, exist_ok=True)
    lines = ["T\t1\t0\t0\t0\t%s\t%s" % (name, err) for name, err in failed]
    lines.append("E\t0\t%d\t%d" % (10 - len(failed), len(failed)))
    (out / ("results.%d-of-%d.txt" % (k, total))).write_text("\n".join(lines) + "\n")


@pytest.mark.parametrize("broke, why, listed", [
    ([("title", "tests/x/rows_test.lua:13: the heatmap title: expected Best hours, last 7 days, got Best hours")], None, ["title"]),
    ([("title", "tests/x/rows_test.lua:13: the heatmap title: expected Best hours, last 7 days, got Best hours"),
      ("click", "tests/x/rows_test.lua:23: one line goes out: expected 1, got 0")],
     "8 passed, 2 failed; untouched 10 passed, 0 failed", None),
])
def test_the_suite_stage_lists_wording_tests_and_rejects_real_failures(tmp_path, monkeypatch, broke, why, listed):
    tree(tmp_path, monkeypatch)

    def run(cmd, where, timeout_s=900, extra=None):
        k, total = (int(x) for x in cmd[cmd.index("--shard") + 1].split("/"))
        results(tmp_path / where, k, total, broke if where.endswith("variant") and k == 1 else ())
        return 0, ""
    monkeypatch.setattr(ci, "run", run)
    ci.suite(1, 1)
    got = json.loads((tmp_path / "out" / "suite-1.json").read_text())
    assert got["parts"] == {"1": why, "2": None}
    if listed:
        assert [u["test"] for u in got["to_update"]["1"]] == listed and got["failures"] == {}
    else:
        assert got["to_update"] == {} and [f["test"] for f in got["failures"]["1"]] == ["click", "title"]


def test_the_suite_stage_rejects_as_before_while_the_switch_is_off(tmp_path, monkeypatch):
    tree(tmp_path, monkeypatch, {"tests_to_update": dict(BLOCK, on=False)})
    broke = [("title", "tests/x/rows_test.lua:13: the heatmap title: expected Best hours, last 7 days, got Best hours")]

    def run(cmd, where, timeout_s=900, extra=None):
        k, total = (int(x) for x in cmd[cmd.index("--shard") + 1].split("/"))
        results(tmp_path / where, k, total, broke if where.endswith("variant") and k == 1 else ())
        return 0, ""
    monkeypatch.setattr(ci, "run", run)
    ci.suite(1, 1)
    got = json.loads((tmp_path / "out" / "suite-1.json").read_text())
    assert got["parts"]["1"] == "9 passed, 1 failed; untouched 10 passed, 0 failed" and got["to_update"] == {}


META = {"id": "v1", "file": FILE}
NUMBERS = {"keep": True, "why": "words 100 -> 98 (-2 on 1 screens)", "scores": {"words_total": {"untouched": 100, "variant": 98}}}


def entry(name, why="quotes"):
    return {"test": name, "line": "tests/a_test.lua:1: expected old, got new", "file": "tests/a_test.lua", "at": 1,
            "says": "tests/a_test.lua:1: expected old, got new", "why": why, "was": "old words here", "now": "new"}


def layouts():
    return [{"part": p, "why": None} for p in ci.words.PARTS]


def test_the_variant_run_carries_the_cheap_steps_list():
    cheap = {"ok": True, "why": "", "tests_to_update": [entry("a")]}
    s = ci.final_score(META, cheap, NUMBERS, [], "abc", "variant")
    assert s["improved"] and s["tests_to_update"] == [entry("a")]
    assert "tests_to_update" not in ci.final_score(META, {"ok": True, "why": ""}, NUMBERS, [], "abc", "variant")


def test_a_kept_change_names_its_tests_to_update_once_each():
    parts = [{"group": 1, "groups": 1, "parts": {"1": None, "2": None}, "failures": {},
              "to_update": {"2": [entry("b"), entry("a", "built")]}}]
    numbers = dict(NUMBERS, tests_to_update=[entry("a"), entry("c")])
    s = ci.final_score(META, {"ok": True}, numbers, parts, "abc", "suite", layouts(), look=False, most=3)
    assert s["keep"] and s["complete"] and s["why"] == "words 100 -> 98 (-2 on 1 screens); 3 tests to update"
    assert [(u["test"], u["why"]) for u in s["tests_to_update"]] == [("b", "quotes"), ("a", "built"), ("c", "quotes")]
    # nothing to update: the score is as it always was
    plain = [dict(parts[0], to_update={})]
    s = ci.final_score(META, {"ok": True}, NUMBERS, plain, "abc", "suite", layouts(), look=False, most=3)
    assert s["keep"] and s["why"] == NUMBERS["why"] and "tests_to_update" not in s


def test_too_many_tests_to_update_reject_and_are_banked_as_failed_tests():
    parts = [{"group": 1, "groups": 1, "parts": {"1": None, "2": None}, "failures": {},
              "to_update": {"2": [entry("a"), entry("b"), entry("c")]}}]
    s = ci.final_score(META, {"ok": True}, NUMBERS, parts, "abc", "suite", layouts(), look=False, most=2)
    assert not s["keep"] and s["complete"] and s["why"] == "suite part 2: 3 tests to update, at most 2"
    assert [f["test"] for f in s["failures"]] == ["a", "b", "c"] and ideas.kind_of(s["why"], s["scores"]) == "failed_tests"


def test_a_new_layout_problem_still_rejects_a_change_with_tests_to_update():
    parts = [{"group": 1, "groups": 1, "parts": {"1": None, "2": None}, "failures": {}, "to_update": {"1": [entry("a")]}}]
    bad = [dict(l, why="new layout problem: x") if l["part"] == "w1920" else l for l in layouts()]
    s = ci.final_score(META, {"ok": True}, NUMBERS, parts, "abc", "suite", bad, look=False, most=3)
    assert not s["keep"] and s["why"] == "layout w1920: new layout problem: x"


# ---- the proposal

WINNER = {"id": "20261212-1", "goal": "ui-simple", "file": FILE, "sha": "abc", "idea": "shorter title",
          "why": "words 100 -> 98 (-2 on 1 screens); 1 test to update",
          "scores": {"words_total": {"untouched": 100, "variant": 98}}, "proposal": [],
          "tests_to_update": [dict(entry("v24 words c: the heatmap"), was="Best hours, last 7 days", now="Best hours")]}


def test_the_proposals_page_lists_the_tests_to_update():
    page = loop.proposal_page(WINNER)
    assert "## Tests to update (1)" in page and "- \x60tests/a_test.lua:1\x60 v24 words c: the heatmap" in page
    assert '  - listed because: its failure quotes the old text "Best hours, last 7 days" (now "Best hours")' in page
    assert "  - it says: tests/a_test.lua:1: expected old, got new" in page
    assert "Tests to update" not in loop.proposal_page(dict(WINNER, tests_to_update=[]))


def test_the_proposals_index_counts_them_and_an_older_index_gets_the_column():
    index = loop.add_proposal_line(loop.proposals_head(), WINNER, "proposals/20261212-1.md")
    assert "| shorter title | 100 -> 98 | 1 | [page](proposals/20261212-1.md) | waiting |" in index
    old = "# UI proposals\n\n" + loop.OLD_COLUMNS
    for older in (old, old + "\n", old + "\n| t | id0 | f | i | 9 -> 8 | [page](proposals/id0.md) | waiting |\n"):
        got = loop.add_proposal_line(older, WINNER, "proposals/20261212-1.md")
        assert loop.OLD_COLUMNS + "\n|" not in got.replace(loop.COLUMNS, "") and got.count(loop.COLUMNS) == 1
        assert got.endswith("| 1 | [page](proposals/20261212-1.md) | waiting |\n")
    assert "| 9 -> 8 | - | [page](proposals/id0.md) | waiting |" in got


def test_the_page_in_the_repository_is_the_head_the_loop_writes():
    with open(os.path.join(HERE, "PROPOSALS-UI.md"), encoding="utf-8") as fh:
        index = fh.read()
    assert loop.COLUMNS in index or loop.OLD_COLUMNS in index


# ---- the loop: the list travels from the variant run to the proposal, and banked ideas get the new gate once

from test_ideas import CHANGED, CLEARS, Garage, UNTOUCHED  # noqa: E402  (the fake GitHub of the ideas bank's tests)


@pytest.fixture(autouse=True)
def answers_in_order(monkeypatch):
    monkeypatch.setattr(loop, "as_completed", list)


def visible_garage(tmp_path, on=True, **kw):
    g = Garage(tmp_path, ["clears"], files=("Wuber/Drive/Places.lua",), **kw)
    data = json.loads((g.repo / "goals.json").read_text(encoding="utf-8"))
    data["goals"][0].update(kind="visible", tests_to_update=dict(BLOCK, on=on))
    (g.repo / "goals.json").write_text(json.dumps(data), encoding="utf-8")
    g.commits = {}
    g.d.commit_files = lambda files, parent, message: g.commits.setdefault(message, files) and "sha-" + message.split()[-1]
    return g


def test_the_list_goes_into_the_suite_commit_and_onto_the_proposals_page(tmp_path):
    g = visible_garage(tmp_path)

    def score(org, branch, sha, name):
        got = {"id": name, "sha": sha, "complete": True, "keep": False, "why": "words 100 -> 98", "scores": CLEARS}
        if branch.startswith("variant/"):
            return dict(got, improved=True, tests_to_update=[entry("own test")])
        return dict(got, keep=True, why="words 100 -> 98; 2 tests to update", tests_to_update=[entry("suite test"), entry("own test")])
    g.d.wait_for_score = score
    assert g.d.one_try() == "keep"
    numbers = json.loads(g.commits["suite v1"]["variant/numbers.json"])
    assert [u["test"] for u in numbers["tests_to_update"]] == ["own test"]
    page = (g.repo / "proposals" / "v1.md").read_text(encoding="utf-8")
    assert "## Tests to update (2)" in page and "suite test" in page and "own test" in page
    assert "| 2 | [page](proposals/v1.md) | waiting |" in (g.repo / "PROPOSALS-UI.md").read_text(encoding="utf-8")
    assert g.d.load_state()["history"][-1]["why"] == "words 100 -> 98; 2 tests to update"


FAIL = [{"test": "the title", "line": "tests/a_test.lua:1: expected old words here, got new"}]


def banked(kind="failed_tests", **kw):
    item = {"id": "v1", "file": "Wuber/Drive/Places.lua", "idea": "i", "sha": "sha-v1", "base_hash": ideas.text_hash(UNTOUCHED)}
    e = ideas.make_entry(item, "memory", kind, "suite part 3: 1 failed", CLEARS, FAIL)
    e.update(kw)
    return e


def test_an_idea_that_failed_tests_is_gated_again_once_when_its_goal_lists_tests():
    e = banked()
    assert ideas.candidates({"v1": e})[0][0] == "repair"  # as before: the goal lists no tests
    assert ideas.candidates({"v1": e}, None, {"memory"})[0][0] == "regate"
    assert ideas.candidates({"v1": e}, None, {"ui-simple"})[0][0] == "repair"  # another goal's switch
    item = {"id": "v1-g1", "file": e["file"], "idea": "i", "sha": "sha2", "bank_kind": "regate", "bank_root": "v1"}
    bank = {"v1": e}
    ideas.settle(bank, item, "reject", "failed_tests", "suite part 3: 1 failed", CLEARS, FAIL)
    assert e["relisted"] is True and ideas.candidates(bank, None, {"memory"})[0][0] == "repair"  # once: then its repairs
    kept = banked()
    ended, _ = ideas.settle({"v1": kept}, item, "keep", None, "lower; 1 test to update", CLEARS, None)
    assert kept["status"] == ideas.KEPT and ended == [kept]


def test_a_banked_idea_becomes_a_proposal_through_the_new_gate_without_asking_the_agent(tmp_path):
    g = visible_garage(tmp_path)
    state = loop.fresh_state()
    state["bank"] = {"v1": banked()}
    g.d.save_state(state)

    def score(org, branch, sha, name):
        got = {"id": name, "sha": sha, "complete": True, "keep": False, "why": "lower", "scores": CLEARS}
        if branch.startswith("variant/"):
            return dict(got, improved=True)
        return dict(got, keep=True, why="lower; 1 test to update", tests_to_update=[entry("the title")])
    g.d.wait_for_score = score
    assert g.d.one_try() == "keep"
    assert g.prompts == [] and g.pushed == ["variant/v1-g1", "main", "suite/v1-g1", "main"]
    s = g.d.load_state()
    assert s["bank"]["v1"]["status"] == ideas.KEPT and s["bank"]["v1"]["attempts"][0]["what"] == "regate"
    assert "## Tests to update (1)" in (g.repo / "proposals" / "v1-g1.md").read_text(encoding="utf-8")


def test_a_failure_no_text_can_explain_is_known_without_the_test_file():
    exact = ("tests/buttons/",)
    assert moved.hopeless({"test": "t", "line": "tests/buttons/b6_probes_test.lua:5: the label: expected a, got b"}, exact)
    assert moved.hopeless({"test": "t", "line": "tests/a_test.lua:5: attempt to index a nil value"}, exact)
    assert moved.hopeless({"test": "t", "line": "it did not say where"}) and moved.hopeless({"test": "t"})
    assert not moved.hopeless({"test": "t", "line": "tests/a_test.lua:5: the title: expected a, got b"}, exact)
    assert ideas.candidates({"v1": banked()}, None, lambda e: False)[0][0] == "repair"
    assert ideas.candidates({"v1": banked()}, None, lambda e: e["goal"] == "memory")[0][0] == "regate"


@pytest.mark.parametrize("line", ["tests/buttons/b6_probes_test.lua:5: the label: expected a, got b",
                                  "tests/a_test.lua:5: attempt to call a nil value"])
def test_a_banked_idea_that_would_reject_again_for_sure_is_not_gated_again(tmp_path, line):
    g = visible_garage(tmp_path)
    state = loop.fresh_state()
    state["bank"] = {"v1": banked(failures=[{"test": "the label", "line": line}])}
    g.d.save_state(state)
    g.d.one_try()
    assert len(g.prompts) == 1 and g.pushed[0] == "variant/v1-r1"  # its repair, as before


def test_a_banked_idea_is_repaired_as_before_while_the_switch_is_off(tmp_path):
    g = visible_garage(tmp_path, on=False)
    state = loop.fresh_state()
    state["bank"] = {"v1": banked()}
    g.d.save_state(state)
    g.d.one_try()
    assert len(g.prompts) == 1 and g.pushed[0] == "variant/v1-r1"


# ---- the coding agent's page

PAGE = "top\n<!-- tests exact -->\n- every test passes\n<!-- tests listed -->\n- wording tests are listed\n<!-- end -->\nbottom\n"


def test_the_page_says_which_gate_is_on():
    assert prompting.page_for(PAGE) == "top\n- every test passes\nbottom\n"
    assert prompting.page_for(PAGE, True) == "top\n- wording tests are listed\nbottom\n"
    assert prompting.page_for("no markers\n", True) == "no markers\n"


def test_the_ui_page_has_both_wordings_and_no_marker_goes_out(tmp_path):
    with open(os.path.join(HERE, "prompt-ui.md"), encoding="utf-8") as fh:
        page = fh.read()
    exact, listed = prompting.page_for(page), prompting.page_for(page, True)
    assert "<!--" not in exact and "<!--" not in listed
    assert "changing such a text fails them" in exact and "tests to update" not in exact
    assert "tests to update" in listed and "never" in listed and "changing such a text fails them" not in listed
    (tmp_path / "Wuber").mkdir()
    (tmp_path / "Wuber" / "a.lua").write_text("local a = 1\n")
    (tmp_path / "prompt-ui.md").write_text(page, encoding="utf-8")
    prompt, _ = prompting.build_prompt(str(tmp_path), str(tmp_path), "Wuber/a.lua", page="prompt-ui.md", listed=True)
    assert "tests to update" in prompt and "<!--" not in prompt
    prompt, _ = prompting.build_prompt(str(tmp_path), str(tmp_path), "Wuber/a.lua", page="prompt-ui.md")
    assert "changing such a text fails them" in prompt and "<!--" not in prompt
