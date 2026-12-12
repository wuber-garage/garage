"""Goal 3's scorer (desync): reading desync.lua's reports, joining them, and deciding keep or put back."""
import copy
import json
import os
import subprocess

import pytest

from driver import loop, prompting
from scorer import ci, desync
from scorer.measure import MeasureError

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def goals():
    with open(os.path.join(HERE, "goals.json"), encoding="utf-8") as fh:
        return json.load(fh)


def goal():
    return next(g for g in goals()["goals"] if g["id"] == "desync")


def line(mix, n, kinds="ok", extra=""):
    return "session %s %d %s | rider=done driver=nil | request=ok group=ok | %s | " % (mix, n, kinds, extra)


def report(mix="reload", sessions=None, built=None, wire=("WUBER:R:8", "WUBER:A:5"), faults=None):
    sessions = sessions or [line(mix, 1), line(mix, 2, "paid_lost", "reload:driver@land")]
    kinds = dict.fromkeys(desync.KINDS, 0)
    bad = 0
    for s in sessions:
        ks = desync.session_kinds(s)
        bad += 1 if ks else 0
        for k in ks:
            kinds[k] += 1
    unbuilt = sum(1 for s in sessions if " unbuilt " in s)
    out = ["mix=" + mix, "sessions_total=%d" % len(sessions),
           "sessions_built=%d" % (built if built is not None else len(sessions) - unbuilt), "bad_total=%d" % bad]
    out += ["bad_%s=%d" % (k, kinds[k]) for k in desync.KINDS]
    out += ["faults_%s=%d" % (f, (faults or {}).get(f, 0)) for f in desync.FAULTS]
    out += ["wire %s=3" % w for w in wire]
    return "\n".join(out + sessions) + "\n"


def measurement(bad=40, built=560, kinds=None, wire=("WUBER:R:8",), unbuilt=0, bad_sessions=None):
    kinds = kinds or {"paid_lost": bad}
    return {"built": built, "total": built + unbuilt, "unbuilt": unbuilt, "bad": bad,
            "per_1000": desync.per_1000(bad, built), "kinds": dict(dict.fromkeys(desync.KINDS, 0), **kinds),
            "wire": list(wire), "bad_sessions": bad_sessions or {"reload %d" % i: "paid_lost" for i in range(bad)},
            "by_mix": {"reload": {"built": built, "bad": bad}}, "classes": {"driver reload or logout": bad},
            "faults": dict.fromkeys(desync.FAULTS, 0)}


# ---- reading

def test_a_report_is_read_with_its_sessions_kinds_and_message_shapes():
    r = desync.parse_report(report())
    assert (r["mix"], r["total"], r["built"], r["bad"]) == ("reload", 2, 2, 1)
    assert r["kinds"]["paid_lost"] == 1 and r["kinds"]["stuck"] == 0
    assert r["wire"] == {"WUBER:R:8": 3, "WUBER:A:5": 3}
    assert set(r["sessions"]) == {"reload 1", "reload 2"}


def test_a_missing_doubled_or_wrong_line_is_never_read_as_zero():
    with pytest.raises(MeasureError, match="bad_stuck"):
        desync.parse_report(report().replace("bad_stuck=0\n", ""))
    with pytest.raises(MeasureError, match="twice"):
        desync.parse_report(report() + "bad_total=1\n")
    with pytest.raises(MeasureError, match="not a number"):
        desync.parse_report(report().replace("bad_total=1", "bad_total=?"))
    with pytest.raises(MeasureError, match="session lines"):
        desync.parse_report(report().replace(line("reload", 1), ""))
    with pytest.raises(MeasureError, match="end badly"):
        desync.parse_report(report().replace("bad_total=1", "bad_total=0"))
    with pytest.raises(MeasureError, match="mix"):
        desync.parse_report(report().replace("mix=reload\n", ""))


