"""Goal 2 is ready, the memory goal is done, and a used-up goal moves the loop on to the next ready goal."""
import copy
import json
import os

import pytest

from driver import loop, prompting

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PENDING = {"id": "v1", "goal": "calls-and-messages", "file": "Wuber/Theme/Tokens.lua", "idea": "skip a SetText",
           "sha": "abc", "added": 0}


def real_goals():
    with open(os.path.join(HERE, "goals.json"), encoding="utf-8") as fh:
        return json.load(fh)


def ui_ready_goals():
    """The real goals with goal 5 (ui-simple) ready again: the goal order's mechanics, apart from its 12 Dec pause."""
    g = real_goals()
    by_id(g, "ui-simple")["state"] = "ready"
    return g


def by_id(g, gid):
    return next(x for x in g["goals"] if x["id"] == gid)


def two_ready():
    """Goal 2 ready and a made-up goal 3 ready too, with two files each."""
    g = copy.deepcopy(real_goals())
    calls = by_id(g, "calls-and-messages")
    calls["files"] = calls["files"][:2]
    d = by_id(g, "desync")
    d.update(state="ready", trial=copy.deepcopy(calls["trial"]), files=[{"path": "Wuber/X.lua"}, {"path": "Wuber/Y.lua"}])
    return g


def reject(state, goal, n, file=None):
    for _ in range(n):
        loop.record(state, goal, dict(PENDING, file=file or goal["files"][0]["path"]), "reject", "no")


# ---- goals.json

def test_memory_is_done_with_its_history_and_goal_2_is_ready():
    g = real_goals()
    mem, calls = by_id(g, "memory"), by_id(g, "calls-and-messages")
    assert mem["state"] == "done" and mem["files"] and mem["trial"]
    assert calls["state"] == "ready" and calls["scorer"] == "calls"
    t = calls["trial"]
    assert t["move_on_after_rejects_in_a_row"] == 50 and "stop_after_rejects_in_a_row" not in t
    assert t["tries"] >= 200


def test_goal_2_files_are_8_to_24_different_allowed_files_with_their_own_tests():
    calls = by_id(real_goals(), "calls-and-messages")
    paths = [f["path"] for f in calls["files"]]
    assert 8 <= len(paths) <= 24 and len(set(paths)) == len(paths)
    for f in calls["files"]:
        assert f["own_tests"]["kind"] == "files" and f["own_tests"]["value"]
        assert os.path.join("tests") not in f["path"]
    never = [n for n in calls["never_files"] if n.startswith("Wuber/")]
    for p in paths:
        for n in never:
            assert not (p == n or (n.endswith("/**") and p.startswith(n[:-2]))), p


def test_goal_2_has_its_own_prompt_page_and_rules():
    calls = by_id(real_goals(), "calls-and-messages")
    with open(os.path.join(HERE, calls["prompt"]), encoding="utf-8") as fh:
        page = fh.read()
    for words in ("no change at all", "No new globals", "Lua 5.1", "IDEA: none", "<<<<<<< OLD"):
        assert words in page
    assert calls["keep_if"]["calls_lower_by_pct"] == 1 and calls["keep_if"]["or_msg_bytes_lower_by_pct"] == 5
    assert calls["guards"]["suite"] and calls["guards"]["seen_by_players"]


def test_goal_3_is_ready_goal_4_is_skipped_and_goal_5_is_ready():
    g = real_goals()
    assert by_id(g, "desync")["state"] == "ready" and by_id(g, "feature")["state"] == "skipped"
    assert "the maintainer" in by_id(g, "feature")["why"]
    ui = by_id(g, "ui-simple")
    assert ui["state"] == "skipped" and "the maintainer" in ui["why"]  # (12 Dec 2026: paused, report 5059)
    assert ui["kind"] == "visible" and ui["scorer"] == "words" and ui["prompt"] == "prompt-ui.md"
    assert ui["trial"]["move_on_after_rejects_in_a_row"] == 50


