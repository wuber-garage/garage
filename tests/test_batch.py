"""The gate, the cached base measurement and the choice among a batch."""
import json
import os
import shutil

import pytest

from driver import loop
from scorer import ci

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILE = "Wuber/Drive/Places.lua"
FILES = [FILE, "Wuber/Theme/Tokens.lua", "Wuber/Theme/Forms.lua", "Wuber/Drive/Core.lua"]
META = {"id": "v1", "file": FILE}
OK = {"ok": True, "why": ""}


def goals():
    """goals.json with the memory goal ready again: the loop's mechanics are tested on it (it is done since 10 Dec)."""
    with open(os.path.join(HERE, "goals.json"), encoding="utf-8") as fh:
        data = json.load(fh)
    data["goals"][0]["state"] = "ready"
    data.pop("wuber_release", None)  # the live pin's release would make the driver fetch Wuber through the fake git
    return data


def numbers(keep, saved=0):
    return {"keep": keep, "why": "lower" if keep else "no score lower",
            "scores": {"driver_own": {"untouched": 1000, "variant": 1000 - saved}}}


# ---- the gate

def test_no_improvement_is_a_finished_reject_without_the_suite():
    s = ci.final_score(META, OK, numbers(False), [], "abc", "variant")
    assert s["complete"] and not s["keep"] and not s.get("improved") and s["why"] == "no score lower"


def test_an_improvement_passes_the_gate_but_is_not_kept_yet():
    s = ci.final_score(META, OK, numbers(True, 100), [], "abc", "variant")
    assert s["complete"] and s["improved"] and not s["keep"]


def test_a_base_run_without_a_measurement_is_no_verdict():
    assert not ci.base_score(META, None, "abc")["complete"]
    assert ci.base_score(META, {"runs": []}, "abc")["complete"]


def test_the_workflow_runs_the_suite_only_on_suite_branches_at_the_pinned_commit():
    with open(os.path.join(HERE, ".github", "workflows", "score.yml"), encoding="utf-8") as fh:
        text = fh.read()
    suite = text[text.index("\n  suite:\n"):text.index("\n  score:\n")]
    assert "if: startsWith(github.ref_name, 'suite/')" in suite
    assert "ref: ${{ steps.pin.outputs.commit }}" in suite and "goals.json" in suite and "wuber_commit" in suite


# ---- a whole round against a fake GitHub

@pytest.fixture(autouse=True)
def answers_in_order(monkeypatch):
    """So that idea 1 is for the first file, idea 2 for the second, and so on."""
    monkeypatch.setattr(loop, "as_completed", list)

class Garage:
    """A driver whose git, GitHub and agent are fakes. saved: what each idea in turn saves (None = no improvement)."""

    def __init__(self, tmp_path, saved, suite_keeps=True, files=4, **cfg):
        self.repo = tmp_path / "repo"
        (self.repo / "scorer").mkdir(parents=True)
        data = goals()
        data["goals"][0]["files"] = [{"path": p} for p in FILES[:files]]
        (self.repo / "goals.json").write_text(json.dumps(data), encoding="utf-8")
        (self.repo / "scorer" / "measure.py").write_text("measurer")
        org = tmp_path / "org.txt"
        org.write_text("some-org")
        self.cfg = dict({"org_file": str(org), "pause_flags": [str(tmp_path / "pause.flag")],
                         "state_dir": str(tmp_path / "state"), "source_tree": str(tmp_path), "agents": [],
                         "wait_for_wuber_ci": False}, **cfg)
        self.saved, self.suite_keeps = list(saved), suite_keeps
        self.pushed, self.commits, self.events, self.written = [], {}, [], 0
        d = self.d = loop.Driver(self.cfg, repo=str(self.repo), run=lambda cmd, **kw: (0, "new text", ""),
                                 sleep=lambda s: None, log=lambda m: None)
        d.git = lambda *a, **k: "main"
        d.make_prompt = lambda entry, state, *rest: ("prompt for " + entry["path"], "source")
        d.ask_agent = lambda prompt: "reply"
        d.make_variant = self.make_variant
        d.commit_files = self.commit_files
        d.push = self.push
        d.wait_for_score = self.score
        d.scrub = lambda files: True

    def make_variant(self, goal, entry, state, source, reply, number):
        self.written += 1
        saved = self.saved.pop(0) if self.saved else None
        item = {"id": "v%d" % self.written, "goal": goal["id"], "file": entry["path"], "idea": "idea %d" % self.written,
                "sha": "", "added": 0, "why": "", "saved": saved}
        self.saved_by = dict(getattr(self, "saved_by", {}), **{item["id"]: saved})
        return item, "text"

    def commit_files(self, files, parent, message):
        sha = "sha%d" % (len(self.commits) + 1)
        self.commits[sha] = files
        return sha

    def push(self, org, refspec):
        branch = refspec.split("refs/heads/")[1]
        self.pushed.append(branch)
        self.events.append("push " + branch.split("/")[0])

    def score(self, org, branch, sha, name):
        self.events.append("wait " + branch.split("/")[0])
        kind = branch.split("/")[0]
        got = {"id": name, "sha": sha, "complete": True, "keep": False, "why": "no score lower", "scores": {}}
        if kind == "base":
            got["base"] = {"runs": [], "long": {}}
        elif kind == "suite":
            got.update(keep=self.suite_keeps, why="suite says so")
        elif self.saved_by[name] is not None:
            got.update(improved=True, why="lower", scores=numbers(True, self.saved_by[name])["scores"])
        return got

    def branches(self, kind):
        return [b for b in self.pushed if b.startswith(kind + "/")]