def test_session_kinds_and_what_set_a_bad_session_off():
    assert desync.session_kinds(line("drop", 3)) == []
    assert desync.session_kinds("session drop 3 unbuilt the hunt could not build it") == []
    assert desync.session_kinds(line("drop", 3, "driver_only,paid_lost")) == ["driver_only", "paid_lost"]
    assert desync.classify(line("mixed", 1, "paid_lost", "logout:rider@land drop:WUBER:R")) == "rider reload or logout"
    assert desync.classify(line("drop", 1, "paid_lost", "drop:WUBER:R drop:WUBER:R")) == "request lost"
    assert desync.classify(line("drop", 1, "stuck", "drop:WUBERT:PAID")) == "lost crew message"
    assert desync.classify(line("late", 1, "stuck", "late:WUBER:S")) == "late or doubled reply"
    assert desync.trigger(line("reload", 1, "paid_lost", "logout:rider@land")) == "a logout of the rider after the land step"
    assert desync.trigger(line("reload", 1, "paid_lost", "reload:driver@pay")) == "a /reload of the driver after the pay step"


def test_combine_joins_the_parts_and_refuses_a_session_played_twice():
    a = desync.parse_report(report("reload"))
    b = desync.parse_report(report("drop", [line("drop", 1, "driver_only", "drop:WUBER:R"), line("drop", 2)],
                                   wire=("WUBER:Q:3",)))
    m = desync.combine([a, b])
    assert (m["built"], m["bad"], m["per_1000"], m["unbuilt"]) == (4, 2, 500.0, 0)
    assert m["kinds"]["paid_lost"] == 1 and m["kinds"]["driver_only"] == 1
    assert m["by_mix"] == {"reload": {"built": 2, "bad": 1}, "drop": {"built": 2, "bad": 1}}
    assert m["wire"] == ["WUBER:A:5", "WUBER:Q:3", "WUBER:R:8"]
    assert m["bad_sessions"] == {"reload 2": "paid_lost", "drop 1": "driver_only"}
    assert m["classes"] == {"driver reload or logout": 1, "request lost": 1}
    assert m["triggers"] == {"a /reload of the driver after the land step -> paid_lost": 1, "request lost -> driver_only": 1}
    with pytest.raises(MeasureError, match="twice"):
        desync.combine([a, a])


def test_an_unbuilt_session_is_counted_apart():
    r = desync.parse_report(report("dup", [line("dup", 1), "session dup 2 unbuilt hunt core failed"]))
    m = desync.combine([r])
    assert (m["built"], m["unbuilt"], m["bad"]) == (1, 1, 0)


def test_the_plan_is_cut_into_parts_that_cover_every_session_once():
    parts = list(desync.chunks((("reload", 45), ("dup", 20)), 20))
    assert parts == [("reload", 1, 20), ("reload", 21, 20), ("reload", 41, 5), ("dup", 1, 20)]
    total = sum(n for _, n in desync.PLAN)
    assert sum(c for _, _, c in desync.chunks()) == total == 580


def test_a_tree_that_plays_differently_the_second_time_is_not_trusted(monkeypatch):
    calls = []

    def fake_run(tree, mix, first, count):
        calls.append((mix, first, count))
        n = sum(1 for c in calls if c == (mix, first, count))
        sessions = [line(mix, i, "ok" if n == 1 else "stuck") for i in range(first, first + count)]
        return desync.parse_report(report(mix, sessions))

    monkeypatch.setattr(desync, "_run", fake_run)
    with pytest.raises(MeasureError, match="not repeatable"):
        desync.measure_tree("tree", procs=1, plan=(("reload", 20),))


def test_measure_tree_plays_the_plan_and_the_again_part(monkeypatch):
    def fake_run(tree, mix, first, count):
        return desync.parse_report(report(mix, [line(mix, i, "paid_lost" if i % 10 == 0 else "ok")
                                                for i in range(first, first + count)]))

    monkeypatch.setattr(desync, "_run", fake_run)
    m = desync.measure_tree("tree", procs=2)
    assert m["built"] == 580 and m["bad"] == 58 and m["per_1000"] == 100.0 and m["again"] == 40


# ---- deciding

def test_a_cut_of_20_percent_is_kept_and_19_is_not():
    g = goal()
    assert desync.verdict(g, measurement(40), measurement(32))["keep"]
    v = desync.verdict(g, measurement(40), measurement(33))
    assert not v["keep"] and "not 20% fewer" in v["why"]