def test_goal_5_files_are_allowed_files_with_their_own_tests_and_the_gate():
    ui = by_id(real_goals(), "ui-simple")
    paths = [f["path"] for f in ui["files"]]
    assert 6 <= len(paths) <= 12 and len(set(paths)) == len(paths)
    never = [n for n in ui["never_files"] if n.startswith("Wuber/")]
    for f in ui["files"]:
        assert f["own_tests"]["kind"] == "files" and f["own_tests"]["value"]
        assert f["words_on_tour"] > 0
        for n in never:
            assert not (f["path"] == n or (n.endswith("/**") and f["path"].startswith(n[:-2]))), f["path"]
    assert "buttons/" in ui["gate_tests"]["value"] and "locale/locale_test" in ui["gate_tests"]["value"]
    assert ui["diff_rules"]["no_new_or_changed_player_text"] is False
    assert ui["keep_if"]["words_lower_by"] >= 1


def test_goal_5_has_its_own_prompt_page():
    ui = by_id(real_goals(), "ui-simple")
    with open(os.path.join(HERE, ui["prompt"]), encoding="utf-8") as fh:
        page = fh.read()
    for words in ("one", "Never remove a function", "Never change behaviour", "only get shorter", "IDEA: none",
                  "<<<<<<< OLD", "tooltip", "Lua 5.1"):
        assert words.lower() in page.lower(), words


def test_a_skipped_goal_is_passed_over_like_a_done_one():
    g = copy.deepcopy(ui_ready_goals())
    for x in g["goals"][1:3]:
        x["state"] = "done"
    goal, entry = loop.next_target(g, loop.fresh_state())
    assert goal["id"] == "ui-simple" and entry["path"] == goal["files"][0]["path"]


def test_a_skipped_goal_before_a_waiting_one_still_says_the_waiting_one_needs_building():
    g = copy.deepcopy(real_goals())
    by_id(g, "ui-simple")["state"] = "waiting"
    state = loop.fresh_state()
    loop.next_target(g, state)
    state["rejects_in_a_row"] = 50
    loop.next_target(g, state)  # goal 2 used up: on to goal 3
    state["rejects_in_a_row"] = 50
    with pytest.raises(loop.Stop, match=r"goal 3 \(desync\) used up, goal 5 \(ui-simple\) needs building"):
        loop.next_target(g, state)


def desync_waiting():
    """The real goals with goal 3 set back to waiting (a goal that still needs building after a used-up one)."""
    g = copy.deepcopy(real_goals())
    by_id(g, "desync")["state"] = "waiting"
    return g


# ---- moving on

def test_the_live_goals_start_on_goal_2():
    goal, entry = loop.next_target(real_goals(), loop.fresh_state())
    assert goal["id"] == "calls-and-messages" and entry["path"] == "Wuber/Theme/Tokens.lua"


def test_old_counters_belong_to_the_memory_goal_and_are_set_aside():
    state = loop.fresh_state()
    state.update(tries=13, rejects_in_a_row=13, files={"Wuber/Theme/Tokens.lua": {"kept": 0, "rejects_in_a_row": 8,
                 "added": 0, "ideas": ["a"], "done": True}})
    state["history"] = [{"goal": "memory"}]
    goal, entry = loop.next_target(real_goals(), state)
    assert goal["id"] == "calls-and-messages" and entry["path"] == "Wuber/Theme/Tokens.lua"
    assert (state["goal"], state["tries"], state["rejects_in_a_row"]) == ("calls-and-messages", 0, 0)
    assert state["files"] == {"Wuber/Theme/Tokens.lua": {"kept": 0, "rejects_in_a_row": 0, "added": 0, "ideas": [],
                                                         "done": False}}  # a fresh entry: memory's "done" is set aside
    assert state["past_goals"]["memory"]["tries"] == 13


