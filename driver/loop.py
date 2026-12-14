"""The loop driver. Runs on one PC, does almost nothing there: the testing happens on GitHub's runners.

  python -m driver.loop --config FILE check     show the settings, the pause and whether Wuber's CI is busy
  python -m driver.loop --config FILE init      create ORG/garage (public) and push this folder
  python -m driver.loop --config FILE run       the loop (add --once for a single try)

One round: measure the untouched file once (cached per Wuber commit), ask for "batch" ideas (default 4; a try is
one idea), each for a different file, with up to "parallel_agents" agents at once (default 1), push each as branch variant/<id> so they are measured side by side, reject those
that do not improve, and run the whole suite (branch suite/<id>) only for the best one. The other improvers wait
in state["promising"]. A change that passes is kept (copied into winners/). Then the scoreboard is written.
It never pushes to the WuberAddon account, and before every push it waits while Wuber's own CI is busy.
"""
import argparse
import ctypes
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed

from scorer import calls, desync, moved, rules, words
from . import agent_errors, answer, ideas, plain, prompting, retest

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROTECTED_OWNER = "wuberaddon"
WATCHED_REPO = "WuberAddon/wuber"
OVERFLOW_WHY = "Wuber's checks are borrowing this org's runners: Wuber first"
BUSY_STATES = ("queued", "in_progress", "waiting", "pending", "requested")
STALE_RUN_HOURS = 24
PILOT_PROVIDER = "google-ai-ultra"
BURST_WAIT_SECONDS = 60
BURST_RETRIES = 5
BATCH = 4
PARALLEL = 1
WORDS_HEAD = ("Measured in the fake game (the Lab's photo tour: every screen of Wuber, folded and unfolded, with the "
              "shipped fonts), the words players see:")
PROPOSALS_FILE = "PROPOSALS-UI.md"
SKIPPED_STATES = ("done", "skipped")  # goals.json states the loop passes over (skipped: the maintainer's word)
DESYNC_HEAD = ("Measured in the fake game (whole rides between a rider and a driver window, with lost, doubled, late "
               "and out-of-order addon messages and a /reload or logout mid-ride), the untouched addon:")
RESULT_WORDS = {"keep": "kept", "reject": "rejected", "drop": "dropped", "broken": "no verdict",
                "promising": "promising"}


class Stop(Exception):
    """The loop ends here, with a reason."""


class NoGoal(Stop):
    """No goal can take a try: only a new release (or the maintainer) changes that."""


class CapReached(Stop):
    """A trial's limit is reached and the goal has no "move on": the next trial starts."""

    def __init__(self, why, goal_id):
        super().__init__(why)
        self.goal_id = goal_id


class Paused(Exception):
    """A pause or stop flag exists."""


class Skip(Exception):
    """This variant is given up; the loop goes on."""


class DayUsed(Stop):
    """Today's tries are used: the loop waits for tomorrow (suites of waiting changes still run)."""


class NoAnswer(Stop):
    """No agent answered this one prompt. The loop ends only if none of the round's prompts was answered."""


def sh(cmd, cwd=None, stdin=None, env=None, timeout=600):
    """-> (exit code, stdout, stderr). Tests replace this."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    try:
        p = subprocess.run(cmd, cwd=cwd, input=stdin, env=env, capture_output=True, encoding="utf-8",
                           errors="replace", timeout=timeout, creationflags=flags)
    except subprocess.TimeoutExpired:
        return 124, "", "timed out"
    except OSError as e:
        return 127, "", str(e)
    return p.returncode, p.stdout, p.stderr


NETWORK_ERROR = re.compile(r"timed out|timeout|dial tcp|no such host|connection|connectex|rate limit|HTTP 5\d\d|"
                           r"\bEOF\b|TLS handshake|network is", re.I)


def lower_priority():
    if os.name == "nt":
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k.SetPriorityClass(k.GetCurrentProcess(), 0x4000)  # below normal
    else:
        os.nice(5)


def cap_cpu(percent):
    """Windows only: a hard CPU cap (percent of the whole PC) on this process and everything it starts."""
    if os.name != "nt" or not percent:
        return False
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = ctypes.c_void_p
    k.GetCurrentProcess.restype = ctypes.c_void_p
    k.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    k.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    job = k.CreateJobObjectW(None, None)
    rate = (ctypes.c_uint32 * 2)(0x1 | 0x4, int(percent * 100))  # enabled, hard cap
    if not job or not k.SetInformationJobObject(job, 15, ctypes.byref(rate), ctypes.sizeof(rate)):
        return False
    return bool(k.AssignProcessToJobObject(job, k.GetCurrentProcess()))


def load_config(path):
    with open(path, encoding="utf-8-sig") as fh:
        cfg = json.load(fh)
    for key in ("org_file", "pause_flags", "state_dir", "source_tree", "agents"):
        if not cfg.get(key):
            raise Stop("the settings file lacks %r" % key)
    return cfg


def org_name(cfg):
    try:
        with open(cfg["org_file"], encoding="utf-8-sig") as fh:
            name = fh.read().strip()
    except OSError:
        raise Stop("no organisation name yet: write it into %s" % cfg["org_file"])
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})", name):
        raise Stop("not a GitHub organisation name: %r" % name[:60])
    if name.lower() == PROTECTED_OWNER:
        raise Stop("the garage never runs under the WuberAddon account")
    return name


def push_url(org, repo="garage"):
    """The only address this program ever pushes to."""
    if org.lower() == PROTECTED_OWNER or "/" in org or "/" in repo:
        raise Stop("refusing to push to %s/%s" % (org, repo))
    return "https://github.com/%s/%s.git" % (org, repo)


def paused(cfg):
    """The first pause or stop flag that exists, else None."""
    for flag in cfg["pause_flags"]:
        if os.path.exists(flag):
            return flag
    return None


def busy_runs(runs, now):
    """The runs of Wuber's CI that are queued or running. Runs older than a day are stuck, not busy."""
    busy = []
    for r in runs:
        if r.get("status") not in BUSY_STATES:
            continue
        try:
            made = datetime.datetime.fromisoformat(r["createdAt"].replace("Z", "+00:00"))
        except (KeyError, ValueError):
            busy.append(r)
            continue
        if (now - made).total_seconds() < STALE_RUN_HOURS * 3600:
            busy.append(r)
    return busy


def fresh_state():
    """tries, kept, rejects_in_a_row and files count for the goal being worked on ("goal"); a goal's counts move to
    past_goals when the next goal starts. exhausted: goals that used up their trial (not goals.json's hand-set state)."""
    return {"tries": 0, "kept": 0, "rejects_in_a_row": 0, "broken_in_a_row": 0, "files": {}, "seen": [],
            "history": [], "pending": None, "promising": [], "base_run": None, "day": "", "tries_today": 0,
            "goal": None, "past_goals": {}, "exhausted": {}, "stopped": None, "bank": {}, "bank_files": {},
            "bank_day": "", "bank_today": 0}


def counters(state, goal_id):
    """The counters (tries, kept, rejects_in_a_row, files) of goal_id: the live ones when they belong to it, else its
    saved ones in past_goals (a repair of an older goal's idea counts there, never against the goal being worked)."""
    if state.get("goal") in (None, goal_id):
        return state
    past = state.setdefault("past_goals", {}).setdefault(goal_id, {})
    for k, v in (("tries", 0), ("kept", 0), ("rejects_in_a_row", 0), ("files", {})):
        past.setdefault(k, v)
    return past


def file_state(state, path):
    return state["files"].setdefault(path, {"kept": 0, "rejects_in_a_row": 0, "added": 0, "ideas": [], "done": False})


COUNTERS = ("tries", "kept", "rejects_in_a_row", "files")


def switch_goal(state, goal_id):
    """Makes goal_id the goal the counters belong to. The old goal's counters are kept in past_goals."""
    current = state.get("goal")
    if current is None:  # a state from before goals could change: its counters belong to the goal of its history
        current = state["history"][-1]["goal"] if state["history"] else goal_id
        state["goal"] = current
    if current == goal_id:
        return
    past = state.setdefault("past_goals", {})
    past[current] = {k: state[k] for k in COUNTERS}
    state.update({"tries": 0, "kept": 0, "rejects_in_a_row": 0, "files": {}}, **past.pop(goal_id, {}))
    state["goal"] = goal_id


def used_up(goal, state):
    """Why the goal can take no more tries (its trial's limits), or None."""
    t = goal["trial"]
    rejects = t.get("move_on_after_rejects_in_a_row", t.get("stop_after_rejects_in_a_row"))
    if state["tries"] >= t["tries"]:
        return "%d tries used" % state["tries"]
    if state["kept"] >= t["max_kept"]:
        return "%d changes kept" % state["kept"]
    if state["rejects_in_a_row"] >= rejects:
        return "%d rejects in a row" % state["rejects_in_a_row"]
    if all(file_state(state, e["path"])["done"] for e in goal["files"]):
        return "every file of goal %s is used up" % goal["id"]
    return None


def exhaust(state, goal, why):
    """Marks the goal used up in the state (goals.json is not touched) and leaves a line for the log."""
    state.setdefault("exhausted", {})[goal["id"]] = {
        "why": why, "tries": state["tries"], "kept": state["kept"],
        "when": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}
    state.setdefault("log_lines", []).append("goal %s is used up (%s): moving on to the next ready goal" % (goal["id"], why))


def check_change(goal, source, new, added_so_far):
    """The rules on a change (scorer/rules.py), and for a goal scored by words its rule on texts: they may only get
    shorter or go. -> [added, removed] lines, or rules.Refused."""
    lines = rules.check_rules(source, new, added_so_far, goal["diff_rules"])
    if goal.get("scorer") == "words":
        why = words.text_rule(source, new)
        if why:
            e = rules.Refused(why)
            e.lines = lines
            raise e
    return lines


OLD_COLUMNS = "| when (UTC) | id | file | idea | words | page | look |\n|---|---|---|---|---|---|---|"
COLUMNS = "| when (UTC) | id | file | idea | words | tests to update | page | look |\n|---|---|---|---|---|---|---|---|\n"
PROPOSALS_HEAD = """# UI proposals (goal 5, ui-simple)

Kept changes of the visible goal. Each one is a PROPOSAL: it lowered the words players see on Wuber's screens, the
whole layout check (every window, size and language) found no new problem, the button and probe gates and the whole
test suite passed with the same counts. Where "tests to update" is not 0, that many tests failed on the change only
because they check the old wording (or a layout built on it): the page names each one and the text that ties it to
the change; every other test passed. Nothing here reaches Wuber without the maintainer's look: he approves them
in batches, and an approved one becomes an ordinary pull request (its listed tests are updated in it, and its new
English texts then go through Wuber's own translation step). Each line links its page: the idea, the numbers, the
texts before and after on the screens that changed, the tests to update, and the changed file (winners/).

""" + COLUMNS