def results(state):
    return [(h["id"], h["result"]) for h in state["history"]]


def test_nothing_improves_so_the_suite_never_runs(tmp_path):
    g = Garage(tmp_path, [None] * 4)
    assert g.d.one_try() == "reject"
    state = g.d.load_state()
    assert g.branches("suite") == [] and state["pending"] is None
    assert results(state) == [("v%d" % n, "reject") for n in range(1, 5)]
    assert all(h["why"] == "no score lower" for h in state["history"])
    assert (state["tries"], state["tries_today"], state["rejects_in_a_row"]) == (4, 4, 4)


def test_all_are_pushed_before_any_is_waited_for(tmp_path):
    g = Garage(tmp_path, [None] * 4)
    g.d.one_try()
    mine = [e for e in g.events if e.endswith("variant")]
    assert mine == ["push variant"] * 4 + ["wait variant"] * 4


def test_only_the_best_gets_the_suite_and_the_rest_wait(tmp_path):
    g = Garage(tmp_path, [50, 300, None, 100], suite_keeps=False)
    assert g.d.one_try() == "reject"
    state = g.d.load_state()
    assert g.branches("suite") == ["suite/v2"]
    assert sorted(i["id"] for i in state["promising"]) == ["v1", "v4"]
    assert state["tries"] == 4  # a try is one idea, also after its suite run


def test_a_waiting_idea_is_retried_when_nothing_new_improves(tmp_path):
    g = Garage(tmp_path, [50, 300, None, 100] + [None] * 4, suite_keeps=False)
    g.d.one_try()
    g.cfg["batch"] = 1
    g.d.one_try()
    assert g.branches("suite") == ["suite/v2", "suite/v4"]
    assert [i["id"] for i in g.d.load_state()["promising"]] == ["v1"]
    assert g.d.load_state()["tries"] == 5


def test_a_waiting_idea_gets_its_suite_run_even_when_its_file_is_used_up(tmp_path):
    g = Garage(tmp_path, [50, 300], suite_keeps=False)
    g.d.one_try()
    state = g.d.load_state()
    state["files"][FILE]["done"] = True
    g.d.save_state(state)
    g.d.one_try()
    assert g.branches("suite") == ["suite/v2", "suite/v1"]


def test_a_keep_makes_the_waiting_ones_of_that_file_out_of_date(tmp_path):
    g = Garage(tmp_path, [50, 300, 500], files=2)
    assert g.d.one_try() == "keep"  # v2, second file; v1 waits
    assert (g.repo / "winners" / FILES[1]).read_text() == "new text"
    assert g.d.one_try() == "keep"  # v3, a better one for the first file
    g.d.one_try()
    state = g.d.load_state()
    assert state["promising"] == [] and g.branches("suite") == ["suite/v2", "suite/v3"] and state["kept"] == 2
    assert any(h["id"] == "v1" and h["why"].startswith("out of date") for h in state["history"])
    assert len(g.branches("base")) == 3  # each changed file is measured again