def test_50_rejects_in_a_row_exhaust_the_goal_and_the_next_ready_goal_goes_on():
    g = two_ready()
    state = loop.fresh_state()
    goal, _ = loop.next_target(g, state)
    reject(state, goal, 3, goal["files"][0]["path"])  # (spread so no file is used up first)
    state["rejects_in_a_row"] = 50
    goal, entry = loop.next_target(g, state)
    assert goal["id"] == "desync" and entry["path"] == "Wuber/X.lua"
    assert state["exhausted"]["calls-and-messages"]["why"] == "50 rejects in a row"
    assert state["past_goals"]["calls-and-messages"]["rejects_in_a_row"] == 50
    assert (state["tries"], state["rejects_in_a_row"]) == (0, 0)
    assert "moving on" in state["log_lines"][0]
    assert by_id(g, "calls-and-messages")["state"] == "ready"  # goals.json's own state is not touched


def test_49_rejects_do_not_move_on():
    g = two_ready()
    state = loop.fresh_state()
    loop.next_target(g, state)
    state["rejects_in_a_row"] = 49
    assert loop.next_target(g, state)[0]["id"] == "calls-and-messages"


def test_a_used_up_goal_before_a_waiting_one_says_it_needs_building():
    g = desync_waiting()
    state = loop.fresh_state()
    loop.next_target(g, state)
    state["rejects_in_a_row"] = 50
    with pytest.raises(loop.Stop, match=r"goal 2 \(calls-and-messages\) used up, goal 3 \(desync\) needs building"):
        loop.next_target(g, state)
    assert "calls-and-messages" in state["exhausted"]
    with pytest.raises(loop.Stop, match="needs building"):  # and stays so
        loop.next_target(g, state)


def test_with_the_real_goals_a_used_up_goal_2_moves_on_to_goal_3_and_then_past_goal_4_to_goal_5():
    state = loop.fresh_state()
    loop.next_target(ui_ready_goals(), state)
    state["rejects_in_a_row"] = 50
    goal, entry = loop.next_target(ui_ready_goals(), state)
    assert goal["id"] == "desync" and entry["path"] == goal["files"][0]["path"]
    state["rejects_in_a_row"] = 50
    goal, entry = loop.next_target(ui_ready_goals(), state)
    assert goal["id"] == "ui-simple" and entry["path"] == goal["files"][0]["path"]
    assert "feature" not in state["exhausted"]
    state["rejects_in_a_row"] = 50
    with pytest.raises(loop.Stop, match=r"goal 5 \(ui-simple\) used up and no ready goal is left"):
        loop.next_target(ui_ready_goals(), state)


def test_the_live_state_moves_on_to_goal_5():
    """The loop's state as it stopped on 11 Dec 2026 (goals 2 and 3 used up): the next try is goal 5's."""
    state = loop.fresh_state()
    state["goal"] = "desync"
    state["exhausted"] = {"calls-and-messages": {"why": "every file"}, "desync": {"why": "every file"}}
    goal, entry = loop.next_target(ui_ready_goals(), state)
    assert goal["id"] == "ui-simple" and state["goal"] == "ui-simple"
    assert state["past_goals"]["desync"]["tries"] == 0


def test_12_dec_calls_goal_reopened_with_a_1_pct_bar_and_ui_paused():
    """12 Dec 2026, the maintainer: calls-and-messages again with a 1% bar; ui-simple paused. A fresh state works on calls."""
    g = real_goals()
    assert by_id(g, "calls-and-messages")["keep_if"]["calls_lower_by_pct"] == 1
    goal, _ = loop.next_target(g, loop.fresh_state())
    assert goal["id"] == "calls-and-messages"


def test_goal_5_prompt_names_the_screens_and_the_files_texts(tmp_path):
    src = tmp_path / "src"
    (src / "Wuber").mkdir(parents=True)
    (src / "Wuber" / "a.lua").write_text('local t = W.L["Nobody there? Wait a minute."]\n')
    d, _ = driver(tmp_path)
    d.cfg["source_tree"] = str(src)
    base = {"words_total": 100, "screens": 2, "screens_over_budget": 1, "shots": {"a/folded": 80, "b/folded": 20},
            "budgets": {"a/folded": [70, "Working"], "b/folded": [70, "Working"]},
            "hot": {"Wuber/a.lua": ["- this file's texts show 5 words over 1 of the tour's 2 screens"]}}
    prompt, _ = d.make_prompt({"path": "Wuber/a.lua"}, loop.fresh_state(), by_id(real_goals(), "ui-simple"), base)
    assert "shows fewer words" in prompt and "the words players see" in prompt
    assert "- 100 words over 2 screens" in prompt and "a/folded 80 of 70" in prompt
    assert "5 words over 1 of the tour's 2 screens" in prompt
    assert prompt.index("100 words") < prompt.index("The file as it is now")


