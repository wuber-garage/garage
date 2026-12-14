"""The re-test runs beside new tries (retest_beside_tries), the parallel ramp, held files and leads."""
from driver import loop, prompting

from test_release import FILE, OTHER, World, put


def world(tmp_path, ideas=5, **cfg):
    w = World(tmp_path, winner=False, retest_beside_tries=True, poll_seconds=0, **cfg)
    for n in range(ideas):
        w.bank("i%d" % n)
    w.d.score_now = lambda org, branch, sha, name: (True, w.score(org, branch, sha, name))
    w.tried = []
    w.d.write_batch = lambda *a: w.tried.append(1) or "skip"
    put(tmp_path / "cache" / "key", "{}")
    w.d.base_key, w.d.base_path = (lambda *a, **k: "key"), (lambda key: str(tmp_path / "cache" / key))
    w.d.bank_round = lambda *a: (_ for _ in ()).throw(AssertionError("a second chance during the re-test"))
    return w


def test_new_tries_run_beside_the_retest(tmp_path):
    w = world(tmp_path)
    w.d.one_try()
    assert w.tried and w.d.load_state()["retest"]["active"]


def test_the_retest_finishes_beside_new_tries(tmp_path):
    w = world(tmp_path, retest_parallel=5)
    w.d.one_try()
    assert len([b for b in w.pushed if b.startswith("variant/")]) == 5  # all side by side
    w.d.one_try()
    assert not w.d.load_state()["retest"]["active"]


def test_a_run_that_is_not_finished_is_not_waited_for(tmp_path):
    w = world(tmp_path)
    w.d.score_now = lambda *a: (False, None)
    w.d.one_try()
    w.d.one_try()
    assert w.tried == [1, 1]
    assert len([b for b in w.pushed if b.startswith("variant/")]) == 2  # no more than the free places


def test_a_used_up_day_does_not_stop_the_retest(tmp_path):
    w = world(tmp_path)

    def used(*a):
        raise loop.DayUsed("used")
    w.d.write_batch = used
    assert w.d.one_try() == "retest"


def test_a_file_with_a_keeper_in_retest_takes_no_new_try():
    state = {"retest": {"active": True, "items": [{"type": "keeper", "file": FILE, "stage": "suite"}]}, "files": {}}
    assert loop.held_files(state) == {FILE}
    goals = {"goals": [{"id": "g", "priority": 1, "state": "ready", "files": [{"path": FILE}, {"path": OTHER}],
                        "trial": {"tries": 9, "max_kept": 9, "stop_after_rejects_in_a_row": 9}}]}
    state = dict(loop.fresh_state(), retest=state["retest"])
    assert [e["path"] for e in loop.next_targets(goals, state, 5)[1]] == [OTHER]


def test_parallel_goes_up_only_after_the_ramp_time(tmp_path):
    w = world(tmp_path, parallel_agents=12, parallel_ramp={"to": 16, "after_seconds": 3600})
    assert w.d.parallel() == 12
    w.d.started -= 3601
    assert w.d.parallel() == 16


def test_leads_reach_the_prompt(tmp_path):
    put(tmp_path / "repo" / "prompt.md", "PAGE")
    put(tmp_path / "src" / FILE, "local a\n")
    text, _ = prompting.build_prompt(str(tmp_path / "repo"), str(tmp_path / "src"), FILE, leads=["cache DestNames"])
    assert "- cache DestNames" in text and prompting.LEADS_HEAD in text


def test_a_missing_base_measurement_is_not_waited_for(tmp_path):
    w = world(tmp_path)
    started = []
    w.d.start_base = lambda org, goal, rel, key: started.append(key) or {"key": key, "id": "b", "sha": "s"}
    w.d.base_key = lambda *a, **k: "key"
    w.d.base_path = lambda key: str(tmp_path / "none" / key)
    w.d.score_now = lambda *a: (False, None)
    w.d.one_try()
    w.d.one_try()
    assert started == ["key"] and w.tried == [1, 1] and not [b for b in w.pushed if b.startswith("variant/")]


def test_a_finished_base_measurement_lets_its_items_go(tmp_path):
    w = world(tmp_path)
    w.d.start_base = lambda org, goal, rel, key: {"key": key, "id": "b", "sha": "s"}
    w.d.base_key = lambda *a, **k: "key"
    w.d.base_path = lambda key: str(tmp_path / "later" / key)
    w.d.score_now = lambda *a: (True, {"id": "b", "sha": "s", "complete": True, "base": {"runs": []}})
    w.d.one_try()  # starts the measurement
    w.d.one_try()  # reads it and pushes the re-tests
    assert len([b for b in w.pushed if b.startswith("variant/")]) == 2
