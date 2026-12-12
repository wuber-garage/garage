"""Goal 5 (ui-simple): scorer/words.py, its gate steps in scorer/ci.py, and the visible goal's proposals."""
import json
import os

import pytest

from driver import ideas, loop
from scorer import ci, rules, words

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

LAYOUT_OUT = """confirm_dial/folded | x1,1.5 | 1920x1080 | Confirm.lua:247(Tokens.lua) headline "Ride now to Ratchet" | cut: cut short at 1.5
home/unfolded | x2.2 | 2662x2089 | Home.lua:88 rows.3 "Nobody there" | overlap: over Home.lua:90 rows.4
deDE:crew/folded | x1 | 1920x1080 | Crew.lua:12 title | cut: 4 px   [known: fit_known: long German]
ruRU:fit_known | home/folded | Home.lua:# hint | cut | now fits: take it off the list (tests/locale/fit_known.lua; it was: x)
note: fit_known: line moved, the key is now: deDE | home/folded | Home.lua:91 hint | cut
WORDS confirm_dial/folded 31 budget 40 Action
WORDS home/folded 75 budget 70 Working
WORDS home/unfolded 90 budget 120 Working
layout-check: problems per kind: cut=1 overlap=1
GAUNTLET layout result=fail shots=634 problems=2 known=5 covered=0 daylight=0 routes=0 languages=0
"""


def m(shots, problems=(), over=None, i18n_fail=0, texts=None):
    """A measure_tree() result made by hand. shots: {shot: (words, budget)}."""
    return {"words_total": sum(n for n, _ in shots.values()), "screens": len(shots),
            "screens_over_budget": sum(1 for n, b in shots.values() if n > b),
            "over": sorted(s for s, (n, b) in shots.items() if n > b),
            "shots": {s: n for s, (n, _) in shots.items()}, "budgets": {s: [b, "Working"] for s, (_, b) in shots.items()},
            "problems": {p: p for p in problems}, "stale": [], "result": "pass",
            "i18n": {"keys": 10, "failures": i18n_fail, "fail_lines": ["deDE: missing key \"x\""] if i18n_fail else []},
            "texts": texts or {}}


GOAL = {"keep_if": {"words_lower_by": 1}}
BASE = m({"a/folded": (40, 70), "b/folded": (75, 70), "c/unfolded": (20, 120)})


# ---- reading the layout check

def test_parse_layout_reads_words_problems_and_the_gauntlet_line():
    lay = words.parse_layout(LAYOUT_OUT)
    assert lay["result"] == "fail" and lay["shots"] == 634
    assert lay["words"]["home/folded"] == [75, 70, "Working"]
    assert len(lay["problems"]) == 2  # the known German line and the now-fits line are not problems
    assert lay["stale"] and "now fits" in lay["stale"][0]
    s = words.summarize(lay)
    assert (s["words_total"], s["screens"], s["screens_over_budget"], s["over"]) == (196, 3, 1, ["home/folded"])


def test_a_layout_run_without_its_last_line_is_no_measurement():
    with pytest.raises(words.MeasureError):
        words.parse_layout("WORDS a/folded 3 budget 12 Card\n")


def test_a_lua_error_in_the_fake_game_is_no_measurement():
    lay = words.parse_layout("layout-check: Lua error in the fake game: 1920x1080@1: boom\nGAUNTLET layout result=error shots=0 "
                             "problems=0 known=0\n")
    with pytest.raises(words.MeasureError):
        words.summarize(lay)


def test_a_problem_keeps_its_key_when_lines_move_and_its_text_gets_shorter():
    a = words.problem_key('home/unfolded | x2.2 | 2662x2089 | Home.lua:88 rows.3 "Nobody there? Wait" | overlap: over x')
    b = words.problem_key('home/unfolded | x1 | 1920x1080 | Home.lua:91 rows.4 "Nobody?" | overlap: over y')
    assert a == b == "home/unfolded | Home.lua:# rows.# | overlap"


# ---- words.lua's report

TEXTS = "\n".join([
    "SHOT\ta/folded\t9", "TEXT\ta/folded\tWuber/UI/Rider/Home.lua\t12\t5\tNobody there? Wait a minute.",
    "TEXT\ta/folded\tWuber/UI/Window.lua\t3\t4\tWuber summons, fast trips", "SHOT\tb/folded\t5",
    "TEXT\tb/folded\tWuber/UI/Rider/Home.lua\t12\t5\tNobody there? Wait a minute.", "DONE\t2", ""])