def test_the_loop_stops_only_when_no_ready_goal_is_left():
    g = two_ready()
    for x in g["goals"][3:]:
        x["state"] = "done"
    state = loop.fresh_state()
    loop.next_target(g, state)
    state["rejects_in_a_row"] = 50
    assert loop.next_target(g, state)[0]["id"] == "desync"
    state["tries"] = by_id(g, "desync")["trial"]["tries"]
    with pytest.raises(loop.Stop, match=r"goal 3 \(desync\) used up and no ready goal is left"):
        loop.next_target(g, state)


def test_every_file_used_up_also_moves_on():
    g = two_ready()
    state = loop.fresh_state()
    goal, _ = loop.next_target(g, state)
    for f in goal["files"]:
        reject(state, goal, 6, f["path"])
    state["rejects_in_a_row"] = 0
    assert loop.next_target(g, state)[0]["id"] == "desync"
    assert "every file" in state["exhausted"]["calls-and-messages"]["why"]


def test_a_goal_without_move_on_still_stops_the_loop():
    g = copy.deepcopy(real_goals())
    g["goals"][0]["state"] = "ready"
    state = loop.fresh_state()
    state["rejects_in_a_row"] = 15
    with pytest.raises(loop.Stop, match="15 rejects in a row"):
        loop.next_target(g, state)
    assert not state["exhausted"]


# ---- one file per idea in a batch

def test_a_batch_of_8_takes_8_different_files():
    state = loop.fresh_state()
    goal, entries = loop.next_targets(real_goals(), state, 8)
    paths = [e["path"] for e in entries]
    assert len(paths) == 8 and len(set(paths)) == 8


def test_the_next_batch_starts_with_the_files_not_tried_yet():
    g = real_goals()
    state = loop.fresh_state()
    goal, first = loop.next_targets(g, state, 8)
    for e in first:
        loop.record(state, goal, dict(PENDING, file=e["path"]), "reject", "no")
    _, second = loop.next_targets(g, state, 8)
    untried = [f["path"] for f in goal["files"] if f["path"] not in [e["path"] for e in first]]
    assert [e["path"] for e in second][:len(untried)] == untried[:8]
    assert len({e["path"] for e in second}) == len(second)


def test_fewer_open_files_than_the_batch_never_doubles_a_file():
    g = two_ready()
    _, entries = loop.next_targets(g, loop.fresh_state(), 8)
    assert len(entries) == 2 and len({e["path"] for e in entries}) == 2


# ---- the driver

def driver(tmp_path):
    org = tmp_path / "org.txt"
    org.write_text("some-org")
    cfg = {"org_file": str(org), "pause_flags": [str(tmp_path / "pause.flag")], "state_dir": str(tmp_path / "state"),
           "source_tree": str(tmp_path), "agents": []}
    logs = []
    return loop.Driver(cfg, repo=HERE, run=lambda cmd, **kw: (0, "", ""), sleep=lambda s: None, log=logs.append), logs


def test_the_stop_reason_is_saved_for_the_status_page(tmp_path):
    d, logs = driver(tmp_path)

    def stop():
        raise loop.Stop("goal 2 (calls-and-messages) used up, goal 3 (desync) needs building")
    d.one_try = stop
    d.loop(once=True)
    assert d.load_state()["stopped"]["why"].endswith("needs building")
    d.one_try = lambda: None
    d.loop(once=True)
    assert d.load_state()["stopped"] is None


