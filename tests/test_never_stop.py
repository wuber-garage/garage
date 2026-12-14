"""Nothing ends the loop but the maintainer's flags: quota, sign-in, failed runs, GitHub down, errors and reached
limits become waits; the watchdog brings a dead loop back."""
import json
import os

import pytest

from driver import loop, watchdog

from test_driver import config


class End(Exception):
    pass


def make(tmp_path, errors, **cfg):
    """A loop whose rounds raise the given errors in turn, then the pause flag appears."""
    waits = []
    (tmp_path / "repo").mkdir(exist_ok=True)
    d = loop.Driver(config(tmp_path, flags_dir=str(tmp_path / "flags"), **cfg), repo=str(tmp_path / "repo"),
                    run=lambda cmd, **kw: (0, "", ""), sleep=lambda s: None, log=lambda m: None)
    rounds, left = [], list(errors)

    def one_try():
        rounds.append(1)
        if not left:
            (tmp_path / "pause.flag").write_text("")
            return
        e = left.pop(0)
        if e:
            raise e

    real = d.note_waiting

    def note(why, seconds):
        waits.append((str(why), seconds))
        real(why, seconds)

    d.one_try, d.note_waiting = one_try, note
    return d, rounds, waits


def test_every_halt_becomes_a_growing_wait(tmp_path):
    errors = [loop.Stop("git push failed: could not resolve host"), loop.Stop("3 runs in a row gave no verdict"),
              OSError("network"), ValueError("bad json")] + [loop.Stop("no coding agent gave an answer")] * 4
    d, rounds, waits = make(tmp_path, errors)
    assert d.loop() == 0
    assert len(rounds) == len(errors) + 1
    assert [s for _, s in waits] == [60, 120, 240, 480, 960, 1800, 1800, 1800]
    assert "network" in waits[2][0]


def test_a_good_round_resets_the_wait(tmp_path):
    d, _, waits = make(tmp_path, [loop.Stop("a"), None, loop.Stop("b")])
    d.loop()
    assert [s for _, s in waits] == [60, 60]


def test_a_given_up_change_is_set_aside_not_retried_for_ever(tmp_path):
    d, _, _ = make(tmp_path, [loop.Skip("the scrub check refused the suite commit")])
    d.save_state(dict(loop.fresh_state(), pending={"phase": "suite", "goal": "g", "items": [{"id": "v1"}]}))
    d.loop()
    state = d.load_state()
    assert state["pending"] is None and state["parked"][0]["items"][0]["id"] == "v1"


def test_a_failed_scoring_run_three_times_is_a_wait_not_an_end(tmp_path):
    d, _, waits = make(tmp_path, [])
    state = dict(loop.fresh_state(), broken_in_a_row=3)
    seen = []

    def one_try():
        if seen:
            (tmp_path / "pause.flag").write_text("")
            return
        seen.append(1)
        d.check_broken(state)

    d.one_try = one_try
    assert d.loop() == 0 and "no verdict" in waits[0][0]


def test_the_pause_flag_still_ends_a_wait(tmp_path):
    d, rounds, _ = make(tmp_path, [loop.Stop("x")] * 3)
    d.sleep = lambda s: (tmp_path / "pause.flag").write_text("")
    assert d.loop() == 0 and len(rounds) == 1


def test_once_still_ends_on_a_halt(tmp_path):
    d, _, waits = make(tmp_path, [loop.Stop("x")])
    assert d.loop(once=True) == 0 and not waits and d.load_state()["stopped"]["why"] == "x"


@pytest.mark.parametrize("flag", ["garage-quota.flag", "garage-relogin.flag"])
def test_pi_down_waits_until_it_answers_then_goes_on(tmp_path, flag):
    (tmp_path / "flags").mkdir()
    (tmp_path / "flags" / flag).write_text("x\n")
    d, rounds, waits = make(tmp_path, [])
    answers = [False, False, True]

    def probe():
        assert not rounds  # no idea is asked for while Pi is down
        return answers.pop(0)

    d.probe_pi = probe
    d.loop()
    assert rounds and not (tmp_path / "flags" / flag).exists()
    assert [s for _, s in waits] == [60, 120, 240]
    assert os.listdir(str(tmp_path / "flags" / "_to_delete"))


