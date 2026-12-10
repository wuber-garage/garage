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
from concurrent.futures import ThreadPoolExecutor, as_completed

from scorer import calls, desync, rules
from . import agent_errors, answer, prompting

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROTECTED_OWNER = "wuberaddon"
WATCHED_REPO = "WuberAddon/wuber"
BUSY_STATES = ("queued", "in_progress", "waiting", "pending", "requested")
STALE_RUN_HOURS = 24
PILOT_PROVIDER = "google-ai-ultra"
BURST_WAIT_SECONDS = 60
BURST_RETRIES = 5
BATCH = 4
PARALLEL = 1
DESYNC_HEAD = ("Measured in the fake game (whole rides between a rider and a driver window, with lost, doubled, late "
               "and out-of-order addon messages and a /reload or logout mid-ride), the untouched addon:")
RESULT_WORDS = {"keep": "kept", "reject": "rejected", "drop": "dropped", "broken": "no verdict",
                "promising": "promising"}


class Stop(Exception):
    """The loop ends here, with a reason."""


class Paused(Exception):
    """A pause or stop flag exists."""


class Skip(Exception):
    """This variant is given up; the loop goes on."""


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


def lower_priority():
    if os.name == "nt":
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k.SetPriorityClass(k.GetCurrentProcess(), 0x4000)  # below normal
    else:
        os.nice(5)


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
            "goal": None, "past_goals": {}, "exhausted": {}, "stopped": None}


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


def goal_name(goal):
    return "goal %s (%s)" % (goal.get("priority", "?"), goal["id"])


def next_target(goals, state):
    """(goal, file entry) in the fixed goal order, or Stop with the reason.
    A goal whose trial has "move_on_after_rejects_in_a_row" is marked exhausted when any of its limits is reached, and
    the next ready goal is worked on; the loop stops only when no ready goal is left. A goal without it stops the loop."""
    used = None
    for goal in sorted(goals["goals"], key=lambda g: g["priority"]):
        if goal["state"] == "done":
            continue
        if goal["id"] in state.get("exhausted", {}):
            used = goal
            continue
        if goal["state"] != "ready":
            if used:
                raise Stop("%s used up, %s needs building" % (goal_name(used), goal_name(goal)))
            raise Stop("the next goal (%s) is not ready: it waits for tools or the maintainer" % goal["id"])
        switch_goal(state, goal["id"])
        why = used_up(goal, state)
        if why and "move_on_after_rejects_in_a_row" not in goal["trial"]:
            raise Stop(why)
        if why:
            exhaust(state, goal, why)
            used = goal
            continue
        return goal, next(e for e in goal["files"] if not file_state(state, e["path"])["done"])
    if used:
        raise Stop("%s used up and no ready goal is left" % goal_name(used))
    raise Stop("every goal is done")


def next_targets(goals, state, count):
    """(goal, up to count different files of it that are not used up), or Stop with the reason.
    One idea per file in a batch; the files with the fewest ideas so far go first, so a batch spreads over the list."""
    goal, _ = next_target(goals, state)
    entries = []
    for entry in goal["files"]:
        if not file_state(state, entry["path"])["done"] and entry["path"] not in [e["path"] for e in entries]:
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


def record(state, goal, pending, outcome, why, scores=None):
    """Counts one result. An idea is one try however many results it gets (promising first, kept later)."""
    f = file_state(state, pending["file"])
    per = goal["trial"]["per_file"]
    if outcome == "broken":
        state["broken_in_a_row"] += 1
    else:
        state["broken_in_a_row"] = 0
        if not pending.get("counted"):
            pending["counted"] = True
            state["tries"] += 1
            f["ideas"] = (f["ideas"] + [pending["idea"]])[-20:]
        if outcome == "keep":
            state["kept"] += 1
            f["kept"] += 1
            f["added"] += pending.get("added", 0)
            f["rejects_in_a_row"] = state["rejects_in_a_row"] = 0
        elif outcome == "reject":
            f["rejects_in_a_row"] += 1
            state["rejects_in_a_row"] += 1
        if f["kept"] >= per["max_kept"] or f["rejects_in_a_row"] >= per["move_on_after_rejects_in_a_row"]:
            f["done"] = True
    add_history(state, goal, pending, outcome, why, scores)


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