def test_parse_texts_and_by_file():
    t = words.parse_texts(TEXTS)
    assert t["shots"] == {"a/folded": 9, "b/folded": 5}
    f = words.by_file(t["texts"])
    assert f["Wuber/UI/Rider/Home.lua"]["words"] == 10 and f["Wuber/UI/Rider/Home.lua"]["shots"] == 2
    assert f["Wuber/UI/Rider/Home.lua"]["texts"][(12, "Nobody there? Wait a minute.")] == [5, 2]


def test_an_unfinished_texts_report_is_no_measurement():
    with pytest.raises(words.MeasureError):
        words.parse_texts("SHOT\ta/folded\t9\n")


def test_hot_spots_name_the_files_texts_and_the_screens_over_budget():
    base = m({"a/folded": (9, 8), "b/folded": (5, 70)}, texts=words.parse_texts(TEXTS)["texts"])
    hot = words.hot_spots(base, ["Wuber/UI/Rider/Home.lua", "Wuber/UI/Driver/Raid.lua"])
    lines = hot["Wuber/UI/Rider/Home.lua"]
    assert "10 words over 2 of the tour's 2 screens" in lines[0]
    assert "a/folded (9, budget 8)" in lines[1]
    assert "line 12: 5 words, shown 2 times on the tour: Nobody there? Wait a minute." in lines[2]
    assert hot["Wuber/UI/Driver/Raid.lua"] == []
    assert "furthest over budget: a/folded 9 of 8" in words.summary_lines(base)[1]


# ---- deciding

def test_fewer_words_and_nothing_worse_is_kept():
    now = m({"a/folded": (36, 70), "b/folded": (75, 70), "c/unfolded": (20, 120)})
    v = words.verdict(GOAL, BASE, now)
    assert v["keep"] and v["why"] == "words 135 -> 131 (-4 on 1 screens)"


def test_getting_a_screen_under_its_budget_is_said():
    now = m({"a/folded": (40, 70), "b/folded": (68, 70), "c/unfolded": (20, 120)})
    assert words.verdict(GOAL, BASE, now)["why"].endswith("over budget 1 -> 0")


@pytest.mark.parametrize("now, word", [
    (m({"a/folded": (30, 70), "b/folded": (76, 70), "c/unfolded": (20, 120)}), "b/folded shows more words (75 -> 76)"),
    (m({"a/folded": (30, 70), "b/folded": (75, 70)}), "a screen of the tour is gone: c/unfolded"),
    (m({"a/folded": (30, 70), "b/folded": (75, 70), "c/unfolded": (20, 120)}, problems=["x | y | cut"]), "new layout problem"),
    (m({"a/folded": (30, 20), "b/folded": (75, 70), "c/unfolded": (20, 120)}), "newly over its word budget: a/folded"),
    (m({"a/folded": (30, 70), "b/folded": (75, 70), "c/unfolded": (20, 120)}, i18n_fail=1), "the language check fails"),
    (m({"a/folded": (40, 70), "b/folded": (75, 70), "c/unfolded": (20, 120)}), "words 135 -> 135: not 1 fewer"),
])
def test_rejects(now, word):
    v = words.verdict(GOAL, BASE, now)
    assert not v["keep"] and word in v["why"]


def test_judge_gives_the_scores_and_the_proposals_before_and_after():
    base = dict(BASE, texts={"a/folded": [["Wuber/UI/Rider/Home.lua", 12, 5, "Nobody there? Wait a minute."]]})
    now = m({"a/folded": (37, 70), "b/folded": (75, 70), "c/unfolded": (20, 120)},
            texts={"a/folded": [["Wuber/UI/Rider/Home.lua", 12, 2, "Nobody there?"]]})
    j = words.judge(GOAL, base, now)
    assert j["keep"] and j["scores"]["words_total"] == {"untouched": 135, "variant": 132}
    assert j["scores"]["layout_problems"] == {"untouched": 0, "variant": 0}
    assert j["proposal"] == [{"shot": "a/folded", "words": [40, 37], "before_only": ["Nobody there? Wait a minute."],
                              "after_only": ["Nobody there?"]}]
    assert "proposal" not in words.judge(GOAL, base, BASE)


# ---- texts may only get shorter

OLD = 'local a = W.L["Drivers set their own price and note. Wuber can\'t check them."]\nlocal b = W.Lf("%s is on the way", n)\n'


def test_a_shorter_text_passes_the_text_rule():
    assert words.text_rule(OLD, OLD.replace("price and note. Wuber can't check them.", "price. Wuber can't check it.")) is None


def test_a_deleted_text_passes_and_an_unchanged_file_too():
    assert words.text_rule(OLD, 'local b = W.Lf("%s is on the way", n)\n') is None
    assert words.text_rule(OLD, OLD) is None


