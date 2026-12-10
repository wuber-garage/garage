import datetime
import json
import os

import pytest

from driver import loop

NOW = datetime.datetime(2030, 1, 1, 12, 0, tzinfo=datetime.timezone.utc)
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def goals():
    """goals.json with the memory goal ready again: the loop's mechanics are tested on it (it is done since 10 Dec)."""
    with open(os.path.join(HERE, "goals.json"), encoding="utf-8") as fh:
        data = json.load(fh)
    data["goals"][0]["state"] = "ready"
    return data


def config(tmp_path, **extra):
    org = tmp_path / "org.txt"
    org.write_text("some-org\n")
    return dict({"org_file": str(org), "pause_flags": [str(tmp_path / "pause.flag")], "state_dir": str(tmp_path / "state"),
                 "source_tree": str(tmp_path), "agents": []}, **extra)


class Fake:
    """Answers gh and git without running them; remembers every command."""

    def __init__(self, wuber_answers=()):
        self.calls = []
        self.wuber = list(wuber_answers)

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        if cmd[:3] == ["gh", "run", "list"] and "WuberAddon/wuber" in cmd:
            return self.wuber.pop(0) if self.wuber else (0, "[]", "")
        return 0, "", ""

    def pushes(self):
        return [c for c in self.calls if "push" in c]


def busy(status="queued", at="2030-01-01T11:59:00Z"):
    return 0, json.dumps([{"status": status, "createdAt": at}]), ""


def driver(tmp_path, fake, sleeps=None):
    return loop.Driver(config(tmp_path), repo=str(tmp_path), run=fake,
                       sleep=(sleeps.append if sleeps is not None else lambda s: None), log=lambda m: None)


# ---- back-off

@pytest.mark.parametrize("status", loop.BUSY_STATES)
def test_every_unfinished_state_is_busy(status):
    assert loop.busy_runs([{"status": status, "createdAt": "2030-01-01T11:00:00Z"}], NOW)


def test_finished_and_day_old_runs_are_not_busy():
    runs = [{"status": "completed", "createdAt": "2030-01-01T11:00:00Z"},
            {"status": "queued", "createdAt": "2029-12-30T11:00:00Z"}]
    assert loop.busy_runs(runs, NOW) == []


def test_push_waits_until_wuber_is_quiet(tmp_path):
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    fake, sleeps = Fake([busy(at=now), busy("in_progress", now), (0, "[]", "")]), []
    driver(tmp_path, fake, sleeps).push("some-org", "abc:refs/heads/variant/x")
    assert sum(sleeps) == 120 + 240
    assert len(fake.pushes()) == 1 and fake.calls[-1] == fake.pushes()[0]


def test_no_answer_from_github_counts_as_busy(tmp_path):
    fake = Fake([(1, "", "rate limit")])
    assert "cannot read" in driver(tmp_path, fake).wuber_busy()


def test_wuber_is_only_read(tmp_path):
    fake = Fake()
    driver(tmp_path, fake).wuber_busy()
    assert fake.calls[0][:3] == ["gh", "run", "list"]


@pytest.mark.parametrize("org", ["WuberAddon", "wuberaddon", "WUBERADDON", "WuberAddon/wuber"])
def test_never_pushes_to_wuber(tmp_path, org):
    fake = Fake()
    with pytest.raises(loop.Stop):
        driver(tmp_path, fake).push(org, "HEAD:refs/heads/main")
    assert fake.pushes() == []


def test_org_file_naming_wuber_is_refused(tmp_path):
    cfg = config(tmp_path)
    with open(cfg["org_file"], "w") as fh:
        fh.write("WuberAddon")
    with pytest.raises(loop.Stop):
        loop.org_name(cfg)


# ---- pause

def test_pause_flag_blocks_the_whole_try(tmp_path):
    fake = Fake()
    (tmp_path / "pause.flag").write_text("")
    d = driver(tmp_path, fake)
    with pytest.raises(loop.Paused):
        d.one_try()
    assert fake.calls == []
    assert d.loop() == 0


def test_pause_blocks_a_push(tmp_path):
    fake = Fake()
    (tmp_path / "pause.flag").write_text("")
    with pytest.raises(loop.Paused):
        driver(tmp_path, fake).push("some-org", "HEAD:refs/heads/main")
    assert fake.pushes() == []