def test_the_batch_size_follows_the_settings_and_the_limits(tmp_path):
    g = Garage(tmp_path, [], batch=2)
    g.d.one_try()
    assert len(g.branches("variant")) == 2
    g = Garage(tmp_path / "day", [], tries_per_day=3)
    g.d.one_try()
    assert len(g.branches("variant")) == 3
    with pytest.raises(loop.Stop):
        g.d.one_try()


# ---- the cached base measurement

def test_the_base_is_measured_once_and_goes_with_every_variant(tmp_path):
    g = Garage(tmp_path, [None] * 8)
    g.d.one_try()
    g.d.one_try()
    assert len(g.branches("base")) == 1 and len(g.branches("variant")) == 8
    assert sum("variant/base.json" in files for files in g.commits.values()) == 8


def test_a_new_wuber_commit_is_measured_again(tmp_path):
    g = Garage(tmp_path, [])
    old = g.d.base_key(goals(), FILE)
    assert g.d.base_key(dict(goals(), wuber_commit="f" * 40), FILE) != old


def test_a_stop_while_the_base_runs_does_not_push_it_twice(tmp_path):
    g = Garage(tmp_path, [])
    real = g.d.wait_for_score

    def paused(*a):
        raise loop.Paused("flag")

    g.d.wait_for_score = paused
    with pytest.raises(loop.Paused):
        g.d.one_try()
    g.d.wait_for_score = real
    g.d.one_try()
    assert len(g.branches("base")) == 1


def test_a_stop_while_measuring_resumes_without_new_ideas(tmp_path):
    g = Garage(tmp_path, [None] * 4)
    real = g.d.wait_for_score

    def stop_at_variant(org, branch, sha, name):
        if branch.startswith("variant/"):
            raise loop.Paused("flag")
        return real(org, branch, sha, name)

    g.d.wait_for_score = stop_at_variant
    with pytest.raises(loop.Paused):
        g.d.one_try()
    g.d.wait_for_score = real
    g.d.one_try()
    assert g.written == 4 and len(g.branches("variant")) == 4 and g.d.load_state()["tries"] == 4


def test_a_variant_pushed_by_the_old_loop_is_still_scored(tmp_path):
    g = Garage(tmp_path, [], suite_keeps=False)
    state = loop.fresh_state()
    state["pending"] = {"id": "old", "goal": "memory", "file": FILE, "idea": "x", "sha": "abc", "added": 0,
                        "why": "", "added_so_far": 0, "pushed": True}
    g.d.save_state(state)
    g.d.wait_for_score = lambda org, branch, sha, name: {
        "id": "old", "sha": "abc", "complete": branch == "variant/old", "keep": False, "why": "no"}
    assert g.d.one_try() == "reject"
    assert g.pushed == ["main"]  # nothing is pushed again, only the scoreboard


def test_a_taken_variant_name_moves_to_the_next_free_number(tmp_path):
    """12 Dec 2026: a re-gate pushed just before a stop was never counted, so its number came round again and the push
    was refused (non-fast-forward). The name must move on instead."""
    g = Garage(tmp_path, [])
    remote = "old3\trefs/heads/variant/root-g3\nold4\trefs/heads/variant/root-g4\n"
    g.d.must = lambda cmd, **kw: remote
    state = {"bank": {"root": {"busy": "root-g3"}}}
    g.d.save_state = lambda s: None
    item = {"id": "root-g3", "sha": "new", "bank_root": "root"}
    g.d.free_variant_id("org", state, item)
    assert item["id"] == "root-g5"
    assert state["bank"]["root"]["busy"] == "root-g5"


def test_a_variant_name_holding_the_same_commit_is_kept(tmp_path):
    g = Garage(tmp_path, [])
    g.d.must = lambda cmd, **kw: "same\trefs/heads/variant/root-g3\n"
    g.d.save_state = lambda s: None
    item = {"id": "root-g3", "sha": "same", "bank_root": "root"}
    g.d.free_variant_id("org", {"bank": {}}, item)
    assert item["id"] == "root-g3"
