"""Several agents at once: one file each, one shared back-off, one stop for all."""
import json
import os
import sys
import threading

import pytest

from driver import loop

FILES = ["Wuber/f%d.lua" % n for n in range(10)]
ANSWER = (0, "IDEA: none", "")
BURST = (1, "", "429 Too Many Requests: rate limit exceeded")
MONTHLY = (1, "", "429: You have reached your monthly quota for AI Ultra.")


def make(tmp_path, run, files=FILES, batch=8, parallel=8):
    repo, source = tmp_path / "repo", tmp_path / "source"
    repo.mkdir()
    (source / "Wuber").mkdir(parents=True)
    for rel in files:
        (source / rel).write_text("-- " + rel)
    (repo / "prompt.md").write_text("page")
    (repo / "goals.json").write_text(json.dumps({"goals": [{
        "id": "g", "priority": 1, "state": "ready", "files": [{"path": p} for p in files],
        "trial": {"tries": 99, "max_kept": 9, "stop_after_rejects_in_a_row": 99,
                  "per_file": {"max_kept": 3, "move_on_after_rejects_in_a_row": 5}}}]}))
    (tmp_path / "org.txt").write_text("some-org")
    cfg = {"org_file": str(tmp_path / "org.txt"), "flags_dir": str(tmp_path / "flags"),
           "pause_flags": [str(tmp_path / "pause.flag")], "state_dir": str(tmp_path / "state"),
           "source_tree": str(source), "follow_releases": False, "batch": batch, "parallel_agents": parallel,
           "agents": [{"name": "pi", "command": [sys.executable, "--provider", "google-ai-ultra", "{prompt_file}"]}]}
    sleeps = []
    d = loop.Driver(cfg, repo=str(repo), run=run, sleep=sleeps.append, log=lambda m: None)
    d.git = lambda *a, **k: "main"
    d.wait_for_quiet = lambda: None
    d.ensure_base = lambda *a: ("key", {})
    d.publish = lambda *a, **k: None
    return d, sleeps


def target(cmd):
    with open(cmd[-1], encoding="utf-8") as fh:
        return fh.read().split("Target file: ")[1].split("\n")[0]


def test_eight_agents_run_at_once_each_on_its_own_file_and_folder(tmp_path):
    together = threading.Barrier(8, timeout=20)  # breaks unless all 8 are inside a call at the same time
    seen = []

    def run(cmd, cwd=None, **kw):
        seen.append((target(cmd), cwd, os.path.dirname(cmd[-1])))
        together.wait()
        return ANSWER

    d, _ = make(tmp_path, run)
    d.one_try()
    assert sorted(s[0] for s in seen) == FILES[:8]
    assert len({s[1] for s in seen}) == 8 and all(cwd == folder for _, cwd, folder in seen)
    state = d.load_state()
    assert sorted(h["file"] for h in state["history"]) == FILES[:8]
    assert len({h["id"] for h in state["history"]}) == 8 and state["tries_today"] == 8


def test_fewer_files_than_the_batch_means_fewer_agents_never_two_on_one_file(tmp_path):
    seen = []

    def run(cmd, **kw):
        seen.append(target(cmd))
        return ANSWER

    d, _ = make(tmp_path, run, files=FILES[:3] + FILES[:1])
    d.one_try()
    assert sorted(seen) == FILES[:3]


def test_a_used_up_file_is_left_out(tmp_path):
    goals = {"goals": [{"id": "g", "priority": 1, "state": "ready", "files": [{"path": p} for p in FILES],
                        "trial": {"tries": 99, "max_kept": 9, "stop_after_rejects_in_a_row": 99}}]}
    state = loop.fresh_state()
    loop.file_state(state, FILES[1])["done"] = True
    _, entries = loop.next_targets(goals, state, 3)
    assert [e["path"] for e in entries] == [FILES[0], FILES[2], FILES[3]]


def test_the_parallel_setting_caps_the_agents(tmp_path):
    lock, now, most = threading.Lock(), [0], [0]
    pair = threading.Barrier(2, timeout=20)

    def run(cmd, **kw):
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
        pair.wait()
        with lock:
            now[0] -= 1
        return ANSWER

    d, _ = make(tmp_path, run, parallel=2)
    d.one_try()
    assert most[0] == 2


def test_eight_limited_calls_back_off_once_together(tmp_path):
    together = threading.Barrier(8, timeout=20)
    lock, calls = threading.Lock(), []

    def run(cmd, **kw):
        with lock:
            calls.append(1)
            first = len(calls) <= 8
        if first:
            together.wait()
            return BURST
        return ANSWER

    d, sleeps = make(tmp_path, run)
    d.one_try()
    assert len(calls) == 16 and sum(sleeps) == 60
    assert len(d.load_state()["history"]) == 8


@pytest.mark.parametrize("error,flag", [
    (MONTHLY, "garage-quota.flag"),
    ((1, "", "400 invalid_grant: Token has been expired or revoked."), "garage-relogin.flag"),
])
def test_quota_or_sign_in_stops_the_whole_round_with_one_flag_line(tmp_path, error, flag):
    together = threading.Barrier(4, timeout=20)
    calls = []

    def run(cmd, **kw):
        calls.append(1)
        together.wait()
        return error

    d, sleeps = make(tmp_path, run, parallel=4)
    with pytest.raises(loop.Stop):
        d.one_try()
    assert len(calls) == 4 and sleeps == []  # the other 4 were never started
    assert len((tmp_path / "flags" / flag).read_text().splitlines()) == 1


def test_one_silent_agent_does_not_stop_the_round(tmp_path):
    def run(cmd, **kw):
        return (124, "", "timed out") if target(cmd) == FILES[0] else ANSWER

    d, _ = make(tmp_path, run)
    d.one_try()
    assert len(d.load_state()["history"]) == 7


def test_all_silent_agents_stop_the_loop(tmp_path):
    d, _ = make(tmp_path, lambda cmd, **kw: (124, "", "timed out"))
    with pytest.raises(loop.Stop):
        d.one_try()
