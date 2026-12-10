"""The pin follows Wuber's releases, and every saved keeper and idea is re-tested on the new version."""
import json
import os

from driver import ideas, loop, release, retest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILE = "Wuber/Drive/Places.lua"
OTHER = "Wuber/Theme/Tokens.lua"
PIN = "a" * 40
NEXT = "b" * 40
OLD = "".join("local v%d = %d\n" % (i, i) for i in range(1, 21))
WINNER = OLD.replace("local v10 = 10\n", "local v10 = 100\n")
MOVED = "local top = 0\n" + OLD  # the new version changed elsewhere: the change still applies
CLASH = OLD.replace("local v10 = 10\n", "local v10 = 11\n")  # the new version changed the same line
REBASE = "IDEA: rebased\nFILE: %s\n<<<<<<< OLD\nlocal v10 = 11\n=======\nlocal v10 = 111\n>>>>>>> NEW\n" % FILE
BAD = "IDEA: lost\nFILE: %s\n<<<<<<< OLD\nnot in the file\n=======\nx\n>>>>>>> NEW\n" % FILE
CLEARS = {"driver_own": {"untouched": 1000, "variant": 900}}
UNDER = {"driver_own": {"untouched": 1000, "variant": 995}}
SAME = {"driver_own": {"untouched": 1000, "variant": 1000}}
README = ("# Garage keepers\n\n| When (UTC) | Goal | File | Gain | Garage commit |\n|---|---|---|---|---|\n"
          "| 2026-12-10 07:53 | memory | %s | -10%% | abc1234 |\n" % FILE)