def proposals_head():
    return PROPOSALS_HEAD


def _cell(text):
    return str(text).replace("|", "/").replace("\n", " ")


def add_proposal_line(index, winner, page):
    s = (winner.get("scores") or {}).get("words_total") or {}
    nums = "%s -> %s" % (s.get("untouched", "?"), s.get("variant", "?"))
    row = "| %s | %s | %s | %s | %s | %d | [page](%s) | waiting |\n" % (
        datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M"), winner["id"], winner["file"],
        _cell(winner.get("idea", ""))[:160], nums, len(winner.get("tests_to_update") or []), page)
    if OLD_COLUMNS in index:  # a file from before the column: its rows get "-" there
        top, _, rows = index.partition(OLD_COLUMNS)
        index = top + COLUMNS + rows.lstrip("\n").replace("| [page](", "| - | [page](")
    if "| " + winner["id"] + " |" in index:
        return index
    return index + ("" if index.endswith("\n") else "\n") + row


def proposal_page(winner):
    lines = ["# Proposal %s" % winner["id"], "",
             "- file: `%s` (the changed file: [winners/%s](../winners/%s))" % (winner["file"], winner["file"], winner["file"]),
             "- idea: %s" % winner.get("idea", ""),
             "- result: %s" % winner.get("why", ""), ""]
    for k, v in sorted((winner.get("scores") or {}).items()):
        lines.append("- %s: %s -> %s" % (k, v.get("untouched"), v.get("variant")))
    lines += ["", "## The screens that changed (the texts that show, 1920x1080 at size 1, before and after)", "",
              "The fake game draws no pictures; these are the texts the layout check counted on each shot. The Lab's "
              "photo tour in the game shows the same screens (Wuber Lab: Photo tour).", ""]
    for shot in winner.get("proposal") or []:
        b, a = shot.get("words") or ["?", "?"]
        lines.append("### %s: %s -> %s words" % (shot.get("shot"), b, a))
        lines.append("")
        for t in shot.get("before_only") or []:
            lines.append("- before: %s" % t)
        for t in shot.get("after_only") or []:
            lines.append("- after: %s" % t)
        lines.append("")
    listed = winner.get("tests_to_update") or []
    if listed:
        lines += ["## Tests to update (%d)" % len(listed), "",
                  "These tests fail on the change only because they check the old wording (or a layout built on it): "
                  "the gate tied each one to a text the change removed. Every other test passed with the same counts, "
                  "and the button and probe gates passed unchanged. If the proposal is taken, these tests are updated "
                  "in the same pull request.", ""]
        for t in listed:
            lines.append("- `%s:%s` %s" % (t.get("file", "?"), t.get("at", "?"), t.get("test", "?")))
            lines.append("  - it says: %s" % " ".join(str(t.get("says", "")).split()))
            lines.append("  - listed because: %s" % moved.why_words(t))
        lines.append("")
    if winner.get("diff"):
        lines += ["## The change", "", "```diff", winner["diff"].rstrip("\n"), "```", ""]
    return "\n".join(lines) + "\n"


def goal_name(goal):
    return "goal %s (%s)" % (goal.get("priority", "?"), goal["id"])


def next_target(goals, state):
    """(goal, file entry) in the fixed goal order, or Stop with the reason.
    A goal whose trial has "move_on_after_rejects_in_a_row" is marked exhausted when any of its limits is reached, and
    the next ready goal is worked on; the loop stops only when no ready goal is left. A goal without it stops the loop."""
    used = None
    for goal in sorted(goals["goals"], key=lambda g: g["priority"]):
        if goal["state"] in SKIPPED_STATES:
            continue
        if goal["id"] in state.get("exhausted", {}):
            used = goal
            continue
        if goal["state"] != "ready":
            if used:
                raise NoGoal("%s used up, %s needs building" % (goal_name(used), goal_name(goal)))
            raise NoGoal("the next goal (%s) is not ready: it waits for tools or the maintainer" % goal["id"])
        switch_goal(state, goal["id"])
        why = used_up(goal, state)
        if why and "move_on_after_rejects_in_a_row" not in goal["trial"]:
            raise CapReached(why, goal["id"])
        if why:
            exhaust(state, goal, why)
            used = goal
            continue
        return goal, next(e for e in goal["files"] if not file_state(state, e["path"])["done"])
    if used:
        raise NoGoal("%s used up and no ready goal is left" % goal_name(used))
    raise NoGoal("every goal is done")


def held_files(state):
    """Files whose kept change is still being re-tested: a new try would be built on a file that may change back."""
    rt = state.get("retest") or {}
    return {i["file"] for i in rt.get("items", []) if i["type"] == "keeper" and i["stage"] != "done"} if rt.get("active") else set()


def next_targets(goals, state, count):
    """(goal, up to count different files of it that are not used up), or Stop with the reason.
    One idea per file in a batch; the files with the fewest ideas so far go first, so a batch spreads over the list."""
    goal, _ = next_target(goals, state)
    entries, held = [], held_files(state)
    for entry in goal["files"]:
        if entry["path"] not in held and not file_state(state, entry["path"])["done"] and entry["path"] not in [e["path"] for e in entries]:
            entries.append(entry)
    order = {e["path"]: i for i, e in enumerate(entries)}
    entries.sort(key=lambda e: (len(file_state(state, e["path"])["ideas"]), order[e["path"]]))
    return goal, entries[:max(1, count)]


def decide(score, pending):
    """'keep', 'reject' or 'broken'. Only a complete score for exactly the pushed commit can keep anything."""
    if not isinstance(score, dict) or score.get("id") != pending["id"] or score.get("sha") != pending["sha"]:
        return "broken"
    if score.get("complete") is not True:
        return "broken"
    return "keep" if score.get("keep") is True else "reject"


def gain(scores):
    """How much a measured change saves: the sum over the scores of the share saved. Bigger is better."""
    return sum((s["untouched"] - s["variant"]) / float(s["untouched"]) for s in (scores or {}).values() if s["untouched"])