def test_a_new_kind_of_bad_ending_is_refused_even_with_fewer_bad_sessions():
    v = desync.verdict(goal(), measurement(40), measurement(10, kinds={"paid_lost": 9, "stuck": 1}))
    assert not v["keep"] and "new kind" in v["why"] and "stuck 1" in v["why"]


def test_more_lua_errors_are_refused():
    v = desync.verdict(goal(), measurement(40, kinds={"paid_lost": 39, "error": 1}),
                       measurement(10, kinds={"paid_lost": 8, "error": 2}))
    assert not v["keep"] and "Lua errors" in v["why"]


def test_sessions_that_can_no_longer_be_played_are_refused():
    v = desync.verdict(goal(), measurement(40), measurement(5, built=500, unbuilt=60))
    assert not v["keep"] and "fewer sessions" in v["why"]


def test_a_new_message_shape_is_refused():
    v = desync.verdict(goal(), measurement(40), measurement(5, wire=("WUBER:R:8", "WUBER:R:9")))
    assert not v["keep"] and "WUBER:R:9" in v["why"]


def test_nothing_to_win_when_the_untouched_tree_ends_nothing_badly():
    v = desync.verdict(goal(), measurement(0, kinds={}), measurement(0, kinds={}))
    assert not v["keep"] and "nothing to win" in v["why"]


def test_judge_gives_the_scores_the_scoreboard_shows():
    got = desync.judge(goal(), measurement(40), measurement(20))
    assert got["keep"]
    assert got["scores"] == {"bad_per_1000": {"untouched": 71.4, "variant": 35.7},
                             "bad_sessions": {"untouched": 40, "variant": 20}}
    assert loop.gain(got["scores"]) > 0


