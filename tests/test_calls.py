"""Goal 2's scorer: reading calls.lua's reports and deciding keep or put back."""
import copy
import json
import os
import subprocess

import pytest

from scorer import calls, ci
from scorer.measure import MeasureError

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def goal():
    with open(os.path.join(HERE, "goals.json"), encoding="utf-8") as fh:
        return next(g for g in json.load(fh)["goals"] if g["id"] == "calls-and-messages")


def report(calls_by_name, msgs=10, nbytes=200, errors=0, own=1000, held=50000):
    lines = ["role=driver", "own_garbage_kb_per_minute_avg=%d" % own, "kb_end=%d" % held,
             "calls_total=%d" % sum(calls_by_name.values())]
    lines += ["calls_%s=%d" % (k, n) for k, n in sorted(calls_by_name.items())]
    lines += ["fake_game_errors=%d" % errors, "msgs_total=%d" % msgs, "msg_bytes_total=%d" % nbytes,
              "site Wuber/Theme/Tokens.lua:141=500 | GetObjectType 300, IsShown 200"]
    return "\n".join(lines) + "\n"


# ---- reading

def test_a_report_is_read_and_the_lua_library_is_not_a_game_call():
    r = calls.parse_report(report({"SetText": 100, "GetTime": 50, "rawget": 40, "date": 5, "string.format": 3}))
    assert r["game_calls"] == 150 and r["calls"] == {"SetText": 100, "GetTime": 50}
    assert (r["msgs"], r["msg_bytes"], r["errors"], r["own_kb"], r["kb_end"]) == (10, 200, 0, 1000, 50000)


def test_a_wrong_total_or_a_missing_line_is_never_read_as_zero():
    text = report({"SetText": 100}).replace("calls_total=100", "calls_total=101")
    with pytest.raises(MeasureError, match="add up"):
        calls.parse_report(text)
    with pytest.raises(MeasureError, match="msg_bytes_total"):
        calls.parse_report(report({"SetText": 1}).replace("msg_bytes_total=200\n", ""))
    with pytest.raises(MeasureError, match="twice"):
        calls.parse_report(report({"SetText": 1}) + "msgs_total=3\n")
    with pytest.raises(MeasureError, match="not a number"):
        calls.parse_report(report({"SetText": 1}).replace("msgs_total=10", "msgs_total=n/a"))


def test_combine_counts_per_minute_and_a_message_once_more():
    d = calls.parse_report(report({"SetText": 1000}, msgs=10, nbytes=200))
    r = calls.parse_report(report({"Show": 500}, msgs=5, nbytes=100))
    m = calls.combine(d, r)
    assert (m["calls_driver"], m["calls_rider"], m["msg_bytes"], m["msgs"]) == (101.0, 50.5, 30.0, 1.5)
    assert m["calls_by_role"] == {"driver": {"SetText": 1000}, "rider": {"Show": 500}}


def test_sites_and_hot_lines():
    text = "\n".join([
        "site Wuber/Theme/Tokens.lua:2=300 | SetText 200, GetText 100",
        "site Wuber/Theme/Tokens.lua:5=40 | Show 40",
        "site Wuber/Theme/Tokens.lua:9=70 | rawget 50, Hide 20",
        "site Wuber/Theme/Tokens.lua:11=8 | rawget 8",
        "site Wuber/UI/Kit.lua:2=999 | Hide 999",
        "msgsite Wuber/Theme/Tokens.lua:5=20 | WUBER 20"])
    found = calls.parse_sites(text, "Wuber/Theme/Tokens.lua")
    assert found["calls"][2] == {"n": 300, "by": {"SetText": 200, "GetText": 100}} and 2 not in found["msgs"]
    hot = {"calls": [{"line": 2, "per_minute": 30.0, "by": [["SetText", 20.0], ["GetText", 10.0]]}],
           "msgs": [{"line": 5, "per_minute": 2.0, "by": []}]}
    lines = calls.hot_lines(hot, "local a\nfunction T.Do(fs)\n\n\nlocal function send()\n")
    assert lines == ["- the function starting at line 2 `function T.Do(fs)`: 30 game calls a minute (SetText 20, GetText 10)",
                     "- the function starting at line 5 `local function send()`: 2 addon messages a minute"]
    assert calls.hot_lines(None, "x") == []
    spots = calls._hot_one([text], "Wuber/Theme/Tokens.lua")
    assert [(r["line"], r["per_minute"]) for r in spots["calls"]] == [(2, 30.0), (5, 4.0), (9, 2.0)]
    assert spots["calls"][2]["by"] == [["Hide", 2.0]] and spots["msgs"] == [{"line": 5, "per_minute": 2.0, "by": [["WUBER", 2.0]]}]