@pytest.mark.parametrize("new, word", [
    (OLD.replace("Wuber can't check them.", "Wuber can never, ever check them at all."), "not shorter"),
    (OLD + 'local c = W.L["Brand new words"]\n', "replaces none"),
    (OLD.replace('"%s is on the way"', '"%s is on the way to you now"'), "not shorter"),
    (OLD.replace('"%s is on the way"', '"%s %d coming"'), "place or code"),
])
def test_the_text_rule_refuses(new, word):
    why = words.text_rule(OLD, new)
    assert why and word in why


def test_a_visible_goal_lets_check_rules_pass_a_changed_text_and_the_others_do_not():
    new = OLD.replace("price and note. Wuber can't check them.", "price.")
    r = {"banned_tokens_in_added_lines": [], "max_added_lines_net_per_try": 40, "max_added_lines_net_per_file_per_run": 60}
    with pytest.raises(rules.Refused):
        rules.check_rules(OLD, new, 0, r)
    assert rules.check_rules(OLD, new, 0, dict(r, no_new_or_changed_player_text=False)) == [1, 1]


def test_check_change_adds_the_text_rule_for_the_words_goal():
    goal = next(g for g in json.load(open(os.path.join(HERE, "goals.json"), encoding="utf-8"))["goals"] if g["id"] == "ui-simple")
    with pytest.raises(rules.Refused, match="not shorter"):
        loop.check_change(goal, OLD, OLD.replace("check them.", "check them at all, sorry."), 0)
    assert loop.check_change(goal, OLD, OLD.replace("price and note.", "price."), 0) == [1, 1]


# ---- the language files

def test_lua_quote_and_unquote_round_trip():
    for s in ['plain', 'a "quote" and \\ back', "two\nlines\tand tab", "été · 50s"]:
        assert words.lua_unquote(words.lua_quote(s)) == s
    assert words.lua_unquote('"\\065\\066"') == "AB"


LOCALE = """-- German
local _, W = ...
W.LocalePacks.deDE = function(L)

-- UI/Rider/ListBar.lua
L["Old words"] = "Alte Worte"
-- L["Not yet"] = "Not yet"

end
"""


def test_new_keys_go_into_a_language_file_untranslated_once(tmp_path):
    p = tmp_path / "deDE.lua"
    p.write_text(LOCALE, encoding="utf-8")
    assert words.add_untranslated(str(p), {"Short \"words\"", "Old words", "Not yet"}) == 1
    text = p.read_text(encoding="utf-8")
    assert '-- L["Short \\"words\\""] = "Short \\"words\\""\n' in text
    assert text.rstrip().endswith("end") and text.index("Short") > text.index("Alte Worte")
    assert words.add_untranslated(str(p), {"Short \"words\""}) == 0


def test_new_keys_go_above_the_retired_part(tmp_path):
    p = tmp_path / "frFR.lua"
    p.write_text(LOCALE.replace("\nend\n", "\n-- No longer in the code\n-- L[\"Gone\"] = \"Parti\"\nend\n"), encoding="utf-8")
    words.add_untranslated(str(p), {"Shorter"})
    text = p.read_text(encoding="utf-8")
    assert text.index('-- L["Shorter"]') < text.index("-- No longer in the code")


# ---- the suite stage of a visible goal

def part(passed, transcript):
    return {"passed": passed, "failed": 0, "failed_names": []}, transcript


def test_a_visible_goal_compares_test_counts_not_the_transcript():
    assert ci.compare_part(part(10, b"=== a\nold\n"), part(10, b"=== a\nnew\n")) == "what players see differs"
    assert ci.compare_part(part(10, b"=== a\nold\n"), part(10, b"=== a\nnew\n"), look=False) is None
    assert ci.compare_part(part(10, None), part(10, None), look=False) is None
    assert "9 passed" in ci.compare_part(part(10, b""), part(9, b""), look=False)


def test_layout_parts_compare_problems_and_errors():
    clean = {"result": "pass", "problems": {"a | b | cut": "line a"}, "stale": [], "errors": []}
    assert words.compare_part(clean, dict(clean)) is None
    worse = dict(clean, problems={"a | b | cut": "line a", "x | y | overlap": "line x"})
    assert words.compare_part(clean, worse) == "new layout problem: line x"
    assert words.compare_part(clean, dict(clean, result="error", errors=["boom"])).startswith("the layout check could not run")
    assert words.compare_part(dict(clean, result="error", errors=["x"]), clean).startswith("broken:")


def layouts(**why):
    return [{"part": p, "why": why.get(p.replace("-", "_"))} for p in words.PARTS]