def test_ci_numbers_judges_desync_against_the_untouched_tree_of_the_same_job(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    g = goals()
    (tmp_path / "goals.json").write_text(json.dumps(g))
    (tmp_path / "variant").mkdir()
    (tmp_path / "out").mkdir()
    rel = goal()["files"][0]["path"]
    (tmp_path / "variant" / "meta.json").write_text(json.dumps({"id": "v", "goal": "desync", "file": rel}))
    (tmp_path / "variant" / "base.json").write_text(json.dumps(measurement(100)))
    (tmp_path / "out" / "measure-variant.json").write_text(json.dumps(measurement(30)))
    with pytest.raises(SystemExit, match="untouched"):
        ci.numbers()  # no same-job count: no verdict rather than a guess from the cached one
    (tmp_path / "out" / "measure-base-here.json").write_text(json.dumps(measurement(35)))
    ci.numbers()
    got = json.loads((tmp_path / "out" / "numbers.json").read_text())
    assert not got["keep"] and got["scores"]["bad_sessions"] == {"untouched": 35, "variant": 30}


def test_ci_measure_runs_the_desync_scorer_for_a_desync_goal(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "goals.json").write_text(json.dumps(goals()))
    (tmp_path / "variant").mkdir()
    rel = goal()["files"][0]["path"]
    (tmp_path / "variant" / "meta.json").write_text(json.dumps({"id": "v", "goal": "desync", "file": rel}))
    seen = []
    monkeypatch.setattr(desync, "measure_tree", lambda tree: seen.append(tree) or measurement(40))
    ci.measure_tree("base")
    base = json.loads((tmp_path / "out" / "measure-base.json").read_text())
    assert seen == [os.path.join("work", "base")] and set(base["hot"]) == {f["path"] for f in goal()["files"]}
    ci.measure_tree("variant")
    assert seen[1:] == [os.path.join("work", "base"), os.path.join("work", "variant")]
    assert (tmp_path / "out" / "measure-base-here.json").exists() and (tmp_path / "out" / "measure-variant.json").exists()


# ---- goals.json, the prompt and the loop

def test_goal_3_is_ready_with_a_trial_like_goal_2s():
    g = goal()
    assert g["state"] == "ready" and g["scorer"] == "desync" and g["prompt"] == "prompt-desync.md"
    t = g["trial"]
    assert t["move_on_after_rejects_in_a_row"] == 50 and "stop_after_rejects_in_a_row" not in t
    assert t["tries"] >= 200
    assert g["keep_if"]["bad_sessions_lower_by_pct"] == 20
    assert g["guards"]["suite"] and g["guards"]["seen_by_players"]


def test_goal_3_files_are_allowed_different_and_have_their_own_tests_and_failure_kinds():
    g = goal()
    paths = [f["path"] for f in g["files"]]
    assert 4 <= len(paths) <= 12 and len(set(paths)) == len(paths)
    never = [n for n in g["never_files"] if n.startswith("Wuber/")]
    for f in g["files"]:
        assert f["own_tests"]["kind"] == "files" and f["own_tests"]["value"]
        assert f["handles"] and "failure_kinds" in f
        for n in never:
            assert not (f["path"] == n or (n.endswith("/**") and f["path"].startswith(n[:-2]))), f["path"]
    assert set(paths) <= set(desync.FILE_ROLES) and set(paths) <= set(desync.FILE_CLASSES)


def test_goal_3_prompt_page_has_the_rules():
    with open(os.path.join(HERE, goal()["prompt"]), encoding="utf-8") as fh:
        page = fh.read()
    for words in ("Lua 5.1", "No new globals", "never change any message's format or meaning", "older versions",
                  "IDEA: none", "<<<<<<< OLD", "20%"):
        assert words in page, words


def test_the_base_key_of_goal_3_follows_its_own_scorer(tmp_path):
    g = goals()
    d = loop.Driver({"state_dir": str(tmp_path)}, repo=HERE)
    calls_goal = next(x for x in g["goals"] if x["id"] == "calls-and-messages")
    k3 = d.base_key(g, "Wuber/Net/Rides.lua", goal())
    assert k3 != d.base_key(g, "Wuber/Net/Rides.lua", calls_goal)
    assert k3 == d.base_key(g, "Wuber/Net/Rides.lua", goal())


def test_the_prompt_for_a_goal_3_file_carries_the_measured_failure_kinds(tmp_path):
    cfg = {"state_dir": str(tmp_path), "source_tree": str(tmp_path / "src")}
    rel = "Wuber/Net/Rides.lua"
    os.makedirs(os.path.dirname(os.path.join(cfg["source_tree"], rel)))
    with open(os.path.join(cfg["source_tree"], rel), "w", encoding="utf-8") as fh:
        fh.write("local _, W = ...\n")
    d = loop.Driver(cfg, repo=HERE)
    base = measurement(40)
    base["triggers"] = {"a logout of the rider after the land step -> paid_lost": 30, "request lost -> stuck": 10}
    base["hot"] = desync.hot_spots(base, [rel])
    prompt, source = d.make_prompt({"path": rel}, loop.fresh_state(), goal(), base)
    assert "whole rides between a rider and a driver window" in prompt
    assert "40 of 560 sessions ended badly" in prompt
    assert "this file handles: rider side of a ride" in prompt
    assert "40 of the untouched tree's 40 bad sessions were set off by: driver reload or logout" in prompt
    assert "handled in this file: 30 x a logout of the rider after the land step -> paid_lost" in prompt
    assert "handled in this file: 10 x request lost" not in prompt
    # the file's best version so far: this folder's kept winner of it when there is one, else the source copy
    assert source == prompting.current_text(HERE, cfg["source_tree"], rel)


# ---- desync.lua against a real Wuber tree (only where one is named: WUBER_TREE and WUBER_LUA)

def test_desync_lua_plays_the_same_sessions_the_same_way_twice(tmp_path):
    tree, lua = os.environ.get("WUBER_TREE"), os.environ.get("WUBER_LUA")
    if not tree or not lua:
        pytest.skip("WUBER_TREE or WUBER_LUA is not set")
    got = []
    for n in range(2):
        out = str(tmp_path / ("r%d.txt" % n))
        subprocess.run([lua, desync.TOOL, "--mix", "mixed", "--first", "1", "--sessions", "2", "--out", out], cwd=tree,
                       check=True, capture_output=True)
        with open(out, encoding="utf-8") as fh:
            got.append(desync.parse_report(fh.read()))
    assert got[0]["sessions"] == got[1]["sessions"] and got[0]["built"] == 2
    assert got[0]["wire"] and sum(got[0]["faults"].values()) > 0