class Driver:
    def __init__(self, cfg, repo=REPO_DIR, run=sh, sleep=time.sleep, log=None):
        self.cfg, self.repo, self.run, self.sleep = cfg, repo, run, sleep
        self.log = log or (lambda msg: print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True))
        self.gate = threading.Lock()  # held while the agents back off together
        self.bursts = 0               # back-offs so far
        self.halt_lock = threading.Lock()
        self.halted = None            # why no agent may be started any more this round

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

    # ---- Wuber's CI

    def wuber_busy(self):
        """Why we must wait, or None. Read only. No answer from GitHub counts as busy."""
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
                return
            self.log("backing off %d s: %s" % (wait, why))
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
        folder = self.cfg.get("flags_dir") or os.path.dirname(self.cfg["org_file"])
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
            if spots and (goal or {}).get("scorer") == "desync":
                head = DESYNC_HEAD
                hot = desync.summary_lines(base) + desync.hot_lines(spots)
            elif spots:
                hot = calls.hot_lines(spots, prompting.current_text(self.repo, self.cfg["source_tree"], rel))
            return prompting.build_prompt(self.repo, self.cfg["source_tree"], rel,
                                          file_state(state, rel)["ideas"] + waiting,
                                          page=(goal or {}).get("prompt", "prompt.md"), hot=hot, hot_head=head)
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
            added, removed = rules.check_rules(source, new, f["added"], goal["diff_rules"])
        except rules.Refused as e:
            pending["why"] = "rules: %s" % e
            return pending, None
        pending["added"] = added - removed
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
        return json.dumps({"id": item["id"], "goal": item["goal"], "file": item["file"], "idea": item["idea"],
                           "added_so_far": item.get("added_so_far", 0)}, indent=1) + "\n"

    def commit_variant(self, pending, text, base):
        """The changed file plus the cached measurement of the untouched one, so the runner measures only the change."""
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
            name = goal["scorer"]
            paths += [(os.path.join(self.repo, "scorer", name + ".py"), name + ".py"),
                      (os.path.join(self.repo, "scorer", name + ".lua"), name + ".lua")]
        for path, label in paths + [(winner, rel)]:
            if os.path.exists(path):
                with open(path, "rb") as fh:
                    h.update(b"\0" + label.encode() + b"\0" + fh.read().replace(b"\r\n", b"\n"))
        return h.hexdigest()[:16]

    def ensure_base(self, org, goals, goal, rel, state):
        """-> (key, measurement). Measures on a runner (branch base/<name>) only when the cache has none."""
        key = self.base_key(goals, rel, goal)
        path = os.path.join(self.cfg["state_dir"], "base", key + ".json")
        while True:
            try:
                with open(path, encoding="utf-8") as fh:
                    return key, json.load(fh)
            except (OSError, ValueError):
                pass
            run = state.get("base_run")
            if not run or run["key"] != key:
                name = "%s-%s" % (key, time.strftime("%Y%m%d-%H%M%S", time.gmtime()))
                item = {"id": name, "goal": goal["id"], "file": rel, "idea": "measure the untouched file"}
                sha = self.commit_files({"variant/meta.json": self.meta(item)}, "HEAD", "base %s" % name)
                if sha is None:
                    raise Stop("the scrub check refused the base measurement's commit")
                self.push(org, "%s:refs/heads/base/%s" % (sha, name))
                run = state["base_run"] = {"key": key, "id": name, "sha": sha}
                self.save_state(state)
                self.log("measuring the untouched tree: base/%s" % name)
            score = self.wait_for_score(org, "base/" + run["id"], run["sha"], run["id"])
            state["base_run"] = None
            if decide(score, run) != "broken" and score.get("base"):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path + ".new", "w", encoding="utf-8") as fh:
                    json.dump(score["base"], fh)
                os.replace(path + ".new", path)
                state["broken_in_a_row"] = 0
                self.save_state(state)
                continue
            state["broken_in_a_row"] += 1
            self.save_state(state)
            self.log("the base measurement gave no result")
            if state["broken_in_a_row"] >= 3:
                state["broken_in_a_row"] = 0
                self.save_state(state)
                raise Stop("3 runs in a row gave no verdict: look at the runs on GitHub")

    # ---- the score

    def wait_for_score(self, org, branch, sha, name):
        """The score dict of the pushed commit, or None when there is none in time."""
        repo = "%s/garage" % org
        poll = self.cfg.get("poll_seconds", 60)
        left = self.cfg.get("score_timeout_seconds", 3 * 3600)
        while left > 0:
            code, out, _ = self.run(["gh", "run", "list", "-R", repo, "--workflow", "score.yml", "--branch",
                                     branch, "--json", "databaseId,status,headSha"])
            runs = []
            if code == 0:
                try:
                    runs = [r for r in json.loads(out) if r.get("headSha") == sha]
                except ValueError:
                    pass
            if runs and runs[0]["status"] == "completed":
                root = os.path.join(self.cfg["state_dir"], "scores")
                os.makedirs(root, exist_ok=True)
                dest = tempfile.mkdtemp(dir=root, prefix=name + "-")
                code, _, err = self.run(["gh", "run", "download", str(runs[0]["databaseId"]), "-R", repo,
                                         "-n", "score", "-D", dest])
                if code:
                    self.log("no score file: %s" % err.strip()[-200:])
                    return None
                try:
                    with open(os.path.join(dest, "score.json"), encoding="utf-8") as fh:
                        return json.load(fh)
                except (OSError, ValueError):
                    return None
            self.nap(poll)
            left -= poll
        return None

    def publish(self, org, state, message, winner=None):
        """Writes the scoreboard (and a winner) into this folder, commits and pushes main."""
        md, js = scoreboard(state)
        files = {"SCOREBOARD.md": md, "scoreboard.json": js}
        if winner:
            sha_file = "%s:variant/%s" % (winner["sha"], winner["file"])
            code, body, err = self.run(["git", "-C", self.repo, "show", sha_file])
            if code:
                raise Stop("cannot read the winner: %s" % err.strip()[-200:])
            files["winners/" + winner["file"]] = body
        if not self.scrub(files):
            raise Stop("the scrub check found something in the scoreboard: nothing pushed")
        for rel, text in files.items():
            path = os.path.join(self.repo, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(text.encode("utf-8", "surrogateescape"))
        self.git("add", "--", *files)
        self.git("commit", "-m", message)
        self.push(org, "HEAD:refs/heads/main")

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
            raise Stop("today's %d tries are used" % state["tries_today"])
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
        outcome, stop, unanswered = "skip", None, 0
        self.halted = None
        workers = max(1, min(self.cfg.get("parallel_agents", PARALLEL), len(jobs)))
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
        if stop:
            raise stop
        if unanswered == len(jobs):
            raise Stop("no coding agent gave an answer")
        return None if pending["items"] else outcome

    def measure_batch(self, org, goal, state):
        """Pushes every idea first (they are measured side by side), then reads the results."""
        items = state["pending"]["items"]
        for item in items:
            if not item.get("pushed"):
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
            record(state, goal, item, outcome, why, scores)
            if outcome == "promising":
                state["promising"].append(dict(item, scores=scores, why=why))
            self.log("%s %s: %s" % (outcome, item["id"], why))

    def pick_best(self, goals, goal, state):
        """Takes the best promising change that still fits its file, or None. Out-of-date ones are rejected."""
        fits = []
        for item in state["promising"]:
            if item["goal"] != goal["id"]:
                continue
            if file_state(state, item["file"])["kept"] >= goal["trial"]["per_file"]["max_kept"]:
                add_history(state, goal, item, "reject", "its file already has all the changes it may keep",
                            item["scores"])
            elif item["base_key"] != self.base_key(goals, item["file"], goal):
                add_history(state, goal, item, "reject", "out of date: the file or the Wuber commit changed since it "
                            "was measured", item["scores"])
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
            sha = self.commit_files({"variant/numbers.json": json.dumps(numbers) + "\n"}, item["sha"],
                                    "suite %s" % item["id"])
            if sha is None:
                raise Stop("the scrub check refused the suite commit")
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
        record(state, goal, item, outcome, why, (score or {}).get("scores") or item.get("scores"))
        state["pending"] = None
        self.save_state(state)
        self.log("%s %s: %s" % (outcome, item["id"], why))
        self.publish(org, state, "%s %s" % (RESULT_WORDS[outcome], item["id"]), item if outcome == "keep" else None)
        self.check_broken(state)
        return outcome

    def one_try(self):
        """One round: write a batch, measure it, run the suite for the best. Picks up where a stop left off."""
        self.check_pause()
        org = org_name(self.cfg)
        if self.git("rev-parse", "--abbrev-ref", "HEAD") != "main":
            raise Stop("this folder is not on its main branch")
        with open(os.path.join(self.repo, "goals.json"), encoding="utf-8") as fh:
            goals = json.load(fh)
        state = self.load_state()
        state["pending"] = upgrade_pending(state["pending"])
        self.retire_stale(goals, state)
        if not state["pending"]:
            nothing = self.write_batch(org, goals, state)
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
        if p and p["goal"] not in live:
            dropped += p["items"]
            state["pending"] = None
        old = [i for i in state["promising"] if i["goal"] not in live]
        if old:
            dropped += old
            state["promising"] = [i for i in state["promising"] if i["goal"] in live]
        for item in dropped:
            add_history(state, {"id": item["goal"]}, item, "drop", "its goal (%s) was retired before the result was "
                        "read" % item["goal"], item.get("scores"))
        if dropped:
            self.save_state(state)
            self.log("dropped %d ideas of retired goals" % len(dropped))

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
        try:
            while True:
                self.one_try()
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
    ap.add_argument("what", choices=("check", "init", "run"))
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args(argv)
    lower_priority()
    try:
        cfg = load_config(a.config)
        d = Driver(cfg)
        if a.what == "run":
            import msvcrt
            lock = open(os.path.join(cfg["state_dir"], "run.lock"), "a+")
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                print("stopped: the garage is already running (one copy only)")
                return 1
            return d.loop(a.once)
        if a.what == "init":
            d.init()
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