def test_ideas_of_a_retired_goal_are_dropped_not_measured(tmp_path):
    d, logs = driver(tmp_path)
    state = loop.fresh_state()
    state["pending"] = {"phase": "measure", "goal": "memory", "items": [dict(PENDING, goal="memory", id="m1")]}
    state["promising"] = [dict(PENDING, goal="memory", id="m2", scores={})]
    d.retire_stale(real_goals(), state)
    assert state["pending"] is None and state["promising"] == []
    assert [(h["id"], h["result"]) for h in state["history"]] == [("m1", "drop"), ("m2", "drop")]
    assert "retired" in state["history"][0]["why"]


def test_ideas_of_the_live_goal_stay(tmp_path):
    d, _ = driver(tmp_path)
    state = loop.fresh_state()
    state["pending"] = {"phase": "measure", "goal": "calls-and-messages", "items": [dict(PENDING)]}
    d.retire_stale(real_goals(), state)
    assert state["pending"]["items"] and not state["history"]


def test_write_batch_logs_a_used_up_goal(tmp_path):
    d, logs = driver(tmp_path)
    g = desync_waiting()
    state = loop.fresh_state()
    loop.next_target(g, state)
    state["rejects_in_a_row"] = 50
    with pytest.raises(loop.Stop, match="needs building"):
        d.write_batch("some-org", g, state)
    assert any("calls-and-messages is used up" in line for line in logs)
    assert "calls-and-messages" in d.load_state()["exhausted"]


def test_the_cached_base_measurement_is_per_goal(tmp_path):
    d, _ = driver(tmp_path)
    g = real_goals()
    rel = "Wuber/Theme/Tokens.lua"
    mem, calls = by_id(g, "memory"), by_id(g, "calls-and-messages")
    assert d.base_key(g, rel) == d.base_key(g, rel, mem)
    assert d.base_key(g, rel, calls) != d.base_key(g, rel, mem)


def test_goal_2_prompt_names_the_hot_spots(tmp_path):
    src = tmp_path / "src"
    (src / "Wuber").mkdir(parents=True)
    (src / "Wuber" / "a.lua").write_text("local x = 1\nfunction F(fs)\n  fs:SetText('a')\nend\n")
    d, _ = driver(tmp_path)
    d.cfg["source_tree"] = str(src)
    hot = {"calls": [{"line": 2, "per_minute": 120.0, "by": [["SetText", 120.0]]}], "msgs": []}
    prompt, source = d.make_prompt({"path": "Wuber/a.lua"}, loop.fresh_state(), by_id(real_goals(), "calls-and-messages"),
                                   {"runs": [], "hot": {"Wuber/a.lua": hot, "Wuber/b.lua": {"calls": [
                                       {"line": 1, "per_minute": 9.0, "by": []}], "msgs": []}}})
    assert "fewer calls into the game" in prompt
    assert "line 2 `function F(fs)`: 120 game calls a minute (SetText 120)" in prompt
    assert prompt.index("line 2") < prompt.index("The file as it is now")
    assert "line 1 " not in prompt  # another file's hot spots never go into this file's prompt
    prompt, _ = d.make_prompt({"path": "Wuber/a.lua"}, loop.fresh_state())
    assert "less garbage" in prompt and "game calls a minute" not in prompt


def test_a_prompt_page_outside_the_repository_is_refused(tmp_path):
    src = tmp_path / "src"
    (src / "Wuber").mkdir(parents=True)
    (src / "Wuber" / "a.lua").write_text("x")
    with pytest.raises(prompting.Refused):
        prompting.build_prompt(HERE, str(src), "Wuber/a.lua", page="../secrets.md")


def test_the_scoreboard_shows_the_goal_and_its_numbers():
    state = loop.fresh_state()
    goal = by_id(real_goals(), "calls-and-messages")
    loop.next_target(real_goals(), state)
    loop.record(state, goal, dict(PENDING), "reject", "no session's calls lower",
                {"calls_driver": {"untouched": 1000.5, "variant": 990.0}})
    md, js = loop.scoreboard(state)
    assert "Goal calls-and-messages: 1 tries, 0 kept." in md
    assert "| calls-and-messages | Wuber/Theme/Tokens.lua | rejected | calls_driver 1000.5, 990.0 |" in md
    assert json.loads(js)["goal"] == "calls-and-messages"