def test_pause_during_back_off_ends_the_wait(tmp_path):
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    fake = Fake([busy(at=now)] * 50)
    d = loop.Driver(config(tmp_path), repo=str(tmp_path), run=fake, log=lambda m: None,
                    sleep=lambda s: (tmp_path / "pause.flag").write_text(""))
    with pytest.raises(loop.Paused):
        d.push("some-org", "HEAD:refs/heads/main")
    assert fake.pushes() == []


def test_settings_without_a_pause_flag_are_refused(tmp_path):
    path = tmp_path / "c.json"
    path.write_text(json.dumps(config(tmp_path, pause_flags=[])))
    with pytest.raises(loop.Stop):
        loop.load_config(str(path))


def test_nothing_is_pushed_without_a_scrub_check(tmp_path):
    with pytest.raises(loop.Stop):
        driver(tmp_path, Fake()).scrub({"a.txt": "x"})


# ---- keep and drop

PENDING = {"id": "v1", "sha": "abc", "file": "Wuber/Drive/Places.lua", "idea": "one table less", "added": 3}


def score(**extra):
    return dict({"id": "v1", "sha": "abc", "complete": True, "keep": True}, **extra)


def test_decide():
    assert loop.decide(score(), PENDING) == "keep"
    assert loop.decide(score(keep=False), PENDING) == "reject"
    assert loop.decide(score(complete=False), PENDING) == "broken"
    assert loop.decide(score(sha="other"), PENDING) == "broken"
    assert loop.decide(score(id="other"), PENDING) == "broken"
    assert loop.decide(None, PENDING) == "broken"
    assert loop.decide(score(keep="yes"), PENDING) == "reject"


def test_a_keep_counts_and_resets_the_rejects():
    state, goal = loop.fresh_state(), goals()["goals"][0]
    loop.record(state, goal, dict(PENDING), "reject", "no")
    loop.record(state, goal, dict(PENDING), "keep", "yes")
    f = state["files"][PENDING["file"]]
    assert (state["tries"], state["kept"], state["rejects_in_a_row"], f["added"]) == (2, 1, 0, 3)


def test_five_rejects_move_on_to_the_next_file():
    state, g = loop.fresh_state(), goals()
    first = loop.next_target(g, state)[1]["path"]
    assert first == "Wuber/Drive/Places.lua"
    for _ in range(5):
        loop.record(state, g["goals"][0], dict(PENDING), "reject", "no")
    assert loop.next_target(g, state)[1]["path"] == "Wuber/Theme/Tokens.lua"


def test_three_keeps_finish_a_file():
    state, goal = loop.fresh_state(), goals()["goals"][0]
    for _ in range(3):
        loop.record(state, goal, dict(PENDING), "keep", "yes")
    assert state["files"][PENDING["file"]]["done"]


def test_no_verdict_is_not_a_reject():
    state, goal = loop.fresh_state(), goals()["goals"][0]
    loop.record(state, goal, PENDING, "broken", "runner died")
    assert (state["tries"], state["rejects_in_a_row"], state["broken_in_a_row"]) == (0, 0, 1)


@pytest.mark.parametrize("key,value", [("tries", 40), ("kept", 8), ("rejects_in_a_row", 15)])
def test_the_trial_stops(key, value):
    state = loop.fresh_state()
    state[key] = value
    with pytest.raises(loop.Stop):
        loop.next_target(goals(), state)


def test_goal_order_is_fixed_and_a_waiting_goal_stops_the_loop():
    g = goals()
    assert [x["id"] for x in sorted(g["goals"], key=lambda x: x["priority"])] == [
        "memory", "calls-and-messages", "desync", "feature", "ui-simple"]
    g["goals"][0]["state"] = "done"
    g["goals"][1]["state"] = "waiting"
    with pytest.raises(loop.Stop, match="calls-and-messages"):
        loop.next_target(g, loop.fresh_state())


def test_scoreboard():
    state, goal = loop.fresh_state(), goals()["goals"][0]
    loop.record(state, goal, dict(PENDING), "keep", "driver | better",
                {"driver_own": {"untouched": 100, "variant": 90}})
    md, js = loop.scoreboard(state)
    assert "1 tries, 1 kept." in md and "100, 90" in md and "driver / better" in md
    assert json.loads(js)["kept"] == 1
