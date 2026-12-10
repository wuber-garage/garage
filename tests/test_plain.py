"""The status page in plain words: what each banked idea changes, why it is not kept yet, and the whole table."""
import re

from driver import ideas, plain

GOALS = {"wuber_commit": "723109e91bc65dd2d45eda5eb43c6bc7084565c3", "goals": [
    {"id": "memory", "priority": 1}, {"id": "calls-and-messages", "priority": 2}, {"id": "desync", "priority": 3}]}
CODE_NAMES = re.compile(r"DR\.|D\.PaintRow|\.lua|`|\(\)|\w_\w")


def entry(vid, goal="memory", file="Wuber/UI/Driver/Rows.lua", gain=1.0, status="open", kind="under_bar",
          why="no score lower by 1% and 200 KB a minute", **kw):
    e = ideas.make_entry({"id": vid, "file": file, "idea": "Stop `DR.Mentions` and D.PaintRow() allocating " + vid},
                         goal, kind, why, {"x": {"untouched": 1000, "variant": 1000 - gain * 10}})
    e.update(status=status, **kw)
    return e


def state(*entries, **kw):
    return dict({"bank": {e["id"]: e for e in entries}, "pending": None, "promising": []}, **kw)


def test_the_plain_line_never_shows_code_names():
    e = entry("a")
    assert not CODE_NAMES.search(plain.line(e))
    e["plain"] = "Driver list repaints only rows that changed"
    assert plain.line(e) == "Driver list repaints only rows that changed"
    e["plain"] = "Cache D.PaintRow inputs"  # a description with a code name is not used
    assert not CODE_NAMES.search(plain.line(e))


def test_why_not_kept_in_plain_words():
    assert plain.why(entry("a", kind="failed_tests", why="suite part 23: 188 passed, 1 failed; untouched 189 passed, 0 failed")) == "one test failed"
    assert plain.why(entry("a", kind="failed_tests", why="suite part 21: what players see differs")) == "a screen looked different"
    assert plain.why(entry("a", why="bad sessions 37 -> 32 (63.8 -> 55.2 per 1,000): not 20% fewer")) == "helped, but less than the 20% bar"
    assert "less than the 3% bar" in plain.why(entry("a", why="no session's calls lower by 3% and message bytes not lower by 5% (driver 1 -> 1)"))
    assert "memory" in plain.why(entry("a", kind="failed_guard", why="driver memory held at the end (KB) rose from 1 to 2"))


def test_an_out_of_date_idea_says_so():
    e = entry("a", kind="failed_tests", status="stale", why="suite part 2: 1 passed, 1 failed; untouched 2 passed, 0 failed")
    assert plain.why(e) == "that file changed before it could be used"


def test_every_state_has_words():
    e = entry("a", kind="failed_tests", status="busy", repairs=1)
    pend = {"phase": "measure", "items": [{"id": "a-r2", "bank_root": "a", "bank_kind": "repair"}]}
    assert plain.state_words(e, state(e, pending=pend)) == "repair try 2 of 2"
    assert plain.state_words(e, state(e, pending=dict(pend, phase="suite"))) == "in the suite"
    assert plain.state_words(entry("b"), state()) == "waiting"
    assert plain.state_words(entry("b", status="kept"), state()) == "kept"
    assert plain.state_words(entry("b", status="retired", end="no longer helps on 2.6.3"), state()) == "retired: no longer helps on 2.6.3"
    assert plain.state_words(entry("b", status="unkept"), state()).startswith("retired: ")
    m1, m2 = entry("m1", status="in_stack"), entry("m2", status="in_stack")
    stack = entry("s", status="busy", kind="stack", origin="stack", members=["m1", "m2"])
    assert plain.state_words(m1, state(m1, m2, stack)) == "stacked with 1 other idea"


def test_the_table_lists_every_idea_newest_goal_first_best_first():
    es = [entry("memlow", gain=1.0), entry("memhigh", gain=40.0), entry("call", goal="calls-and-messages", gain=5.0),
          entry("sync", goal="desync", gain=13.0, file="Wuber/Net/Rides.lua"), entry("gone", status="unkept", gain=2.0),
          entry("spent", status="spent", gain=99.0)]
    s = state(*es)
    groups = plain.groups(s, GOALS)
    assert [g["goal"] for g in groups] == ["desync", "calls-and-messages", "memory"]
    assert [r["id"] for r in groups[2]["rows"]] == ["memhigh", "gone", "memlow"]
    assert [r["id"] for r in plain.best(s)] == ["memhigh", "sync", "call"]
    html = plain.table_html(s, GOALS)
    for e in es[:-1]:
        assert 'data-id="%s"' % e["id"] in html and e["when"] in html
    assert 'data-id="spent"' not in html
    assert "3 ideas" in html and "waiting" in html and "retired" in html


def test_technical_text_is_only_behind_a_click():
    html = plain.table_html(state(entry("a")), GOALS)
    outside = re.sub(r"<details.*?</details>", "", html, flags=re.S)
    assert "DR.Mentions" in html and "DR.Mentions" not in outside


def test_the_pin_line():
    assert plain.pin_line(GOALS) == "Testing against Wuber, newer than the last release (723109e)"
    assert plain.pin_line(dict(GOALS, wuber_release="2.6.3")) == "Testing against Wuber 2.6.3 (723109e)"


def test_the_retest_line():
    r = {"active": True, "release": "2.6.3", "items": [{"stage": "done"}, {"stage": "todo"}, {"stage": "suite"}]}
    assert plain.retest_line({"retest": r}) == "Re-testing 3 saved changes on 2.6.3: 1 done"
    assert plain.retest_line({"retest": dict(r, active=False)}) == ""
    assert plain.retest_line({}) == ""


def test_new_descriptions_are_asked_once_and_checked():
    s = state(entry("a"), entry("b"), entry("c", plain="Already described"))
    prompt = plain.describe_prompt(plain.undescribed(s["bank"]))
    assert "a" in prompt and "b" in prompt and "Already described" not in prompt
    got = plain.read_descriptions("a | Driver list repaints only rows that changed\nb | Uses D.PaintRow less\nzz | x", s["bank"])
    assert got == 1 and s["bank"]["a"]["plain"] == "Driver list repaints only rows that changed"
    assert "plain" not in s["bank"]["b"]