# ---- deciding

def base(**over):
    m = {"calls_driver": 10000.0, "calls_rider": 5000.0, "msg_bytes": 300.0, "msgs": 10.0, "own_kb": [1000, 800],
         "held": [70000, 80000], "errors": 0, "calls_by_role": {"driver": {"SetText": 6000, "GetText": 4000},
                                                                  "rider": {"Show": 5000}},
         "screens_calls": {"SetPoint": 10, "SetText": 10, "SetSize": 10, "measure": 10, "Show": 10, "Hide": 10}}
    m.update(over)
    return m


NO_WOBBLE = {"calls_driver": 0, "calls_rider": 0, "msg_bytes": 0, "msgs": 0}


def test_3_percent_fewer_calls_in_one_session_keeps():
    v = calls.verdict(goal(), base(), base(calls_driver=9700.0), NO_WOBBLE)
    assert v["keep"] and "calls_driver 10000 -> 9700" in v["why"]
    assert calls.verdict(goal(), base(), base(calls_rider=4850.0), NO_WOBBLE)["keep"]


def test_less_than_1_percent_is_put_back():
    # (12 Dec 2026: the bar was 3%; the maintainer lowered it to 1%, report 5059)
    v = calls.verdict(goal(), base(), base(calls_driver=9901.0), NO_WOBBLE)
    assert not v["keep"] and "no session's calls lower by 1%" in v["why"]
    assert calls.verdict(goal(), base(), base(calls_driver=9899.0), NO_WOBBLE)["keep"]


def test_5_percent_fewer_message_bytes_keeps():
    assert calls.verdict(goal(), base(), base(msg_bytes=285.0), NO_WOBBLE)["keep"]
    assert not calls.verdict(goal(), base(), base(msg_bytes=286.0), NO_WOBBLE)["keep"]


@pytest.mark.parametrize("key,value", [("calls_rider", 5000.1), ("msg_bytes", 301.0), ("msgs", 10.1)])
def test_any_score_that_rises_puts_it_back(key, value):
    v = calls.verdict(goal(), base(), base(calls_driver=9000.0, **{key: value}), NO_WOBBLE)
    assert not v["keep"] and key in v["why"] and "rose" in v["why"]


@pytest.mark.parametrize("over,word", [
    ({"errors": 1}, "fake_game_errors"),
    ({"own_kb": [1011, 800]}, "own garbage"),
    ({"held": [70000, 80101]}, "memory held"),
    ({"screens_calls": {"SetPoint": 11, "SetText": 10, "SetSize": 10, "measure": 10, "Show": 10, "Hide": 10}}, "screens SetPoint"),
])
def test_guards(over, word):
    v = calls.verdict(goal(), base(), base(calls_driver=9000.0, **over), NO_WOBBLE)
    assert not v["keep"] and word in v["why"]


def test_guards_allow_their_margin():
    assert calls.verdict(goal(), base(), base(calls_driver=9000.0, own_kb=[1010, 808], held=[70100, 80000]), NO_WOBBLE)["keep"]


def test_counts_that_differ_between_two_untouched_runs_are_too_noisy():
    v = calls.verdict(goal(), base(), base(calls_driver=9000.0), dict(NO_WOBBLE, calls_rider=1))
    assert not v["keep"] and "too noisy" in v["why"]