def put(path, text):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with open(str(path), "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


def read(path):
    with open(str(path), encoding="utf-8") as fh:
        return fh.read()


class World:
    """A fake GitHub: the latest release, how its commit compares to the pin, and what the runners say."""

    def __init__(self, tmp_path, new=MOVED, winner=True, compare="ahead", released=True, replies=(), **cfg):
        self.repo = tmp_path / "repo"
        (self.repo / "scorer").mkdir(parents=True)
        with open(os.path.join(HERE, "goals.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        data["wuber_commit"] = PIN
        data.pop("wuber_release", None)
        data["goals"] = [data["goals"][0]]
        data["goals"][0]["state"] = "ready"
        data["goals"][0]["files"] = [{"path": FILE}, {"path": OTHER}]
        put(self.repo / "goals.json", json.dumps(data, indent=2))
        self.old, self.new = tmp_path / "old", tmp_path / "new"
        for rel in (FILE, OTHER):
            put(self.old / rel, OLD)
            put(self.new / rel, new)
        if winner:
            put(self.repo / "winners" / FILE, WINNER)
        self.keepers = tmp_path / "keepers"
        put(self.keepers / "README.md", README if winner else README.rsplit("| 2026", 1)[0])
        org = tmp_path / "org.txt"
        org.write_text("some-org")
        self.cfg = dict({"org_file": str(org), "pause_flags": [str(tmp_path / "pause.flag")],
                         "state_dir": str(tmp_path / "state"), "source_tree": str(self.old), "agents": [],
                         "wait_for_wuber_ci": False, "batch": 2, "keepers_dir": str(self.keepers)}, **cfg)
        self.compare, self.released, self.replies = compare, released, list(replies)
        self.calls, self.pushed, self.prompts, self.commits, self.texts = [], [], [], {}, {}
        self.variant_says, self.suite_says, self.waiting = {}, {}, []
        d = self.d = loop.Driver(self.cfg, repo=str(self.repo), run=self.run, sleep=lambda s: None, log=lambda m: None)
        d.git = lambda *a, **k: "main"
        d.fetch_source = lambda commit: str(self.new)
        d.commit_files = self.commit
        d.push = lambda org, refspec: self.pushed.append(refspec.split("refs/heads/")[1])
        d.wait_for_score = self.score
        d.scrub = lambda files: True
        d.ensure_base = lambda *a: ("key", {})
        d.variant_text = lambda sha, rel: self.texts[sha]
        d.page_text = lambda goal: "PAGE"
        d.ask_agent = self.ask

    def run(self, cmd, **kw):
        self.calls.append(cmd)
        if cmd[:3] == ["gh", "release", "view"]:
            if not self.released:
                return 1, "", "release not found"
            return 0, json.dumps({"tagName": "v2.6.3", "publishedAt": "2026-12-11T10:00:00Z"}), ""
        if cmd[:2] == ["gh", "api"]:
            if "/compare/" in cmd[2]:
                return 0, self.compare + "\n", ""
            return 0, NEXT + "\n", ""
        if "show" in cmd:
            return 1, "", "no such path"
        return 0, "", ""

    def ask(self, prompt):
        self.prompts.append(prompt)
        return self.replies.pop(0) if self.replies else BAD

    def commit(self, files, parent, message):
        sha = "sha%d" % (len(self.commits) + 1)
        self.commits[sha] = files
        for rel, text in files.items():
            if rel.startswith("variant/Wuber/"):
                self.texts[sha] = text
        return sha

    def score(self, org, branch, sha, name):
        kind = branch.split("/")[0]
        key = json.loads(self.commits[sha]["variant/meta.json"])["file"]
        self.waiting.append(branch)
        got = {"id": name, "sha": sha, "complete": True, "keep": False, "why": "no score lower", "scores": SAME}
        if kind == "suite":
            if self.suite_says.get(key, "keep") == "keep":
                got.update(keep=True, why="lower", scores=CLEARS)
            else:
                got.update(why="suite part 3: 1 passed, 1 failed; untouched 2 passed, 0 failed", scores=CLEARS)
            return got
        for part, what in self.variant_says.items():
            if name.startswith(part):
                break
        else:
            what = "clears"
        if what == "clears":
            got.update(improved=True, why="lower", scores=CLEARS)
        elif what == "under":
            got.update(why="no score lower by 1% and 200 KB a minute", scores=UNDER)
        return got

    def bank(self, vid, kind="under_bar", status="open", rel=OTHER, changed=WINNER, scores=UNDER, state=None, **kw):
        state = state or self.d.load_state()
        e = ideas.make_entry({"id": vid, "file": rel, "idea": "idea " + vid, "sha": "old-" + vid,
                              "base_hash": ideas.text_hash(OLD)}, "memory", kind, "no score lower by 1%", scores)
        e.update(status=status, **kw)
        state["bank"][vid] = e
        self.texts["old-" + vid] = changed
        self.d.save_state(state)
        return e

    def goals(self):
        return json.loads(read(self.repo / "goals.json"))

    def retest_all(self):
        """One round moves the pin; more rounds finish the re-test pass."""
        for _ in range(20):
            self.d.one_try()
            r = self.d.load_state().get("retest")
            if r and not r["active"]:
                return r
        raise AssertionError("the re-test pass never finished")


# ---- the pin

def test_a_newer_release_moves_the_pin_and_is_pushed(tmp_path):
    w = World(tmp_path, winner=False)
    w.d.one_try()
    g = w.goals()
    assert g["wuber_commit"] == NEXT and g["wuber_release"] == "2.6.3"
    assert "main" in w.pushed


def test_the_pin_never_moves_backwards_or_sideways(tmp_path):
    for n, status in enumerate(("behind", "identical", "diverged")):
        w = World(tmp_path / str(n), compare=status)
        state = w.d.load_state()
        assert w.d.follow_release("some-org", w.goals(), state) is False
        assert w.goals()["wuber_commit"] == PIN and os.path.exists(str(w.repo / "winners" / FILE))


def test_only_a_published_release_moves_the_pin(tmp_path):
    w = World(tmp_path, released=False)
    assert w.d.follow_release("some-org", w.goals(), w.d.load_state()) is False
    assert w.goals()["wuber_commit"] == PIN
    assert not any("commits/main" in " ".join(c) for c in w.calls)


def test_the_release_is_only_read_never_written(tmp_path):
    w = World(tmp_path)
    w.retest_all()
    for c in w.calls:
        if c[0] == "gh" and "WuberAddon/wuber" in " ".join(c):
            assert c[1:3] == ["release", "view"] or (c[1] == "api" and "-X" not in c and "-f" not in c)


def test_the_pin_never_moves_in_the_middle_of_a_batch(tmp_path):
    w = World(tmp_path, winner=False)
    state = w.d.load_state()
    sha = w.commit({"variant/meta.json": json.dumps({"file": FILE}), "variant/" + FILE: WINNER}, "HEAD", "x")
    state["pending"] = {"phase": "measure", "goal": "memory", "items": [
        {"id": "v1", "goal": "memory", "file": FILE, "idea": "i", "sha": sha, "base_key": "k", "pushed": True}]}
    w.d.save_state(state)
    w.d.base_key = lambda *a, **k: "k"
    w.variant_says = {"v1": "none"}
    w.d.one_try()
    assert w.goals()["wuber_commit"] == PIN
    assert not any(c[:3] == ["gh", "release", "view"] for c in w.calls)
    w.d.one_try()
    assert w.goals()["wuber_commit"] == NEXT


def test_the_release_name_drops_the_v():
    assert release.release_name("v2.6.3") == "2.6.3"


def test_goals_text_keeps_everything_else():
    text = '{\n  "version": 1,\n  "wuber_commit": "%s",\n  "goals": []\n}\n' % PIN
    new = release.move_goals_text(text, NEXT, "2.6.3")
    assert json.loads(new) == {"version": 1, "wuber_commit": NEXT, "wuber_release": "2.6.3", "goals": []}
    again = release.move_goals_text(new, "c" * 40, "2.6.4")
    assert json.loads(again)["wuber_release"] == "2.6.4" and again.count("wuber_release") == 1


def test_the_runners_take_the_commit_from_goals_json():
    wf = read(os.path.join(HERE, ".github", "workflows", "score.yml"))
    assert "wuber_commit" in wf and "723109e91bc65dd2d45eda5eb43c6bc7084565c3" not in wf


# ---- re-applying a change

def test_a_change_applies_to_a_file_that_moved():
    assert retest.apply_change(OLD, WINNER, MOVED) == "local top = 0\n" + WINNER


def test_a_change_does_not_apply_over_a_clash():
    assert retest.apply_change(OLD, WINNER, CLASH) is None


# ---- keepers

def test_a_keeper_that_still_wins_stays_and_is_marked(tmp_path):
    w = World(tmp_path)
    w.retest_all()
    assert read(w.repo / "winners" / FILE) == "local top = 0\n" + WINNER
    assert any(b.startswith("suite/") for b in w.pushed)
    assert "re-tested on 2.6.3" in read(w.keepers / "README.md")
    s = w.d.load_state()
    assert (s["tries"], s["tries_today"], s["rejects_in_a_row"]) == (0, 0, 0)


def test_the_old_winner_is_set_aside_when_the_pin_moves(tmp_path):
    w = World(tmp_path)
    w.d.follow_release("some-org", w.goals(), w.d.load_state())
    assert not os.path.exists(str(w.repo / "winners" / FILE))
    assert read(w.repo / "before" / PIN[:7] / "winners" / FILE) == WINNER


def test_a_keeper_that_no_longer_wins_is_retired_with_the_reason(tmp_path):
    w = World(tmp_path)
    w.suite_says = {FILE: "fail"}
    w.retest_all()
    assert not os.path.exists(str(w.repo / "winners" / FILE))
    assert read(w.repo / "retired" / "2.6.3" / FILE) == WINNER
    text = read(w.keepers / "README.md")
    retired = text.split("## Retired")[1]
    assert FILE in retired and "test" in retired
    assert FILE not in text.split("## Retired")[0]


def test_a_later_keeper_row_goes_above_the_retired_section(tmp_path):
    w = World(tmp_path)
    w.suite_says = {FILE: "fail"}
    w.retest_all()
    w.d.write_keepers("some-org", w.d.load_state(), {"goal": "memory", "file": OTHER, "scores": CLEARS})
    top, bottom = read(w.keepers / "README.md").split("## Retired")
    assert OTHER in top and OTHER not in bottom


def test_a_diff_that_does_not_apply_gets_two_repairs_then_is_retired(tmp_path):
    w = World(tmp_path, new=CLASH, replies=[BAD, BAD, REBASE])
    w.retest_all()
    assert len(w.prompts) == 2
    assert "Never edit, skip or weaken a test" in w.prompts[0]
    assert not os.path.exists(str(w.repo / "winners" / FILE))
    assert "no longer applies" in read(w.keepers / "README.md").split("## Retired")[1]


def test_a_rebased_keeper_that_passes_stays(tmp_path):
    w = World(tmp_path, new=CLASH, replies=[BAD, REBASE])
    w.retest_all()
    assert "local v10 = 111" in read(w.repo / "winners" / FILE)


# ---- ideas

def test_ideas_are_retested_and_stay_or_retire(tmp_path):
    w = World(tmp_path, winner=False)
    w.bank("good")
    w.bank("dead")
    w.bank("closed", status="unkept")
    w.variant_says = {"good": "under", "dead": "none", "closed": "under"}
    w.retest_all()
    b = w.d.load_state()["bank"]
    assert b["good"]["status"] == "open" and b["good"]["retested"] == "2.6.3"
    assert b["good"]["base_hash"] == ideas.text_hash(MOVED)
    assert b["dead"]["status"] == "retired" and b["dead"]["end"]
    assert b["closed"]["status"] == "unkept" and b["closed"]["retested"] == "2.6.3"
    table = read(w.keepers / "IDEAS.md")
    assert "re-tested on 2.6.3" in table
    assert "dead" in table.split("## Retired")[1] and "good" not in table.split("## Retired")[1]


def test_an_idea_that_does_not_apply_goes_to_repair_then_retires(tmp_path):
    w = World(tmp_path, new=CLASH, winner=False)
    w.bank("x")
    w.retest_all()
    e = w.d.load_state()["bank"]["x"]
    assert len(w.prompts) == 2 and e["status"] == "retired" and "no longer applies" in e["end"]


def test_an_idea_that_now_clears_the_bar_goes_back_for_the_full_gate(tmp_path):
    w = World(tmp_path, winner=False)
    w.bank("x", status="unkept")
    w.retest_all()
    e = w.d.load_state()["bank"]["x"]
    assert e["status"] == "open" and e["kind"] == "failed_tests" and not e["regated"]


def test_retests_are_not_tries_and_count_no_rejects(tmp_path):
    w = World(tmp_path, winner=False)
    for n in range(5):
        w.bank("i%d" % n)
    w.variant_says = {"i": "none"}
    w.retest_all()
    s = w.d.load_state()
    assert (s["tries"], s["tries_today"], s["rejects_in_a_row"], s["bank_today"]) == (0, 0, 0, 0)
    assert all(e["status"] == "retired" for e in s["bank"].values())


def test_retests_run_side_by_side_in_batches(tmp_path):
    w = World(tmp_path, winner=False)
    for n in range(5):
        w.bank("i%d" % n)
    w.d.one_try()
    assert len([b for b in w.pushed if b.startswith("variant/")]) == 2  # the batch size
    r = w.d.load_state()["retest"]
    assert r["active"] and len(r["items"]) == 5 and sum(i["stage"] == "done" for i in r["items"]) == 2


def test_no_new_tries_until_the_pass_is_over(tmp_path):
    w = World(tmp_path, winner=False)
    for n in range(5):
        w.bank("i%d" % n)
    w.d.write_batch = lambda *a: (_ for _ in ()).throw(AssertionError("a new try during the re-test"))
    w.d.bank_round = lambda *a: (_ for _ in ()).throw(AssertionError("a second chance during the re-test"))
    w.retest_all()


def test_waiting_changes_are_banked_and_retested_too(tmp_path):
    w = World(tmp_path, winner=False)
    state = w.d.load_state()
    w.texts["old-p1"] = WINNER
    state["promising"] = [{"id": "p1", "goal": "memory", "file": OTHER, "idea": "waits", "sha": "old-p1",
                           "scores": CLEARS, "why": "lower", "base_key": "k", "base_hash": ideas.text_hash(OLD)}]
    w.d.save_state(state)
    w.retest_all()
    s = w.d.load_state()
    assert s["promising"] == [] and s["bank"]["p1"]["retested"] == "2.6.3"