def test_a_fake_quota_error_halts_the_round_and_sets_pi_down(tmp_path):
    d, _, _ = make(tmp_path, [])
    with pytest.raises(loop.Stop):
        d.halt("garage-quota.flag", "monthly allowance reached")
    assert d.pi_down == "garage-quota.flag"


def test_github_down_does_not_use_up_the_wait_for_a_run(tmp_path):
    d, _, waits = make(tmp_path, [], poll_seconds=60, score_timeout_seconds=120)
    looks = []

    def run(cmd, **kw):
        looks.append(1)
        return (1, "", "dial tcp: no such host") if len(looks) <= 5 else (0, "[]", "")

    d.run = run
    assert d.wait_for_score("o", "variant/v", "sha", "v") is None
    assert len(looks) == 7  # five unanswered looks, then the two the time limit allows
    assert len(waits) == 5 and "GitHub" in waits[0][0]


def goals_file(tmp_path, move_on=True):
    trial = {"tries": 2, "max_kept": 9, "stop_after_rejects_in_a_row": 9}
    if move_on:
        trial["move_on_after_rejects_in_a_row"] = 9
    goals = {"goals": [{"id": "g", "priority": 1, "state": "ready", "files": [{"path": "a"}], "trial": trial}]}
    (tmp_path / "repo").mkdir(exist_ok=True)
    (tmp_path / "repo" / "goals.json").write_text(json.dumps(goals))
    return goals


@pytest.mark.parametrize("move_on", [True, False])
def test_reached_caps_start_the_next_trial(tmp_path, move_on):
    goals = goals_file(tmp_path, move_on)
    d, _, _ = make(tmp_path, [])
    state = dict(loop.fresh_state(), goal="g", tries=2, files={"a": {
        "kept": 1, "rejects_in_a_row": 6, "added": 3, "ideas": ["i"], "done": True}})
    d.save_state(state)
    seen = []

    def one_try():
        s = d.load_state()
        if seen:
            (tmp_path / "pause.flag").write_text("")
            return
        try:
            loop.next_target(goals, s)
        except loop.Stop:
            d.save_state(s)
            seen.append(1)
            raise

    d.one_try = one_try
    d.loop()
    s = d.load_state()
    assert (s["tries"], s["exhausted"], s["trial_number"]) == (0, {}, 2)
    assert s["files"]["a"] == {"kept": 0, "rejects_in_a_row": 0, "added": 3, "ideas": ["i"], "done": False}
    assert loop.next_target(goals, s)[0]["id"] == "g"


def dog(tmp_path, running, now):
    started = []
    cfg = config(tmp_path, watchdog={"start": ["start.cmd"]})
    os.makedirs(cfg["state_dir"], exist_ok=True)
    w = watchdog.Watchdog(cfg, start=started.append, running=lambda: running[0], clock=lambda: now[0],
                          log=lambda m: None)
    return w, started


def test_the_watchdog_starts_a_dead_loop_but_not_in_a_hurry(tmp_path):
    running, now = [False], [1000.0]
    w, started = dog(tmp_path, running, now)
    assert w.tick() == ["loop"] and started == [["start.cmd"]]
    now[0] += 30
    assert w.tick() == []
    now[0] += 70
    assert w.tick() == ["loop"]
    running[0], now[0] = True, now[0] + 500
    assert w.tick() == []


def test_the_watchdog_leaves_a_flagged_loop_alone(tmp_path):
    w, started = dog(tmp_path, [False], [0.0])
    (tmp_path / "pause.flag").write_text("")
    assert w.tick() == [] and not started


def test_the_run_lock_tells_a_dead_loop_from_a_live_one(tmp_path):
    held = watchdog.try_lock(str(tmp_path / "run.lock"))
    assert watchdog.loop_running(str(tmp_path))
    held.close()
    assert not watchdog.loop_running(str(tmp_path))