def add_history(state, goal, pending, outcome, why, scores=None):
    state["history"].append({"id": pending["id"], "goal": goal["id"], "file": pending["file"], "idea": pending["idea"],
                             "result": outcome, "why": why, "scores": scores or {},
                             "when": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")})


def record(state, goal, pending, outcome, why, scores=None, defer=False):
    """Counts one result. An idea is one try however many results it gets (promising first, kept later).
    defer: a reject that went into the ideas bank (or a regate, repair or stack try): it counts as a reject only when
    the banked idea ends unkept (count_unkept)."""
    c = counters(state, goal["id"])
    f = file_state(c, pending["file"])
    per = goal["trial"]["per_file"]
    if outcome == "broken":
        state["broken_in_a_row"] += 1
    else:
        state["broken_in_a_row"] = 0
        if not pending.get("counted"):
            pending["counted"] = True
            c["tries"] += 1
            f["ideas"] = (f["ideas"] + [pending["idea"]])[-20:]
        if outcome == "keep":
            c["kept"] += 1
            f["kept"] += 1
            f["added"] += pending.get("added", 0)
            f["rejects_in_a_row"] = c["rejects_in_a_row"] = 0
        elif outcome == "reject" and not defer:
            f["rejects_in_a_row"] += 1
            c["rejects_in_a_row"] += 1
        if f["kept"] >= per["max_kept"] or f["rejects_in_a_row"] >= per["move_on_after_rejects_in_a_row"]:
            f["done"] = True
    add_history(state, goal, pending, outcome, why, scores)


def count_unkept(state, goal, entry):
    """A banked idea ended unkept: now it counts as the reject it was."""
    c = counters(state, goal["id"])
    f = file_state(c, entry["file"])
    f["rejects_in_a_row"] += 1
    c["rejects_in_a_row"] += 1
    if f["rejects_in_a_row"] >= goal["trial"]["per_file"]["move_on_after_rejects_in_a_row"]:
        f["done"] = True


def scoreboard(state):
    """(SCOREBOARD.md text, scoreboard.json text)."""
    data = {k: state[k] for k in ("tries", "kept", "history")}
    data["goal"] = state.get("goal")
    data["past_goals"] = {g: {k: v[k] for k in ("tries", "kept")} for g, v in (state.get("past_goals") or {}).items()}
    data["exhausted"] = state.get("exhausted") or {}
    head = "%d tries, %d kept." % (state["tries"], state["kept"])
    if state.get("goal"):
        head = "Goal %s: %s" % (state["goal"], head)
    for g, v in data["past_goals"].items():
        head += " Goal %s before it: %d tries, %d kept." % (g, v["tries"], v["kept"])
    lines = ["# Scoreboard", "", head, "",
             "| When | Goal | File | Result | Numbers (before, after) | Idea | Why |",
             "|---|---|---|---|---|---|---|"]

    def cell(text):
        return " ".join(str(text).split()).replace("|", "/")[:160]

    for h in reversed(state["history"]):
        nums = "; ".join("%s %s, %s" % (k, s["untouched"], s["variant"]) for k, s in sorted(h["scores"].items())
                         if isinstance(s, dict) and "untouched" in s)
        result = RESULT_WORDS.get(h["result"], h["result"])
        lines.append("| %s | %s | %s | %s | %s | %s | %s |" % (
            h["when"], h.get("goal", ""), h["file"], result, nums, cell(h["idea"]), cell(h["why"])))
    return "\n".join(lines) + "\n", json.dumps(data, indent=1) + "\n"


def upgrade_pending(p):
    """A variant pushed by the one-at-a-time loop: its own run does everything, so wait for it as a suite run."""
    if not p or "items" in p:
        return p
    item = dict(p, suite_sha=p["sha"], suite_branch="variant/" + p["id"], suite_pushed=bool(p.get("pushed")), scores={})
    return {"phase": "suite", "goal": p["goal"], "items": [item]}


class Driver(retest.Retester):
    stop_error, skip_error, no_answer_error = Stop, Skip, NoAnswer

    def __init__(self, cfg, repo=REPO_DIR, run=sh, sleep=time.sleep, log=None):
        self.cfg, self.repo, self.run, self.sleep = cfg, repo, run, sleep
        self.first_source = cfg["source_tree"] if "source_tree" in cfg else None  # the copy of the first pin
        self.log = log or (lambda msg: print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True))
        self.gate = threading.Lock()  # held while the agents back off together
        self.bursts = 0               # back-offs so far
        self.halt_lock = threading.Lock()
        self.halted = None            # why no agent may be started any more this round
        self.beside = None            # (org, goals, state) while a re-test runs beside new tries
        self.beside_busy = False
        self.beside_at = None         # when the re-test was last looked at
        self.started = time.monotonic()
        self.fails = 0                # halts in a row: the wait grows with them
        self.pi_down = None           # the flag name while Pi cannot answer (sign-in, quota)
        self.github_down = False      # the last look at a run got no answer from GitHub

    # ---- waiting instead of stopping

    def backoff(self, n):
        first = self.cfg.get("retry_first_seconds", 60)
        return min(first * 2 ** min(max(n - 1, 0), 16), self.cfg.get("retry_max_seconds", 1800))

    def note_waiting(self, why, seconds):
        """One line for the status page (waiting.json: apart from state.json, whose owner is mid-round)."""
        now = datetime.datetime.now(datetime.timezone.utc)
        self.write_waiting({"why": str(why)[:400], "since": now.isoformat(timespec="seconds"),
                            "next_try": (now + datetime.timedelta(seconds=seconds)).isoformat(timespec="seconds")})

    def clear_waiting(self):
        if os.path.exists(os.path.join(self.cfg["state_dir"], "waiting.json")):
            self.write_waiting({})

    def write_waiting(self, data):
        try:
            os.makedirs(self.cfg["state_dir"], exist_ok=True)
            path = os.path.join(self.cfg["state_dir"], "waiting.json")
            with open(path + ".new", "w", encoding="utf-8") as fh:
                json.dump(data, fh)
            os.replace(path + ".new", path)
        except OSError as e:  # the status line never stops the loop
            self.log("cannot write waiting.json: %s" % e)

    def wait_out(self, why):
        """Something that used to end the loop: wait (longer each time, at most retry_max_seconds), then go on."""
        self.fails += 1
        wait = self.backoff(self.fails)
        self.log("waiting %d s, then going on: %s" % (wait, why))
        self.note_waiting(why, wait)
        self.nap(wait)
        self.unlock_git()

    def park_pending(self):
        """A given-up change that would fail the same way every time is set aside (kept in state.json, not lost)."""
        state = self.load_state()
        if state.get("pending"):
            state["parked"] = (state.get("parked") or [])[-19:] + [state["pending"]]
            state["pending"] = None
            self.save_state(state)

    def unlock_git(self):
        """A git index.lock left by a crash or a PC restart would block every commit: moved aside, never deleted."""
        lock = os.path.join(self.repo, ".git", "index.lock")
        try:
            if time.time() - os.path.getmtime(lock) > 600:
                self.move_aside(lock)
        except OSError:
            pass

    def move_aside(self, path):
        folder = os.path.join(os.path.dirname(path), "_to_delete")
        os.makedirs(folder, exist_ok=True)
        os.replace(path, os.path.join(folder, "%s.%d" % (os.path.basename(path), time.time_ns())))

    def flags_folder(self):
        return self.cfg.get("flags_dir") or os.path.dirname(self.cfg.get("org_file") or self.cfg["state_dir"])

    PI_FLAGS = ("garage-relogin.flag", "garage-quota.flag")

    def clear_pi_flags(self):
        """Pi answers again: its flags move aside."""
        self.pi_down = None
        for name in self.PI_FLAGS:
            path = os.path.join(self.flags_folder(), name)
            if os.path.exists(path):
                try:
                    self.move_aside(path)
                    self.log("Pi answers again: %s moved aside" % name)
                except OSError as e:
                    self.log("cannot move %s aside: %s" % (name, e))

    def probe_pi(self):
        """One tiny question to the pilot agent. -> True when it answers."""
        root = os.path.join(self.cfg["state_dir"], "agent")
        os.makedirs(root, exist_ok=True)
        work = tempfile.mkdtemp(dir=root, prefix="p-")
        prompt_file = os.path.join(work, "prompt.md")
        prompt = "Answer with the one word OK.\n"
        with open(prompt_file, "w", encoding="utf-8") as fh:
            fh.write(prompt)
        for agent in self.cfg["agents"]:
            exe = shutil.which(agent["command"][0])
            if not exe:
                continue
            cmd = [exe] + [a.replace("{prompt_file}", prompt_file) for a in agent["command"][1:]]
            code, out, _ = self.run(cmd, cwd=work, stdin=prompt if agent.get("stdin") else None,
                                    timeout=agent.get("timeout_seconds", 900))
            if code == 0 and out.strip():
                return True
        return False

    def wait_for_pi(self):
        """While Pi cannot answer (sign-in expired, allowance used up): no ideas are asked for (no tries are burnt),
        a tiny question is tried with growing waits, and the re-test's finished runs are still read."""
        n = 0
        while self.pi_down:
            n += 1
            wait = self.backoff(n)
            why = ("Pi needs signing in again (run pi, then /login): the garage goes on by itself"
                   if self.pi_down == "garage-relogin.flag" else "Pi's usage limit: waiting for it to reset")
            self.note_waiting(why, wait)
            self.nap(wait)
            try:
                self.side_work()
            except Paused:
                raise
            except Exception as e:
                self.log("re-test while waiting for Pi: %s" % e)
            if self.probe_pi():
                self.clear_pi_flags()
        self.halted = None

    # ---- the next trial

    def next_trial(self, state=None, capped=None):
        """The trial's limits are reached and no goal is left: fresh counters for the used-up ready goals (the old ones
        are kept under before_trials; each file's ideas and added lines stay). -> True when something reopened."""
        state = self.load_state() if state is None else state
        with open(os.path.join(self.repo, "goals.json"), encoding="utf-8") as fh:
            ready = {g["id"] for g in json.load(fh)["goals"] if g["state"] == "ready"}
        again = ready & (set(state.get("exhausted") or {}) | {capped})
        if not again:
            return False
        old = {k: state.get(k) for k in COUNTERS + ("goal", "past_goals", "exhausted")}
        state["before_trials"] = (state.get("before_trials") or [])[-9:] + [json.loads(json.dumps(old))]
        for gid in again:
            state.get("exhausted", {}).pop(gid, None)
            c = state if state.get("goal") == gid else (state.get("past_goals") or {}).get(gid)
            if c is None:
                continue
            c.update(tries=0, kept=0, rejects_in_a_row=0)
            for f in c.get("files", {}).values():
                f.update(kept=0, rejects_in_a_row=0, done=False)
        state["trial_number"] = state.get("trial_number", 1) + 1
        self.save_state(state)
        self.log("trial %d starts: %s" % (state["trial_number"], ", ".join(sorted(again))))
        return True

    # ---- small things

    def must(self, cmd, **kw):
        code, out, err = self.run(cmd, **kw)
        if code:
            raise Stop("%s failed (%d): %s" % (" ".join(cmd[:4]), code, (err or out).strip()[-400:]))
        return out

    def git(self, *args, env=None):
        return self.must(["git", "-C", self.repo] + list(args), env=env).strip()

    def check_pause(self):
        flag = paused(self.cfg)
        if flag:
            raise Paused(flag)

    def nap(self, seconds):
        """Sleeps in small steps so a pause is seen quickly."""
        while seconds > 0:
            self.check_pause()
            self.sleep(min(seconds, 15))
            seconds -= 15

    def load_state(self):
        path = os.path.join(self.cfg["state_dir"], "state.json")
        if not os.path.exists(path):
            return fresh_state()
        with open(path, encoding="utf-8") as fh:
            return dict(fresh_state(), **json.load(fh))

    def save_state(self, state):
        os.makedirs(self.cfg["state_dir"], exist_ok=True)
        path = os.path.join(self.cfg["state_dir"], "state.json")
        with open(path + ".new", "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=1)
        os.replace(path + ".new", path)

    def parallel(self):
        """How many agents at once. "parallel_ramp" {"to": n, "after_seconds": s} raises it once this run has gone on
        that long (a quota or burst stop ends the run first, so the higher figure is only reached without one)."""
        ramp = self.cfg.get("parallel_ramp")
        if ramp and time.monotonic() - self.started >= ramp["after_seconds"]:
            return ramp["to"]
        return self.cfg.get("parallel_agents", PARALLEL)

    # ---- Wuber's CI

    def overflow_borrowing(self):
        """Wuber's checks first (the maintainer, 14 Dec 2026): while Wuber's CI borrows this org's runners (its overflow
        repository), the garage starts no new scoring run; running ones finish. Read from the file named by
        "overflow_yield_file" (written every minute by the PC's CI overflow watcher). No setting, no file, or a file
        older than 5 minutes never blocks the garage."""
        path = self.cfg.get("overflow_yield_file")
        if not path:
            return None
        try:
            with open(path, encoding="utf-8") as fh:
                y = json.load(fh)
            age = time.time() - float(y.get("time", 0))
        except (OSError, ValueError, TypeError, AttributeError):
            return None
        if age > 300 or not y.get("borrowing"):
            return None
        return "%s (%s runs)" % (OVERFLOW_WHY, y.get("overflow_runs", 0))

    def wuber_busy(self):
        """Why we must wait, or None. Read only. No answer from GitHub counts as busy."""
        why = self.overflow_borrowing()
        if why:
            return why
        if not self.cfg.get("wait_for_wuber_ci", True):
            return None  # separation test 10 Dec: the org has its own runner pool
        code, out, err = self.run(["gh", "run", "list", "-R", WATCHED_REPO, "-L", "100", "--json", "status,createdAt"])
        if code:
            return "cannot read Wuber's CI: %s" % err.strip()[-200:]
        try:
            runs = json.loads(out)
        except ValueError:
            return "cannot read Wuber's CI: not JSON"
        n = len(busy_runs(runs, datetime.datetime.now(datetime.timezone.utc)))
        return "%d of Wuber's workflow runs are queued or running" % n if n else None

    def wait_for_quiet(self):
        wait = self.cfg.get("backoff_seconds", 120)
        while True:
            self.check_pause()
            why = self.wuber_busy()
            if not why:
                self.clear_waiting()
                return
            if why.startswith(OVERFLOW_WHY):  # look again soon: the runners come back as soon as Wuber is done
                short = self.cfg.get("overflow_yield_wait_seconds", 60)
                self.log("waiting %d s: %s" % (short, why))
                self.note_waiting(why, short)
                self.nap(short)
                continue
            self.log("backing off %d s: %s" % (wait, why))
            self.note_waiting(why, wait)
            self.nap(wait)
            wait = min(wait * 2, self.cfg.get("backoff_max_seconds", 900))

    def push(self, org, refspec):
        url = push_url(org)
        self.wait_for_quiet()
        self.check_pause()
        self.must(["git", "-C", self.repo, "-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential",
                   "push", url, refspec])

    # ---- scrub

    def scrub(self, files):
        """files: {relative path: text}. Everything is checked before it can leave the PC."""
        s = self.cfg.get("scrub")
        if not s:
            raise Stop("no scrub check configured: nothing is pushed without it")
        root = os.path.join(self.cfg["state_dir"], "scrub")
        os.makedirs(root, exist_ok=True)
        stage = tempfile.mkdtemp(dir=root)
        for rel, text in files.items():
            path = os.path.join(stage, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(text.encode("utf-8", "surrogateescape"))
        for patterns in s["pattern_files"]:
            code, out, err = self.run([sys.executable, s["checker"], stage, "--patterns", patterns])
            if code:
                return False
        return True

    # ---- the coding agent

    def stop_with_flag(self, name, message):
        """Leaves a flag file for the maintainer (added to, never overwritten) and ends the loop."""
        folder = self.cfg.get("flags_dir") or os.path.dirname(self.cfg.get("org_file", ""))
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        with open(path, "a", encoding="utf-8", errors="replace") as fh:
            fh.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), message))
        raise Stop("%s (see %s)" % (message, path))

    def check_halt(self):
        if self.halted:
            raise Stop(self.halted)

    def halt(self, name, message):
        """Stops every agent of the round and writes the flag, once however many agents hit the same error."""
        with self.halt_lock:
            self.check_halt()
            try:
                self.stop_with_flag(name, message)
            except Stop as e:
                self.pi_down = name if name in self.PI_FLAGS else self.pi_down
                self.halted = str(e)
                raise

    def back_off(self, seen):
        """All agents wait together. seen: the back-off count when the limited call started; several calls that were
        running side by side and hit the same limit cause one wait, not one each."""
        with self.gate:
            if self.bursts == seen:
                self.bursts += 1
                self.nap(BURST_WAIT_SECONDS)

    def run_agent(self, agent, cmd, prompt, work):
        """Runs one agent. The pilot's own errors are handled here: they never fall through to the next agent."""
        retries = 0
        while True:
            with self.gate:  # nobody starts during a back-off
                seen = self.bursts
            self.check_halt()
            self.check_pause()
            code, out, err = self.run(cmd, cwd=work, stdin=prompt if agent.get("stdin") else None,
                                      timeout=agent.get("timeout_seconds", 900))
            kind = agent_errors.classify(code, out, err) if PILOT_PROVIDER in agent["command"] else None
            said = " ".join((err.strip() or out.strip()).split())[-400:]
            if kind == agent_errors.BURST and retries < BURST_RETRIES:
                retries += 1
                self.log("agent %s: burst limit, retry %d of %d in %d s" % (
                    agent["name"], retries, BURST_RETRIES, BURST_WAIT_SECONDS))
                self.back_off(seen)
                continue
            if kind == agent_errors.BURST:
                self.halt("garage-quota.flag", "still limited after %d retries, round stopped: %s" % (
                    BURST_RETRIES, said))
            if kind == agent_errors.QUOTA:
                self.halt("garage-quota.flag", "monthly allowance reached: %s" % said)
            if kind == agent_errors.SIGNIN:
                self.halt("garage-relogin.flag", "sign-in expired, run /login in Pi: %s" % said)
            if kind == agent_errors.UNSUPPORTED:
                raise Skip("agent %s: unsupported request: %s" % (agent["name"], said))
            return code, out, err

    def ask_agent(self, prompt):
        """Tries each configured agent command in order, in a work folder of its own. -> its answer text."""
        root = os.path.join(self.cfg["state_dir"], "agent")
        os.makedirs(root, exist_ok=True)
        work = tempfile.mkdtemp(dir=root, prefix="a-")
        prompt_file = os.path.join(work, "prompt.md")
        with open(prompt_file, "w", encoding="utf-8", errors="surrogateescape") as fh:
            fh.write(prompt)
        for agent in self.cfg["agents"]:
            exe = shutil.which(agent["command"][0])
            if not exe:
                self.log("agent %s: not installed" % agent["name"])
                continue
            cmd = [exe] + [a.replace("{prompt_file}", prompt_file) for a in agent["command"][1:]]
            code, out, err = self.run_agent(agent, cmd, prompt, work)
            if code == 0 and out.strip():
                if not self.halted:
                    self.clear_pi_flags()
                return out
            self.log("agent %s failed (%d): %s" % (agent["name"], code, err.strip()[-200:]))
        raise NoAnswer("no coding agent gave an answer")

    def make_prompt(self, entry, state, goal=None, base=None):
        """-> (prompt, the target file's text). The goal names its own page ("prompt"); a goal 2 base measurement
        brings the file's busiest functions, which go into the prompt."""
        rel = entry["path"]
        try:
            waiting = [i["idea"] for i in state["promising"] if i["file"] == rel]
            hot = []
            head = prompting.HOT_HEAD
            spots = base.get("hot", {}).get(rel) if isinstance(base, dict) and isinstance(base.get("hot"), dict) else None
            if (goal or {}).get("scorer") == "words" and isinstance(base, dict) and base.get("shots"):
                head = WORDS_HEAD
                hot = words.summary_lines(base) + words.hot_lines(spots)
            elif spots and (goal or {}).get("scorer") == "desync":
                head = DESYNC_HEAD
                hot = desync.summary_lines(base) + desync.hot_lines(spots)
            elif spots:
                hot = calls.hot_lines(spots, prompting.current_text(self.repo, self.cfg["source_tree"], rel))
            return prompting.build_prompt(self.repo, self.cfg["source_tree"], rel,
                                          file_state(state, rel)["ideas"] + waiting,
                                          page=(goal or {}).get("prompt", "prompt.md"), hot=hot, hot_head=head,
                                          listed=moved.settings(goal or {}) is not None,
                                          leads=entry.get("leads") or ())
        except prompting.Refused as e:
            raise Stop("refused to build the prompt: %s" % e)

    def make_variant(self, goal, entry, state, source, reply, number):
        """-> (pending, new file text) or (pending, None) when the answer is refused before any push."""
        rel = entry["path"]
        f = file_state(state, rel)
        idea, edits, refused = answer.parse_answer(reply, rel, source)
        vid = "%s-%d" % (time.strftime("%Y%m%d-%H%M%S", time.gmtime()), number)
        pending = {"id": vid, "goal": goal["id"], "file": rel, "idea": idea[:200] or "(no idea given)", "sha": "",
                   "added": 0, "why": ""}
        if refused:
            pending["why"] = refused[0]
            return pending, None
        new = rules.apply_edits(source, edits)
        checksum = rules.change_checksum(rel, new)
        if checksum in state["seen"]:
            pending["why"] = "this change was tried before"
            return pending, None
        state["seen"].append(checksum)
        try:
            added, removed = check_change(goal, source, new, f["added"])
        except rules.Refused as e:
            pending["why"] = "rules: %s" % e
            return pending, None
        pending["added"] = added - removed
        pending["base_hash"] = ideas.text_hash(source)
        pending["diff"] = ideas.diff_text(rel, source, new)
        return pending, new

    def commit_files(self, files, parent, message):
        """A commit on top of parent with these files, made without touching the working folder.
        None when the scrub check refuses them."""
        if not self.scrub(files):
            return None
        os.makedirs(self.cfg["state_dir"], exist_ok=True)
        tmp = tempfile.mkdtemp(dir=self.cfg["state_dir"], prefix="index-")
        env = dict(os.environ, GIT_INDEX_FILE=os.path.join(tmp, "index"))
        self.git("read-tree", parent, env=env)
        for n, (rel, body) in enumerate(files.items()):
            path = os.path.join(tmp, "blob%d" % n)
            with open(path, "wb") as fh:
                fh.write(body.encode("utf-8", "surrogateescape"))
            blob = self.git("hash-object", "-w", "--no-filters", path)
            self.git("update-index", "--add", "--cacheinfo", "100644,%s,%s" % (blob, rel), env=env)
        tree = self.git("write-tree", env=env)
        return self.git("commit-tree", tree, "-p", parent, "-m", message)

    def meta(self, item):
        data = {"id": item["id"], "goal": item["goal"], "file": item["file"], "idea": item["idea"],
                "added_so_far": item.get("added_so_far", 0)}
        if item.get("retest"):
            data["retest"] = True
        return json.dumps(data, indent=1) + "\n"

    def commit_variant(self, pending, text, base):
        """The changed file plus the cached measurement of the untouched one, so the runner measures only the change."""
        if isinstance(base, dict) and "texts" in base:  # (goal 5) the runner measures the untouched tree again itself
            base = {k: v for k, v in base.items() if k not in ("texts", "hot")}
        files = {"variant/meta.json": self.meta(pending), "variant/" + pending["file"]: text,
                 "variant/base.json": json.dumps(base, sort_keys=True) + "\n"}
        return self.commit_files(files, "HEAD", "variant %s" % pending["id"])

    # ---- the untouched file's measurement, once per Wuber commit

    def base_key(self, goals, rel, goal=None):
        """Changes when the Wuber commit, the measuring code or the file's kept winner changes, and per goal for a goal
        with its own scorer (goal 2: scorer/calls.py and calls.lua)."""
        h = hashlib.sha256(goals["wuber_commit"].encode())
        winner = os.path.join(self.repo, "winners", rel)
        paths = [(os.path.join(self.repo, "scorer", "measure.py"), "")]
        if goal and goal.get("scorer"):
            h.update(b"\0goal\0" + goal["id"].encode())
            # the base run lists the hot spots of the goal's files: a longer list is measured again
            h.update("\0".join(e["path"] for e in goal.get("files", [])).encode())
            name = goal["scorer"]
            paths += [(os.path.join(self.repo, "scorer", name + ".py"), name + ".py"),
                      (os.path.join(self.repo, "scorer", name + ".lua"), name + ".lua")]
        for path, label in paths + [(winner, rel)]:
            if os.path.exists(path):
                with open(path, "rb") as fh:
                    h.update(b"\0" + label.encode() + b"\0" + fh.read().replace(b"\r\n", b"\n"))
        return h.hexdigest()[:16]

    def base_path(self, key):
        return os.path.join(self.cfg["state_dir"], "base", key + ".json")

    def start_base(self, org, goal, rel, key):
        """Pushes the measurement of the untouched tree (branch base/<name>). -> the run."""
        name = "%s-%s" % (key, time.strftime("%Y%m%d-%H%M%S", time.gmtime()))
        item = {"id": name, "goal": goal["id"], "file": rel, "idea": "measure the untouched file"}
        sha = self.commit_files({"variant/meta.json": self.meta(item)}, "HEAD", "base %s" % name)
        if sha is None:
            raise Stop("the scrub check refused the base measurement's commit")
        self.push(org, "%s:refs/heads/base/%s" % (sha, name))
        self.log("measuring the untouched tree: base/%s" % name)
        return {"key": key, "id": name, "sha": sha}

    def save_base(self, key, run, score):
        """-> True when the run gave a measurement (now cached)."""
        if decide(score, run) == "broken" or not score.get("base"):
            self.log("the base measurement gave no result")
            return False
        path = self.base_path(key)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".new", "w", encoding="utf-8") as fh:
            json.dump(score["base"], fh)
        os.replace(path + ".new", path)
        return True

    def ensure_base(self, org, goals, goal, rel, state):
        """-> (key, measurement). Measures on a runner only when the cache has none, and waits for it."""
        key = self.base_key(goals, rel, goal)
        while True:
            try:
                with open(self.base_path(key), encoding="utf-8") as fh:
                    return key, json.load(fh)
            except (OSError, ValueError):
                pass
            run = state.get("base_run")
            if not run or run["key"] != key:  # the re-test beside us may be measuring the same tree already
                run = ((state.get("retest") or {}).get("bases") or {}).get(key) or self.start_base(org, goal, rel, key)
                state["base_run"] = run
                self.save_state(state)
            score = self.wait_for_score(org, "base/" + run["id"], run["sha"], run["id"])
            state["base_run"] = None
            if self.save_base(key, run, score):
                state["broken_in_a_row"] = 0
                self.save_state(state)
                continue
            (state.get("retest") or {}).get("bases", {}).pop(key, None)
            state["broken_in_a_row"] += 1
            self.save_state(state)
            if state["broken_in_a_row"] >= 3:
                state["broken_in_a_row"] = 0
                self.save_state(state)
                raise Stop("3 runs in a row gave no verdict: look at the runs on GitHub")

    # ---- the score

    def wait_for_score(self, org, branch, sha, name):
        """The score dict of the pushed commit, or None when there is none in time."""
        poll = self.cfg.get("poll_seconds", 60)
        left = self.cfg.get("score_timeout_seconds", 3 * 3600)
        down = 0
        while left > 0:
            self.github_down = False
            done, score = self.score_now(org, branch, sha, name)
            unreachable = self.github_down
            if down and not unreachable:
                down = 0
                self.clear_waiting()
            if done:
                return score
            self.side_work()
            if unreachable:  # the wait for the run does not count while GitHub cannot be asked
                down += 1
                wait = min(poll * 2 ** min(down - 1, 16), self.cfg.get("retry_max_seconds", 1800))
                self.note_waiting("GitHub is not answering (the run of %s)" % branch, wait)
                self.nap(wait)
                continue
            self.nap(poll)
            left -= poll
        return None

    def score_now(self, org, branch, sha, name):
        """One look, no waiting: (False, None) while the run is not finished, else (True, score or None)."""
        repo = "%s/garage" % org
        code, out, _ = self.run(["gh", "run", "list", "-R", repo, "--workflow", "score.yml", "--branch",
                                 branch, "--json", "databaseId,status,headSha"])
        runs = []
        if code:
            self.github_down = True
        if code == 0:
            try:
                runs = [r for r in json.loads(out) if r.get("headSha") == sha]
            except ValueError:
                pass
        if not runs or runs[0]["status"] != "completed":
            return False, None
        root = os.path.join(self.cfg["state_dir"], "scores")
        os.makedirs(root, exist_ok=True)
        dest = tempfile.mkdtemp(dir=root, prefix=name + "-")
        code, _, err = self.run(["gh", "run", "download", str(runs[0]["databaseId"]), "-R", repo,
                                 "-n", "score", "-D", dest])
        if code:
            self.log("no score file: %s" % err.strip()[-200:])
            if NETWORK_ERROR.search(err):
                self.github_down = True
                return False, None
            return True, None
        try:
            with open(os.path.join(dest, "score.json"), encoding="utf-8") as fh:
                return True, json.load(fh)
        except (OSError, ValueError):
            return True, None

    def publish(self, org, state, message, winner=None, visible=False):
        """Writes the scoreboard (and a winner) into this folder, commits and pushes main. A winner of a visible goal is
        a proposal: it also gets its page (proposals/<id>.md, the texts before and after) and a line in PROPOSALS-UI.md
        for the maintainer's batch look. Nothing goes to Wuber."""
        md, js = scoreboard(state)
        files = {"SCOREBOARD.md": md, "scoreboard.json": js}
        if winner:
            sha_file = "%s:variant/%s" % (winner["sha"], winner["file"])
            code, body, err = self.run(["git", "-C", self.repo, "show", sha_file])
            if code:
                raise Stop("cannot read the winner: %s" % err.strip()[-200:])
            files["winners/" + winner["file"]] = body
            if visible:
                files.update(self.proposal_files(winner))
        if not self.scrub(files):
            raise Stop("the scrub check found something in the scoreboard: nothing pushed")
        bank_files = dict(state.get("bank_files") or {})
        if bank_files and not self.scrub(bank_files):  # one at a time, so one refused file holds back no other
            for rel, text in bank_files.items():
                if not self.scrub({rel: text}):
                    bank_files[rel] = "(withheld: the scrub check refused this file)\n"
        files.update(bank_files)
        for rel, text in files.items():
            path = os.path.join(self.repo, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(text.encode("utf-8", "surrogateescape"))
        self.git("add", "--", *files)
        if self.git("diff", "--cached", "--name-only"):
            self.git("commit", "-m", message)
        # else: the files were already up to date (nothing to commit): carry on, never stop the loop for it
        self.push(org, "HEAD:refs/heads/main")
        if bank_files:
            state["bank_files"] = {}
            self.save_state(state)
        self.write_keepers(org, state, winner)

    def proposal_files(self, winner):
        """{path: text}: the proposal's page and PROPOSALS-UI.md with its line added."""
        path = os.path.join(self.repo, PROPOSALS_FILE)
        try:
            with open(path, encoding="utf-8") as fh:
                index = fh.read()
        except OSError:
            index = proposals_head()
        page = "proposals/%s.md" % winner["id"]
        return {page: proposal_page(winner), PROPOSALS_FILE: add_proposal_line(index, winner, page)}

    def write_keepers(self, org, state, winner=None):
        """The keepers folder on this PC (not in the repository): IDEAS.md, the bank sorted by gain, and a README row for
        every kept change."""
        folder = self.cfg.get("keepers_dir")
        if not folder or not os.path.isdir(folder):
            return
        url = "https://github.com/%s/garage" % org
        with open(os.path.join(folder, "IDEAS.md.new"), "w", encoding="utf-8") as fh:
            fh.write(ideas.table(state.get("bank") or {}, url))
        os.replace(os.path.join(folder, "IDEAS.md.new"), os.path.join(folder, "IDEAS.md"))
        readme = os.path.join(folder, "README.md")
        if winner and os.path.exists(readme):
            gain = ideas.gain_words(winner.get("scores")) or "?"
            if winner.get("bank_kind"):
                gain += " (%s of banked idea %s)" % (winner["bank_kind"], winner["bank_root"])
            row = "| %s | %s | %s | %s | %s |\n" % (
                datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M"), winner["goal"], winner["file"],
                gain.replace("|", "/"), self.git("rev-parse", "--short", "HEAD"))
            with open(readme, encoding="utf-8") as fh:
                top, mark, bottom = fh.read().partition("\n" + retest.RETIRED_HEAD)
            if mark:  # the new row belongs to the table of live keepers, above the retired ones
                text = top.rstrip("\n") + "\n" + row + mark + bottom
            else:
                text = top + ("" if top.endswith("\n") else "\n") + row
            with open(readme + ".new", "w", encoding="utf-8") as fh:
                fh.write(text)
            os.replace(readme + ".new", readme)

    def check_broken(self, state):
        if state["broken_in_a_row"] >= 3:
            state["broken_in_a_row"] = 0
            self.save_state(state)
            raise Stop("3 tries in a row gave no verdict: look at the runs on GitHub")

    # ---- one round

    def write_batch(self, org, goals, state):
        """Asks for up to "batch" ideas, each for a different file, "parallel_agents" at once. Each is saved as it
        arrives, so a stop loses none. -> "skip" or "reject" when none of them can be pushed, else None."""
        today = time.strftime("%Y-%m-%d")
        if state["day"] != today:
            state.update(day=today, tries_today=0)
        per_day = self.cfg.get("tries_per_day", 30)
        if state["tries_today"] >= per_day:
            raise DayUsed("today's %d tries are used" % state["tries_today"])
        try:
            goal, _ = next_target(goals, state)
        finally:
            self.flush_notes(state)
        left = per_day - state["tries_today"]
        if "tries" in goal["trial"]:
            left = min(left, goal["trial"]["tries"] - state["tries"])
        goal, entries = next_targets(goals, state, min(self.cfg.get("batch", BATCH), left))
        self.wait_for_quiet()  # before the agents too: no use writing a change we cannot push
        jobs = []
        for entry in entries:  # all the measuring and prompt building first, one at a time
            key, base = self.ensure_base(org, goals, goal, entry["path"], state)
            prompt, source = self.make_prompt(entry, state, goal, base)
            jobs.append({"entry": entry, "key": key, "base": base, "prompt": prompt, "source": source})
        self.check_pause()
        for job in jobs:
            state["tries_today"] += 1
            job["number"] = state["tries_today"]
        self.save_state(state)
        pending = {"phase": "measure", "goal": goal["id"], "items": []}
        outcome, stop, unanswered, lost = "skip", None, 0, 0
        self.halted = None
        workers = max(1, min(self.parallel(), len(jobs)))
        self.log("asking for %d ideas, %d agents at once" % (len(jobs), workers))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            asked = {pool.submit(self.ask_agent, job["prompt"]): job for job in jobs}
            for done in as_completed(asked):  # state is only touched here, on the main thread
                job = asked[done]
                rel = job["entry"]["path"]
                try:
                    reply = done.result()
                except Skip as e:
                    self.log("skipped the variant for %s: %s" % (rel, e))
                    continue
                except NoAnswer as e:
                    self.log("skipped the variant for %s: %s" % (rel, e))
                    unanswered += 1
                    continue
                except (Stop, Paused) as e:
                    stop = stop or e
                    lost += 1
                    continue
                item, text = self.make_variant(goal, job["entry"], state, job["source"], reply, job["number"])
                item["added_so_far"] = file_state(state, rel)["added"]
                item["base_key"] = job["key"]
                if text is not None:
                    sha = self.commit_variant(item, text, job["base"])
                    if sha is None:
                        item.update(why="the scrub check refused the change", idea="(withheld by the scrub check)")
                    else:
                        item["sha"] = sha
                if not item["sha"]:
                    record(state, goal, item, "reject", item["why"])
                    self.save_state(state)
                    self.log("rejected before any push: %s: %s" % (rel, item["why"]))
                    outcome = "reject"
                    continue
                pending["items"].append(item)
                state["pending"] = pending
                self.save_state(state)
        if unanswered == len(jobs):
            lost = len(jobs)
        if lost:  # a try nobody answered is not used up: an outage does not eat the day's tries
            state["tries_today"] -= lost
            self.save_state(state)
        if stop:
            raise stop
        if unanswered == len(jobs):
            raise Stop("no coding agent gave an answer")
        return None if pending["items"] else outcome

    def free_variant_id(self, org, state, item):
        """A branch name is never used twice: an attempt pushed just before a stop was never counted, so its number can
        come round again. If variant/<id> already holds another commit, take the next free number instead."""
        out = self.must(["git", "ls-remote", push_url(org), "refs/heads/variant/%s*" % item["id"].rstrip("0123456789")])
        taken = {}
        for line in out.splitlines():
            if "\t" in line:
                sha, ref = line.split("\t", 1)
                taken[ref.strip()[len("refs/heads/variant/"):]] = sha
        if taken.get(item["id"], item["sha"]) == item["sha"]:
            return
        stem, n = item["id"].rstrip("0123456789"), int(item["id"][len(item["id"].rstrip("0123456789")):] or 0)
        while "%s%d" % (stem, n) in taken and taken["%s%d" % (stem, n)] != item["sha"]:
            n += 1
        old, item["id"] = item["id"], "%s%d" % (stem, n)
        root = state.get("bank", {}).get(item.get("bank_root"))
        if root and root.get("busy") == old:
            root["busy"] = item["id"]
        self.save_state(state)
        self.log("variant/%s is already taken by another commit: using variant/%s" % (old, item["id"]))

    def measure_batch(self, org, goal, state):
        """Pushes every idea first (they are measured side by side), then reads the results."""
        items = state["pending"]["items"]
        for item in items:
            if not item.get("pushed"):
                self.free_variant_id(org, state, item)
                self.push(org, "%s:refs/heads/variant/%s" % (item["sha"], item["id"]))
                item["pushed"] = True
                self.save_state(state)
                self.log("pushed variant/%s (%s)" % (item["id"], item["file"]))
        results = [(i, self.wait_for_score(org, "variant/" + i["id"], i["sha"], i["id"])) for i in items]
        for item, score in results:
            outcome = decide(score, item)
            why = (score or {}).get("why") or "no score came back"
            scores = (score or {}).get("scores") or {}
            if outcome == "reject" and score.get("improved") is True:
                outcome = "promising"
            kind = ideas.kind_of(why, scores) if outcome == "reject" else None
            record(state, goal, item, outcome, why, scores, defer=bool(item.get("bank_kind")) or ideas.deferred(kind))
            if outcome == "promising":  # (a visible goal) its before/after and its tests to update wait with it
                state["promising"].append(dict(item, scores=scores, why=why, **{
                    k: score[k] for k in ("proposal", "tests_to_update") if (score or {}).get(k)}))
            else:
                self.bank_result(state, goal, item, outcome, kind, why, scores, (score or {}).get("failures"))
            self.log("%s %s: %s" % (outcome, item["id"], why))

    def pick_best(self, goals, goal, state):
        """Takes the best promising change that still fits its file, or None. Out-of-date ones are rejected."""
        fits = []
        for item in state["promising"]:
            if item["goal"] != goal["id"]:
                continue
            why = None
            if file_state(counters(state, goal["id"]), item["file"])["kept"] >= goal["trial"]["per_file"]["max_kept"]:
                why = "its file already has all the changes it may keep"
            elif item["base_key"] != self.base_key(goals, item["file"], goal):
                why = "out of date: the file or the Wuber commit changed since it was measured"
            if why:
                add_history(state, goal, item, "reject", why, item["scores"])
                self.bank_result(state, goal, item, "reject", "out_of_date", why, item["scores"], None)
            else:
                fits.append(item)
        best = max(fits, key=lambda i: gain(i["scores"])) if fits else None
        state["promising"] = [i for i in fits if i is not best] + [
            i for i in state["promising"] if i["goal"] != goal["id"]]
        return best

    def run_suite(self, org, goal, state):
        """The whole suite for the one chosen change. -> the outcome; publishes."""
        item = state["pending"]["items"][0]
        if not item.get("suite_sha"):
            numbers = {"keep": True, "why": item["why"], "scores": item["scores"]}
            if item.get("proposal"):
                numbers["proposal"] = item["proposal"]
            if item.get("tests_to_update"):  # the cheap step's list; the suite stage adds its own
                numbers["tests_to_update"] = item["tests_to_update"]
            # on this folder's HEAD, not on the variant commit, so the gate of today judges a change that waited
            files = {"variant/numbers.json": json.dumps(numbers) + "\n", "variant/meta.json": self.meta(item),
                     "variant/" + item["file"]: self.variant_text(item["sha"], item["file"])}
            sha = self.commit_files(files, "HEAD", "suite %s" % item["id"])
            if sha is None:
                raise Skip("the scrub check refused the suite commit")
            item.update(suite_sha=sha, suite_branch="suite/" + item["id"], suite_pushed=False)
            self.save_state(state)
        if not item.get("suite_pushed"):
            self.push(org, "%s:refs/heads/%s" % (item["suite_sha"], item["suite_branch"]))
            item["suite_pushed"] = True
            self.save_state(state)
            self.log("running the suite: %s" % item["suite_branch"])
        score = self.wait_for_score(org, item["suite_branch"], item["suite_sha"], item["id"])
        outcome = decide(score, {"id": item["id"], "sha": item["suite_sha"]})
        why = (score or {}).get("why") or "no score came back"
        scores = (score or {}).get("scores") or item.get("scores")
        kind = ideas.kind_of(why, scores) if outcome == "reject" else None
        record(state, goal, item, outcome, why, scores, defer=bool(item.get("bank_kind")) or ideas.deferred(kind))
        self.bank_result(state, goal, item, outcome, kind, why, scores, (score or {}).get("failures"))
        state["pending"] = None
        self.save_state(state)
        self.log("%s %s: %s" % (outcome, item["id"], why))
        if outcome == "keep" and goal.get("kind") == "visible":
            item = dict(item, why=why, scores=scores, proposal=(score or {}).get("proposal") or item.get("proposal"),
                        tests_to_update=(score or {}).get("tests_to_update") or [])
        self.publish(org, state, "%s %s" % (RESULT_WORDS[outcome], item["id"]), item if outcome == "keep" else None,
                     visible=goal.get("kind") == "visible")
        self.check_broken(state)
        return outcome

    # ---- the ideas bank (driver/ideas.py): no good idea is thrown away

    def untouched_text(self, rel):
        """The file as a new idea would start from now (its kept winner, else the pinned copy)."""
        return prompting.current_text(self.repo, self.cfg["source_tree"], rel)

    def variant_text(self, sha, rel):
        """The changed file a variant commit holds (fetched from the garage when this folder lacks the commit)."""
        code, body, err = self.run(["git", "-C", self.repo, "show", "%s:variant/%s" % (sha, rel)])
        if code:
            self.run(["git", "-C", self.repo, "fetch", "--no-tags", push_url(org_name(self.cfg)), sha], timeout=300)
            code, body, err = self.run(["git", "-C", self.repo, "show", "%s:variant/%s" % (sha, rel)])
        if code:
            raise Skip("cannot read variant %s: %s" % (sha[:12], err.strip()[-200:]))
        return body.replace("\r\n", "\n")

    def queue_bank_files(self, state, entry, diff=None):
        """The entry's page (and its diff) go out with the next scoreboard push."""
        md, dpath = ideas.entry_paths(entry)
        files = state.setdefault("bank_files", {})
        files[md] = ideas.entry_md(entry, os.path.basename(dpath))
        if diff is not None:
            files[dpath] = diff

    def bank_result(self, state, goal, item, outcome, kind, why, scores, failures):
        """Banks a near miss, or settles a regate, repair or stack try. Counts the ideas that end unkept."""
        bank = state.setdefault("bank", {})
        if item.get("bank_kind"):
            if outcome == "promising" or item.get("bank_root") not in bank:
                return
            ended, counted = ideas.settle(bank, item, outcome, kind, why, scores or {}, failures)
            if item["id"] in bank and item["id"] != item["bank_root"]:
                self.queue_bank_files(state, bank[item["id"]], item.get("diff"))
            for e in [bank[item["bank_root"]]] + ended + counted:
                self.queue_bank_files(state, e)
            for e in counted:
                count_unkept(state, goal, e)
            stat = state.setdefault("bank_stats", {})
            key = "%s_%s" % (item["bank_kind"], "kept" if outcome == "keep" else "tried")
            stat[key] = stat.get(key, 0) + 1
            self.log("ideas bank: %s %s of %s: %s" % (item["bank_kind"], item["id"], item["bank_root"], outcome))
            return
        if outcome != "reject" or not kind:
            return
        e = ideas.make_entry(item, goal["id"], kind, why, scores, failures)
        e["counted"] = not ideas.deferred(kind)  # a guard or an out-of-date one counted (or not) as before
        bank[e["id"]] = e
        self.queue_bank_files(state, e, item.get("diff"))
        self.log("ideas bank: banked %s (%s, %s%%)" % (e["id"], kind, e["gain"]))

    def bank_round(self, org, goals, state):
        """Second chances for banked ideas (regate, repair, stack), one goal at a time, before any new idea.
        -> True when a batch of them is waiting to be measured."""
        bank = state.get("bank") or {}
        if not bank:
            return False
        today = time.strftime("%Y-%m-%d")
        if state.get("bank_day") != today:
            state.update(bank_day=today, bank_today=0)
        allowance = self.cfg.get("bank_tries_per_day", 24)
        if state.get("bank_today", 0) >= allowance:
            return False
        gmap = {g["id"]: g for g in goals["goals"] if g.get("trial") and g.get("diff_rules")}
        hashes = {}

        def now_hash(gid, rel):
            if rel not in hashes:
                try:
                    hashes[rel] = ideas.text_hash(self.untouched_text(rel))
                except (OSError, prompting.Refused):
                    hashes[rel] = "gone"
            return hashes[rel]

        for e in ideas.stale_ones(bank, now_hash):
            for c in ideas.finish(bank, e, ideas.STALE, "its file changed since (a change was kept)"):
                if c["goal"] in gmap:
                    count_unkept(state, gmap[c["goal"]], c)
            self.queue_bank_files(state, e)
        # (a visible goal that lists tests to update) its banked ideas that failed tests are gated once more as they are
        exact = {g["id"]: moved.exact_paths(g) for g in gmap.values() if moved.settings(g) is not None}

        def relist(e):  # not where a recorded failure rejects under the new rule too (a gate test, a Lua error)
            return e["goal"] in exact and not any(
                f.get("line") and moved.hopeless(f, exact[e["goal"]]) for f in e.get("failures") or [])
        work = [w for w in ideas.candidates(bank, now_hash, relist) if w[1][0]["goal"] in gmap]
        if not work:
            self.save_state(state)
            return False
        goal = gmap[work[0][1][0]["goal"]]
        room = min(self.cfg.get("batch", BATCH), allowance - state.get("bank_today", 0))
        work = [w for w in work if w[1][0]["goal"] == goal["id"]][:max(1, room)]
        self.wait_for_quiet()
        page = self.page_text(goal)
        most = goal["diff_rules"]["max_added_lines_net_per_try"]
        jobs = []
        for what, members in work:
            rel = members[0]["file"]
            key, base = self.ensure_base(org, goals, goal, rel, state)
            source = self.untouched_text(rel)
            job = {"what": what, "members": members, "key": key, "base": base, "rel": rel, "source": source,
                   "prompt": None}
            try:
                if what == "regate":
                    job["text"] = self.variant_text(members[0]["sha"], rel)
                elif what == "repair":
                    root = members[0]
                    work_sha = (root.get("work") or {}).get("sha") or root["sha"]
                    changed = self.variant_text(work_sha, rel)
                    job["changed"] = changed
                    job["prompt"] = ideas.repair_prompt(page, rel, root["idea"], root["why"], root["failures"],
                                                        ideas.diff_text(rel, source, changed), changed,
                                                        ideas.budget_words(self.net_added(source, changed), most))
                else:
                    texts = {m["id"]: self.variant_text(m["sha"], rel) for m in members}
                    diffs = {k: ideas.diff_text(rel, source, t) for k, t in texts.items()}
                    each = ", ".join("%d" % self.net_added(source, t) for t in texts.values())
                    job["prompt"] = ideas.stack_prompt(page, rel, members, diffs, source,
                                                       "The merged change may add at most %d lines (added minus removed);"
                                                       " the changes add %s lines one by one." % (most, each))
            except Skip as e:
                self.log("ideas bank: %s" % e)
                for m in members:
                    for c in ideas.finish(bank, m, ideas.UNKEPT, str(e)):
                        count_unkept(state, goal, c)
                    self.queue_bank_files(state, m)
                continue
            jobs.append(job)
        self.check_pause()
        state["bank_today"] = state.get("bank_today", 0) + len(jobs)
        self.save_state(state)
        asks = [j for j in jobs if j["prompt"]]
        replies, stop = {}, None
        self.halted = None
        if asks:
            workers = max(1, min(self.parallel(), len(asks)))
            self.log("ideas bank: asking Pi for %d repairs or stacks" % len(asks))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                asked = {pool.submit(self.ask_agent, j["prompt"]): n for n, j in enumerate(jobs) if j["prompt"]}
                for done in as_completed(asked):
                    try:
                        replies[asked[done]] = done.result()
                    except (Skip, NoAnswer) as e:
                        replies[asked[done]] = e
                    except (Stop, Paused) as e:
                        stop = stop or e
        if stop:
            state["bank_today"] -= len(jobs)
            self.save_state(state)
            raise stop
        pending = {"phase": "measure", "goal": goal["id"], "items": [], "bank": True}
        stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
        for n, job in enumerate(jobs):
            item = self.bank_item(goal, job, replies.get(n), stamp, n, state)
            if item:
                pending["items"].append(item)
        state["pending"] = pending if pending["items"] else None
        self.save_state(state)
        return bool(pending["items"])

    def bank_item(self, goal, job, reply, stamp, n, state):
        """-> the pending item of one regate, repair or stack, committed; None when it ended before any push."""
        bank = state["bank"]
        what, members, rel, source = job["what"], job["members"], job["rel"], job["source"]
        root = members[0]
        f = file_state(counters(state, goal["id"]), rel)
        if what == "stack":
            vid = "%s-s%d" % (stamp, n)
            ids = [m["id"] for m in members]
            entry = ideas.make_entry({"id": vid, "file": rel, "idea": "stack of %s" % " + ".join(ids),
                                      "base_hash": ideas.text_hash(source), "members": ids,
                                      "priority": min(m["priority"] for m in members)},
                                     goal["id"], "stack", "", {}, origin="stack")
            bank[vid] = entry
            for m in members:
                m["status"] = ideas.IN_STACK
            root = entry
        else:  # numbered by the root's attempts so far: a branch name is never used twice
            vid = "%s-%s%d" % (root["id"], "g" if what == "regate" else "r", len(root.get("attempts") or []) + 1)
        item = {"id": vid, "goal": goal["id"], "file": rel, "idea": root["idea"], "sha": "", "added": 0, "why": "",
                "bank_kind": what, "bank_root": root["id"], "bank_of": [m["id"] for m in members], "counted": True,
                "base_hash": ideas.text_hash(source), "added_so_far": f["added"], "base_key": job["key"]}
        root["status"], root["busy"] = ideas.BUSY, vid

        def ended(why):
            self.bank_result(state, goal, item, "reject", None, why, {}, None)
            add_history(state, goal, item, "reject", why)
            self.log("ideas bank: %s %s ended before any push: %s" % (what, vid, why))
            return None

        if what == "regate":
            new = job["text"]
        else:
            if isinstance(reply, Exception) or reply is None:
                if isinstance(reply, NoAnswer) or reply is None:  # nobody answered: the idea waits for the next round
                    root["status"] = ideas.OPEN
                    root.pop("busy", None)
                    if what == "stack":
                        for m in members:
                            m["status"] = ideas.OPEN
                        del bank[vid]
                    return None
                return ended("Pi: %s" % reply)
            base_text = job["changed"] if what == "repair" else source
            idea, edits, refused = answer.parse_answer(reply, rel, base_text)
            word = "repair of %s" % root["id"] if what == "repair" else "stack of %s" % " + ".join(item["bank_of"])
            item["idea"] = ("%s: %s" % (word, idea or "(no idea given)"))[:200]
            if refused:
                return ended(refused[0])
            try:
                new = rules.apply_edits(base_text, edits)
            except rules.Refused as e:
                return ended("answer: %s" % e)
            checksum = rules.change_checksum(rel, new)
            if checksum in state["seen"]:
                return ended("this change was tried before")
            state["seen"].append(checksum)
        try:
            added, removed = check_change(goal, source, new, f["added"])
        except rules.Refused as e:
            return ended("rules: %s" % e)
        item["added"] = added - removed
        item["diff"] = ideas.diff_text(rel, source, new)
        if what == "stack":
            self.queue_bank_files(state, root, item["diff"])
        sha = self.commit_variant(item, new, job["base"])
        if sha is None:
            return ended("the scrub check refused the change")
        item["sha"] = sha
        self.log("ideas bank: %s %s for %s" % (what, vid, rel))
        return item

    @staticmethod
    def net_added(old, new):
        added, removed = rules._line_changes(old, new)
        return len(added) - removed

    def page_text(self, goal):
        page = goal.get("prompt", "prompt.md")
        if os.path.basename(page) != page or not page.endswith(".md"):
            raise Stop("not a prompt page of this repository: %s" % page)
        with open(os.path.join(self.repo, page), encoding="utf-8") as fh:
            return prompting.page_for(fh.read(), moved.settings(goal) is not None)

    def backfill(self, first=None):
        """One time: puts the past near misses of the history into the bank (their variant branches on the garage hold
        the changed files) and publishes them. Their rejects were counted when they were tried."""
        org = org_name(self.cfg)
        with open(os.path.join(self.repo, "goals.json"), encoding="utf-8") as fh:
            gmap = {g["id"]: g for g in json.load(fh)["goals"]}
        state = self.load_state()
        bank = state.setdefault("bank", {})
        last = {}
        for h in state["history"]:
            if h["result"] != "drop":
                last[h["id"]] = h
        out = self.must(["git", "ls-remote", push_url(org), "refs/heads/variant/*"])
        shas = {}
        for line in out.splitlines():
            if "\t" in line:
                sha, ref = line.split("\t", 1)
                shas[ref.strip()[len("refs/heads/variant/"):]] = sha
        want, missing = [], []
        for vid, h in last.items():
            kind = ideas.kind_of(h["why"], h.get("scores"))
            if vid in bank or h["goal"] not in gmap or h["result"] != "reject" or not kind:
                continue
            (want if vid in shas else missing).append((h, kind))
        if want:
            self.run(["git", "-C", self.repo, "fetch", "--no-tags", push_url(org)] + [shas[h["id"]] for h, _ in want],
                     timeout=600)
        added = []
        for h, kind in want:
            vid, rel, sha = h["id"], h["file"], shas[h["id"]]
            new = self.variant_text(sha, rel)
            code, old, _ = self.run(["git", "-C", self.repo, "show", "%s^:winners/%s" % (sha, rel)])
            if code:
                with open(prompting.safe_path(self.cfg["source_tree"], rel), "rb") as fh:
                    old = fh.read().decode("utf-8", "surrogateescape")
            old = old.replace("\r\n", "\n")
            item = {"id": vid, "file": rel, "idea": h["idea"], "sha": sha, "base_hash": ideas.text_hash(old),
                    "priority": 0 if vid == first else 1}
            e = ideas.make_entry(item, h["goal"], kind, h["why"], h.get("scores"))
            e.update(counted=True, when=h["when"], backfill=True)
            bank[vid] = e
            self.queue_bank_files(state, e, ideas.diff_text(rel, old, new))
            added.append(e)
        state.setdefault("log_lines", []).extend(
            "ideas bank: no variant branch for %s" % h["id"] for h, _ in missing)
        self.flush_notes(state)
        self.save_state(state)
        self.publish(org, state, "ideas bank: %d past ideas" % len(added))
        return added, [h["id"] for h, _ in missing]

    def one_try(self):
        """One round: write a batch, measure it, run the suite for the best. Picks up where a stop left off."""
        self.check_pause()
        org = org_name(self.cfg)
        if self.git("rev-parse", "--abbrev-ref", "HEAD") != "main":
            raise Stop("this folder is not on its main branch")
        with open(os.path.join(self.repo, "goals.json"), encoding="utf-8") as fh:
            goals = json.load(fh)
        self.use_pin(goals)
        state = self.load_state()
        state["pending"] = upgrade_pending(state["pending"])
        self.retire_stale(goals, state)
        if not state["pending"]:  # between batches: a new release moves the pin, and everything saved is re-tested
            if self.follow_release(org, goals, state):
                with open(os.path.join(self.repo, "goals.json"), encoding="utf-8") as fh:
                    goals = json.load(fh)
                self.use_pin(goals)
        retesting = bool((state.get("retest") or {}).get("active"))
        beside = retesting and bool(self.cfg.get("retest_beside_tries"))
        if retesting and not beside and not state["pending"]:
            return self.retest_round(org, goals, state)
        self.beside = (org, goals, state) if beside else None
        if not beside:
            return self.try_round(org, goals, state, retesting)
        self.side_work()
        try:
            return self.try_round(org, goals, state, True)
        except (DayUsed, NoGoal, CapReached) as e:
            if (state.get("retest") or {}).get("active"):  # no new try possible: the re-test still goes on
                if not isinstance(e, DayUsed):
                    self.next_trial(state, getattr(e, "goal_id", None))
                return "retest"
            raise

    def side_work(self):
        """Moves the re-test on, without waiting for any run, at most once a poll. Called while a new try waits."""
        if not self.beside or self.beside_busy:
            return
        org, goals, state = self.beside
        if not (state.get("retest") or {}).get("active"):
            return
        now = time.monotonic()
        if self.beside_at is not None and now - self.beside_at < self.cfg.get("poll_seconds", 60):
            return
        self.beside_busy = True
        try:
            self.retest_tick(org, goals, state)
        finally:
            self.beside_busy = False
            self.beside_at = time.monotonic()

    def try_round(self, org, goals, state, retesting):
        """The new-try half of one_try. retesting: no second chances (the bank is not yet re-tested)."""
        self.describe(state)
        if not state["pending"] and (retesting or not self.bank_round(org, goals, state)):
            if retesting and self.all_held(goals, state):
                return "retest"
            try:
                nothing = self.write_batch(org, goals, state)
            except DayUsed:
                if not state["promising"]:
                    raise
                nothing = "skip"  # no new ideas today, but the waiting changes still get their suite runs
            if nothing and not state["promising"]:
                return nothing
        pending = state["pending"]
        goal_id = pending["goal"] if pending else state["promising"][0]["goal"]
        goal = next(g for g in goals["goals"] if g["id"] == goal_id)
        if not pending or pending["phase"] == "measure":
            if pending:
                self.measure_batch(org, goal, state)
            best = self.pick_best(goals, goal, state)
            state["pending"] = {"phase": "suite", "goal": goal["id"], "items": [best]} if best else None
            self.save_state(state)
            name = pending["items"][0]["id"] if pending else "waiting ideas"
            self.publish(org, state, "measured %s" % name)
            self.check_broken(state)
            if not best:
                return "reject"
        return self.run_suite(org, goal, state)

    def all_held(self, goals, state):
        """True when every file a new try could take is waiting for its kept change's re-test."""
        try:
            goal, _ = next_target(goals, state)
        finally:
            self.flush_notes(state)
        return not next_targets(goals, state, 1)[1]

    def describe(self, state):
        """A plain-English line for banked ideas that have none, for the status page. Asked of the coding agent; never
        a try, never scored, and a failure only leaves the page's own wording."""
        if not self.cfg.get("describe_ideas"):
            return
        todo = [e for e in plain.undescribed(state.get("bank") or {}) if not e.get("described")][:25]
        if not todo:
            return
        self.halted = None
        try:
            reply = self.ask_agent(plain.describe_prompt(todo, state.get("bank") or {}))
        except (Skip, NoAnswer) as e:
            self.log("no plain descriptions this round: %s" % e)
            return
        n = plain.read_descriptions(reply, state["bank"])
        for e in todo:
            e["described"] = True
        self.save_state(state)
        self.log("described %d of %d banked ideas in plain words" % (n, len(todo)))

    def flush_notes(self, state):
        """Logs and saves what next_target noted (a goal used up)."""
        lines = state.pop("log_lines", [])
        for line in lines:
            self.log(line)
        if lines:
            self.save_state(state)

    def retire_stale(self, goals, state):
        """Ideas of a goal that is done or used up are dropped (recorded, never measured or kept)."""
        live = {g["id"] for g in goals["goals"] if g["state"] == "ready" and g["id"] not in state.get("exhausted", {})}
        dropped = []
        p = state["pending"]
        if p and p["goal"] not in live and not p.get("bank"):  # second chances of banked ideas run for any goal
            dropped += p["items"]
            state["pending"] = None
        old = [i for i in state["promising"] if i["goal"] not in live and not i.get("bank_kind")]
        if old:
            dropped += old
            state["promising"] = [i for i in state["promising"] if i["goal"] in live or i.get("bank_kind")]
        for item in dropped:
            add_history(state, {"id": item["goal"]}, item, "drop", "its goal (%s) was retired before the result was "
                        "read" % item["goal"], item.get("scores"))
        if dropped:
            self.save_state(state)
            self.log("dropped %d ideas of retired goals" % len(dropped))

    @staticmethod
    def until_tomorrow():
        """Seconds until a minute past local midnight (the day of tries_per_day is the local date)."""
        now = datetime.datetime.now()
        midnight = datetime.datetime.combine(now.date() + datetime.timedelta(days=1), datetime.time(0, 1))
        return max(60, int((midnight - now).total_seconds()))

    @staticmethod
    def reopen_goals(state, old_pin):
        """A new release is new files: used-up goals are ready again, with fresh trial counters. The old counters are
        kept under before_pins. goals.json's "done" and "skipped" goals stay as they are."""
        old = {k: state.get(k) for k in COUNTERS + ("goal", "past_goals", "exhausted", "stopped")}
        state.setdefault("before_pins", {})[old_pin[:7]] = old
        state.update(tries=0, kept=0, rejects_in_a_row=0, files={}, past_goals={}, exhausted={}, stopped=None)

    def note_stop(self, why):
        """The reason the loop ended, for the status page."""
        state = self.load_state()
        state["stopped"] = {"why": why, "when": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}
        self.save_state(state)

    def loop(self, once=False):
        if os.path.exists(os.path.join(self.cfg["state_dir"], "state.json")):
            state = self.load_state()
            if state.get("stopped"):
                state["stopped"] = None
                self.save_state(state)
        if not once:  # a restart while Pi was down: ask it first
            for name in self.PI_FLAGS:
                if os.path.exists(os.path.join(self.flags_folder(), name)):
                    self.pi_down = name
        try:
            while True:
                try:
                    self.check_pause()
                    if not once:
                        self.wait_for_pi()
                        self.clear_waiting()
                    self.one_try()
                    self.fails = 0
                except Paused:
                    raise
                except DayUsed as e:
                    if once:
                        raise
                    wait = self.until_tomorrow()
                    self.log("%s: waiting %d min for tomorrow" % (e, wait // 60))
                    self.note_waiting("%s: waiting for tomorrow" % e, min(wait, 1800))
                    self.nap(min(wait, 1800))  # wakes now and then: a new release does not wait for tomorrow
                    continue
                except Exception as e:
                    if once:
                        raise
                    try:
                        if isinstance(e, (NoGoal, CapReached)) and self.next_trial(capped=getattr(e, "goal_id", None)):
                            self.nap(self.cfg.get("pause_between_tries_seconds", 60))
                            continue
                        if isinstance(e, NoGoal) and self.cfg.get("wait_for_release"):
                            why = "%s: waiting for the next Wuber release" % e
                            self.log(why)
                            self.note_stop(why)
                            self.note_waiting(why, 1800)
                            self.nap(1800)
                            continue
                        if isinstance(e, Skip):
                            self.park_pending()
                        elif not isinstance(e, Stop):
                            self.log(traceback.format_exc())
                        self.wait_out(e if isinstance(e, Stop) else "%s: %s" % (type(e).__name__, e))
                    except Paused:
                        raise
                    except Exception as again:  # even the waiting's own bookkeeping never ends the loop
                        self.log("while waiting: %s" % again)
                        self.nap(self.backoff(self.fails + 1))
                    continue
                if once:
                    return 0
                self.nap(self.cfg.get("pause_between_tries_seconds", 60))
        except Paused as e:
            self.log("paused: %s exists" % e)
        except Stop as e:
            self.log("stopped: %s" % e)
            self.note_stop(str(e))
        return 0

    def init(self):
        """First time only: create the public repository in the organisation and push this folder."""
        org = org_name(self.cfg)
        self.check_pause_for_init()
        code, _, _ = self.run(["gh", "repo", "view", "%s/garage" % org, "--json", "name"])
        if code:
            self.must(["gh", "repo", "create", "%s/garage" % org, "--public",
                       "--description", "Tries small memory savings and scores them on free runners."])
        self.must(["git", "-C", self.repo, "-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential",
                   "push", push_url(org), "HEAD:refs/heads/main"])
        self.log("pushed to %s/garage" % org)

    def check_pause_for_init(self):
        """init is a person's own command and starts no testing, so the pause does not block it; Wuber's CI does."""
        why = self.wuber_busy()
        if why:
            raise Stop("not now: %s" % why)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True)
    ap.add_argument("what", choices=("check", "init", "run", "backfill"))
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--first", help="backfill: the idea to give a second chance first")
    a = ap.parse_args(argv)
    lower_priority()
    try:
        cfg = load_config(a.config)
        if sys.stdout is None or os.path.basename(sys.executable).lower().startswith("pythonw"):  # the log: a file
            os.makedirs(cfg["state_dir"], exist_ok=True)
            sys.stdout = sys.stderr = open(os.path.join(cfg["state_dir"], "loop.log"), "a", buffering=1,
                                           encoding="utf-8", errors="replace")
        d = Driver(cfg)
        if a.what == "run":
            import msvcrt
            lock = open(os.path.join(cfg["state_dir"], "run.lock"), "a+")
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                print("stopped: the garage is already running (one copy only)")
                return 1
            if cap_cpu(cfg.get("cpu_cap_percent")):
                d.log("CPU cap: %s%% of this PC" % cfg["cpu_cap_percent"])
            return d.loop(a.once)
        if a.what == "init":
            d.init()
            return 0
        if a.what == "backfill":
            added, missing = d.backfill(a.first)
            for e in added:
                print("banked %s %s %s %s%% %s" % (e["id"], e["goal"], e["file"], e["gain"], e["kind"]))
            print("%d banked, %d without a variant branch: %s" % (len(added), len(missing), ", ".join(missing)))
            return 0
        print("pause flag:   %s" % (paused(cfg) or "none"))
        print("Wuber's CI:   %s" % (d.wuber_busy() or "quiet"))
        for agent in cfg["agents"]:
            print("agent %-7s %s" % (agent["name"], "found" if shutil.which(agent["command"][0]) else "not installed"))
        print("organisation: %s" % org_name(cfg))
        return 0
    except Stop as e:
        print("stopped: %s" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