def test_layout_verdict():
    assert ci.layout_verdict(layouts()) is None
    assert ci.layout_verdict(layouts()[:-1]) == (False, "the layout check did not finish (missing: lang-b)")
    assert ci.layout_verdict(layouts(lang_a="new layout problem: x")) == (True, "layout lang-a: new layout problem: x")
    assert ci.layout_verdict(layouts(extra="broken: the untouched part did not run ()"))[0] is False
    assert ci.layout_verdict([{"part": p, "skipped": True} for p in words.PARTS])[0] is False


def suite_parts(groups=1):
    return [{"group": 1, "groups": groups, "parts": {"1": None, "2": None}, "failures": {}}]


def test_a_visible_goal_is_kept_only_with_the_whole_layout_check():
    meta = {"id": "v1", "file": "Wuber/a.lua"}
    numbers = {"keep": True, "why": "words 10 -> 9", "scores": {}, "proposal": [{"shot": "a"}]}
    s = ci.final_score(meta, {"ok": True}, numbers, suite_parts(), "abc", "suite", layouts(), look=False)
    assert s["keep"] and s["complete"] and s["proposal"] == [{"shot": "a"}]
    s = ci.final_score(meta, {"ok": True}, numbers, suite_parts(), "abc", "suite", layouts(w1920="new layout problem: x"), look=False)
    assert not s["keep"] and s["complete"] and s["why"] == "layout w1920: new layout problem: x"
    s = ci.final_score(meta, {"ok": True}, numbers, suite_parts(), "abc", "suite", [], look=False)
    assert not s["complete"]
    # an invisible goal never needs the layout parts
    assert ci.final_score(meta, {"ok": True}, numbers, suite_parts(), "abc", "suite", [])["keep"]


def test_a_guard_reject_of_the_words_goal_is_banked_as_a_guard():
    scores = {"words_total": {"untouched": 100, "variant": 90}}
    assert ideas.kind_of("layout lang-a: new layout problem: deDE:home", scores) == "failed_guard"
    assert ideas.kind_of("b/folded shows more words (75 -> 76)", scores) == "failed_guard"
    assert ideas.kind_of("words 100 -> 100: not 1 fewer", {"words_total": {"untouched": 100, "variant": 100}}) is None


# ---- proposals

WINNER = {"id": "20261211-1", "goal": "ui-simple", "file": "Wuber/UI/Rider/ListBar.lua", "sha": "abc",
          "idea": "shorter price line | note", "why": "words 100 -> 98 (-2 on 1 screens)",
          "scores": {"words_total": {"untouched": 100, "variant": 98}},
          "proposal": [{"shot": "home/folded", "words": [40, 38], "before_only": ["Drivers set their own price and note."],
                        "after_only": ["Drivers set their own price."]}],
          "diff": "--- a/x\n+++ b/x\n-old\n+new\n"}


def test_the_proposal_page_and_its_line():
    page = loop.proposal_page(WINNER)
    assert "# Proposal 20261211-1" in page and "### home/folded: 40 -> 38 words" in page
    assert "- before: Drivers set their own price and note." in page and "- after: Drivers set their own price." in page
    assert "\x60\x60\x60diff" in page
    index = loop.add_proposal_line(loop.proposals_head(), WINNER, "proposals/20261211-1.md")
    assert "| 20261211-1 | Wuber/UI/Rider/ListBar.lua | shorter price line / note | 100 -> 98 | 0 | [page](proposals/20261211-1.md) | waiting |" in index
    assert loop.add_proposal_line(index, WINNER, "proposals/20261211-1.md") == index  # once


def test_a_kept_change_of_a_visible_goal_is_published_as_a_proposal(tmp_path):
    org = tmp_path / "org.txt"
    org.write_text("some-org")
    repo = tmp_path / "repo"
    repo.mkdir()
    cfg = {"org_file": str(org), "pause_flags": [], "state_dir": str(tmp_path / "state"), "source_tree": str(tmp_path),
           "agents": [], "wait_for_wuber_ci": False}

    def run(cmd, **kw):
        if cmd[:4] == ["git", "-C", str(repo), "show"]:
            return 0, "-- the changed file\n", ""
        return 0, "", ""
    d = loop.Driver(cfg, repo=str(repo), run=run, sleep=lambda s: None, log=lambda *a: None)
    d.scrub = lambda files: True
    state = loop.fresh_state()
    d.publish("some-org", state, "kept 20261211-1", WINNER, visible=True)
    assert (repo / "winners" / "Wuber/UI/Rider/ListBar.lua").read_text() == "-- the changed file\n"
    assert "20261211-1" in (repo / "PROPOSALS-UI.md").read_text(encoding="utf-8")
    assert (repo / "proposals" / "20261211-1.md").exists()
    d.publish("some-org", state, "kept other", dict(WINNER, id="x2"))  # an invisible goal's winner: no proposal
    assert not (repo / "proposals" / "x2.md").exists()