def test_judge_needs_both_runs_of_the_change_to_agree():
    b = {"runs": [base(), base()]}
    good = {"runs": [base(calls_driver=9000.0), base(calls_driver=9000.0)]}
    got = calls.judge(goal(), b, good)
    assert got["keep"] and got["scores"]["calls_driver"] == {"untouched": 10000.0, "variant": 9000.0}
    bad = {"runs": [base(calls_driver=9000.0), base(calls_driver=9001.0)]}
    got = calls.judge(goal(), b, bad)
    assert not got["keep"] and "then" in got["why"]


def test_judge_refuses_untouched_runs_with_errors():
    with pytest.raises(MeasureError):
        calls.judge(goal(), {"runs": [base(errors=1), base()]}, {"runs": [base(), base()]})


# ---- the CI steps pick the scorer by the goal

def test_ci_uses_the_calls_scorer_for_goal_2(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with open(os.path.join(HERE, "goals.json"), encoding="utf-8") as fh:
        (tmp_path / "goals.json").write_text(fh.read(), encoding="utf-8")
    (tmp_path / "variant").mkdir()
    (tmp_path / "variant" / "meta.json").write_text(json.dumps(
        {"id": "b1", "goal": "calls-and-messages", "file": "Wuber/Theme/Tokens.lua", "idea": "x"}))
    seen = []
    monkeypatch.setattr(calls, "measure_tree", lambda tree, targets=None: seen.append((tree, targets)) or {"runs": []})
    ci.measure_tree("base")
    ci.measure_tree("variant")
    files = [f["path"] for f in goal()["files"]]
    assert seen[0] == (os.path.join("work", "base"), files)
    assert sorted(seen[1:]) == [(os.path.join("work", "base"), None), (os.path.join("work", "variant"), None)]
    assert json.loads((tmp_path / "out" / "measure-base-here.json").read_text()) == {"runs": []}
    assert json.loads((tmp_path / "out" / "measure-base.json").read_text()) == {"runs": []}
    (tmp_path / "variant" / "base.json").write_text(json.dumps({"runs": [base(), base()]}))
    (tmp_path / "out" / "measure-variant.json").write_text(json.dumps({"runs": [base(calls_rider=4000.0)] * 2}))
    (tmp_path / "out" / "measure-base-here.json").unlink()
    ci.numbers()
    got = json.loads((tmp_path / "out" / "numbers.json").read_text())
    assert got["keep"] and "calls_rider" in got["why"]
    # the untouched tree counted in the same job wins over the cached one
    (tmp_path / "out" / "measure-base-here.json").write_text(json.dumps({"runs": [base(calls_rider=4030.0)] * 2}))
    ci.numbers()
    got = json.loads((tmp_path / "out" / "numbers.json").read_text())
    assert not got["keep"] and got["scores"]["calls_rider"]["untouched"] == 4030.0


# ---- calls.lua against a real Wuber tree (only where one is named: WUBER_TREE and WUBER_LUA)

def test_calls_lua_patch_points_exist_once_in_the_trees_perf_audit():
    tree = os.environ.get("WUBER_TREE")
    if not tree:
        pytest.skip("WUBER_TREE is not set")
    with open(os.path.join(tree, "tools", "perf-audit.lua"), encoding="utf-8") as fh:
        text = fh.read()
    for point in ("\tfunction acct.start()\n", "\tfunction acct.stop()\n",
                  "if was and name and acct.counting then calls[name] = calls[name] + 1 end"):
        assert text.count(point) == 1, point


def test_calls_lua_counts_the_same_twice(tmp_path):
    tree, lua = os.environ.get("WUBER_TREE"), os.environ.get("WUBER_LUA")
    if not tree or not lua:
        pytest.skip("WUBER_TREE or WUBER_LUA is not set")
    got = []
    for n in range(2):
        out = str(tmp_path / ("r%d.txt" % n))
        subprocess.run([lua, calls.TOOL, "--role", "driver", "--minutes", "1", "--out", out], cwd=tree, check=True,
                       capture_output=True)
        with open(out, encoding="utf-8") as fh:
            got.append(calls.parse_report(fh.read()))
    counts = [{k: g[k] for k in ("game_calls", "calls", "msgs", "msg_bytes", "errors")} for g in got]
    assert counts[0] == counts[1] and got[0]["game_calls"] > 0 and got[0]["errors"] == 0  # (kb_end may wobble by 1 KB)
