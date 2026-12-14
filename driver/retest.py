"""After the pin moves: every keeper and every banked idea is re-tested on the new version before any new try.

A keeper (a file in winners/) still wins when its change re-applies, clears its goal's bar and passes the whole suite;
then it goes back into winners/. Otherwise it is copied to retired/<release>/ with the reason. An idea stays when it
still lowers its goal's score; one that now clears the bar goes back to the bank's full gate. A change that no longer
applies gets REPAIRS tries by the coding agent to rebase it (the code only, never a test). Nothing is deleted: the
winners of the old version are moved to before/<old commit>/. Re-tests are not tries and never count as rejects.
"""
import difflib
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor

from scorer import rules
from . import answer, ideas, prompting, release

REPAIRS = ideas.REPAIRS
BROKEN_LIMIT = 3


# ---------------------------------------------------------------- re-applying a change

def _hunks(old, changed):
    """[(line in old, the old lines with context, the new lines with context)]"""
    a, b = old.splitlines(True), changed.splitlines(True)
    out = []
    for group in difflib.SequenceMatcher(None, a, b, autojunk=False).get_grouped_opcodes(3):
        i1, i2, j1, j2 = group[0][1], group[-1][2], group[0][3], group[-1][4]
        out.append((i1, a[i1:i2], b[j1:j2]))
    return out


def _find(lines, block):
    n = len(block)
    return [i for i in range(len(lines) - n + 1) if lines[i:i + n] == block] if n else []


def apply_change(old, changed, new_base):
    """The change old -> changed applied to new_base, or None when it does not apply cleanly (like "git apply": the
    lines around each edit must be there unchanged; they may have moved)."""
    lines = new_base.splitlines(True)
    shift = 0
    for at, before, after in _hunks(old, changed):
        found = _find(lines, before)
        if not found:
            return None
        i = min(found, key=lambda f: abs(f - (at + shift)))
        lines[i:i + len(before)] = after
        shift = i - at + len(after) - len(before)
    return "".join(lines)


def already_has(old, changed, new_base):
    """True when the new version already contains every edit of the change."""
    lines = new_base.splitlines(True)
    hunks = _hunks(old, changed)
    return bool(hunks) and all(_find(lines, after) for _, _, after in hunks)


def rebase_prompt(page, rel, idea, diff, new_text, failures, budget):
    fails = ""
    if failures:
        fails = "Your last version broke these tests:\n%s\n" % ideas._fail_lines(failures)
    return ("%s\n\n## This time: move an earlier change onto the new version of the file\n\n"
            "An earlier change to %s no longer applies, because the addon has a new release.\nIts idea: %s\n"
            "The change, as a diff against the OLD version:\n\n%s\n%s"
            "Make the same change in the NEW version of the file, shown below. Never edit, skip or weaken a test: you "
            "can only edit this one file, and the tests are run unchanged. Keep all the rules above. %s "
            "Your OLD/NEW blocks are applied to the new file. If the change no longer makes sense, answer only: "
            "IDEA: none\n\nTarget file: %s\nThe new file:\n\n%s\n\nAnswer in the answer format above.\n"
            % (page, rel, idea, diff, fails, budget, rel, new_text))


# ---------------------------------------------------------------- the pass (mixed into loop.Driver)

class Retester:
    def retest_file(self, rt, name):
        return os.path.join(self.cfg["state_dir"], "retest", rt["commit"][:7], name)

    def keep_text(self, rt, name, text):
        path = self.retest_file(rt, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(text.encode("utf-8", "surrogateescape"))

    def kept_text(self, rt, name):
        with open(self.retest_file(rt, name), "rb") as fh:
            return fh.read().decode("utf-8", "surrogateescape")

    @staticmethod
    def file_text(path):
        with open(path, "rb") as fh:
            return fh.read().decode("utf-8", "surrogateescape").replace("\r\n", "\n")

    def fetch_source(self, commit):
        return release.fetch_source(self.run, self.cfg["state_dir"], commit)

    def use_pin(self, goals):
        """Points source_tree at the copy of the pinned release (the settings' own copy until the pin first moves)."""
        if not goals.get("wuber_release"):
            return
        path = self.fetch_source(goals["wuber_commit"])
        if not path:
            raise self.stop_error("cannot get Wuber %s from GitHub" % goals["wuber_release"])
        self.cfg = dict(self.cfg, source_tree=path)

    def winner_files(self):
        root = os.path.join(self.repo, "winners")
        out = []
        for folder, _, names in os.walk(root):
            out += [os.path.relpath(os.path.join(folder, n), root).replace("\\", "/") for n in names]
        return sorted(out)

    @staticmethod
    def goal_of(goals, state, rel):
        """The goal a winner was kept for."""
        known = {g["id"] for g in goals["goals"] if g.get("trial") and g.get("diff_rules")}
        for h in reversed(state.get("history") or []):
            if h.get("result") == "keep" and h.get("file") == rel and h.get("goal") in known:
                return h["goal"]
        for g in goals["goals"]:
            if g["id"] in known and any(f["path"] == rel for f in g.get("files", [])):
                return g["id"]
        return None

    # ---- moving the pin

    def follow_release(self, org, goals, state):
        """Between batches only: moves the pin to Wuber's latest published release when that is newer, and lines up the
        re-test of everything saved. -> True when the pin moved."""
        if state.get("pending") or (state.get("retest") or {}).get("active"):
            return False
        if not goals.get("wuber_commit") or not self.cfg.get("follow_releases", True):
            return False
        found = release.latest(self.run)
        pin = goals["wuber_commit"]
        if not found or found["commit"] == pin or not release.is_newer(self.run, pin, found["commit"]):
            return False
        old_tree = self.cfg["source_tree"]
        if not self.fetch_source(found["commit"]):
            self.log("Wuber %s is out, but its files could not be fetched: trying again next round" % found["name"])
            return False
        self.check_pause()
        rt = {"release": found["name"], "commit": found["commit"], "from": pin, "active": True, "items": [],
              "started": ideas.now()}
        moved = []
        for n, rel in enumerate(self.winner_files()):
            goal = self.goal_of(goals, state, rel)
            winner = self.file_text(os.path.join(self.repo, "winners", rel))
            self.keep_text(rt, "keeper%d.old" % n, self.file_text(prompting.safe_path(old_tree, rel)))
            self.keep_text(rt, "keeper%d.changed" % n, winner)
            rt["items"].append(self.retest_item("keeper", "keeper%d" % n, goal, rel,
                                                "the kept change to %s" % rel))
            moved.append(rel)
        self.bank_waiting(goals, state)
        bank = state.setdefault("bank", {})
        todo = [e for e in bank.values() if e["status"] not in (ideas.SPENT, ideas.KEPT, ideas.RETIRED)]
        for e in sorted(todo, key=lambda e: (-e["gain"], e["id"])):
            rt["items"].append(self.retest_item("idea", e["id"], e["goal"], e["file"], e["idea"]))
        path = os.path.join(self.repo, "goals.json")
        with open(path, "rb") as fh:
            text = fh.read().decode("utf-8")
        text = release.move_goals_text(text, found["commit"], found["name"])
        if not self.scrub({"goals.json": text}):
            raise self.stop_error("the scrub check refused goals.json: the pin did not move")
        for rel in moved:  # moved, never deleted
            dest = os.path.join(self.repo, "before", pin[:7], "winners", rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            os.replace(os.path.join(self.repo, "winners", rel), dest)
        with open(path, "wb") as fh:
            fh.write(text.encode("utf-8"))
        state["retest"], state["base_run"] = rt, None
        self.reopen_goals(state, pin)
        self.save_state(state)
        self.git("add", "-A", "--", "goals.json", *(["winners", "before"] if moved else []))
        self.git("commit", "-m", "Pin: Wuber %s" % found["name"])
        self.push(org, "HEAD:refs/heads/main")
        self.log("the pin moved to Wuber %s (%s): re-testing %d saved changes" % (
            found["name"], found["commit"][:7], len(rt["items"])))
        return True

    @staticmethod
    def retest_item(kind, key, goal, rel, idea):
        return {"type": kind, "key": key, "goal": goal, "file": rel, "idea": idea, "stage": "todo", "repairs": 0,
                "rebased": False, "broken": 0, "tries": 0, "sha": "", "id": "", "failures": [], "result": ""}

    def bank_waiting(self, goals, state):
        """Changes still waiting for their suite were measured on the old version: they go to the bank (and are
        re-tested with it). Second chances that were running wait again."""
        bank = state.setdefault("bank", {})
        for item in state.get("promising") or []:
            if item.get("bank_kind"):
                root = bank.get(item.get("bank_root"))
                if root and not root.get("sha"):
                    root.update(sha=item["sha"], scores=item.get("scores") or {},
                                gain=ideas.gain_pct(item.get("scores")))
            elif item["id"] not in bank:
                e = ideas.make_entry(item, item["goal"], "failed_tests", "was waiting for the full test run",
                                     item.get("scores"))
                e["counted"] = True
                bank[e["id"]] = e
                self.queue_bank_files(state, e, item.get("diff"))
        state["promising"] = []
        for e in bank.values():
            if e["status"] == ideas.BUSY:
                e["status"] = ideas.OPEN
                e.pop("busy", None)

    # ---- one batch of the pass

    def retest_round(self, org, goals, state):
        """One batch of re-tests, side by side on the runners: the keepers first (the ideas are judged on top of the
        winners that stay), then the ideas. -> "retest"."""
        rt = state["retest"]
        gmap = {g["id"]: g for g in goals["goals"] if g.get("trial") and g.get("diff_rules")}
        left = [i for i in rt["items"] if i["stage"] != "done"]
        pool = [i for i in left if i["type"] == "keeper"] or left
        if not pool:
            rt["active"], rt["finished"] = False, ideas.now()
            self.save_state(state)
            self.log("every saved change is re-tested on %s" % rt["release"])
            self.retest_publish(org, state, "re-tested everything on %s" % rt["release"])
            return "retest"
        self.wait_for_quiet()
        measure = [i for i in pool if i["stage"] in ("todo", "measure")][:self.cfg.get("batch", 4)]
        if measure:
            self.retest_prepare(org, goals, gmap, state, [i for i in measure if i["stage"] == "todo"])
            for item in [i for i in measure if i["stage"] == "measure"]:
                score = self.wait_for_score(org, "variant/" + item["id"], item["sha"], item["id"])
                self.retest_measured(state, item, score)
                self.save_state(state)
        else:
            self.retest_suite(org, state, pool[0])
        done = sum(i["stage"] == "done" for i in rt["items"])
        self.retest_publish(org, state, "re-test on %s: %d of %d" % (rt["release"], done, len(rt["items"])))
        return "retest"

    def retest_tick(self, org, goals, state):
        """The re-test beside new tries: reads the runs that have finished and fills the free places again, never
        waiting for a run. Up to "retest_parallel" changes are measured at once and every kept change whose numbers
        win has its suite running; an idea waits only while its own file's kept change is undecided."""
        rt = state["retest"]
        gmap = {g["id"]: g for g in goals["goals"] if g.get("trial") and g.get("diff_rules")}
        done_before = sum(i["stage"] == "done" for i in rt["items"])
        for item in [i for i in rt["items"] if i["stage"] in ("measure", "suite")]:
            suite = item["stage"] == "suite"
            if suite and not (item.get("suite_sha") and item.get("suite_pushed")):
                self.retest_suite_push(org, state, item)
                continue
            branch = ("suite/" if suite else "variant/") + item["id"]
            sha = item["suite_sha"] if suite else item["sha"]
            self.github_down = False
            done, score = self.score_now(org, branch, sha, item["id"])
            if not done:
                if self.github_down:  # GitHub cannot be asked: the run's time limit starts again
                    item.pop("since", None)
                    continue
                since = item.setdefault("since", time.time())
                if time.time() - since < self.cfg.get("score_timeout_seconds", 3 * 3600):
                    continue
                score = None
            item.pop("since", None)
            if suite:
                self.retest_suite_done(state, item, score)
            else:
                self.retest_measured(state, item, score)
            self.save_state(state)
        left = [i for i in rt["items"] if i["stage"] != "done"]
        keepers = {i["file"] for i in left if i["type"] == "keeper"}
        room = self.cfg.get("retest_parallel", self.cfg.get("batch", 4)) - sum(i["stage"] == "measure" for i in left)
        todo = [i for i in left if i["stage"] == "todo" and (i["type"] == "keeper" or i["file"] not in keepers)]
        ready = self.retest_bases(org, goals, gmap, state, todo, room) if room > 0 else []
        if ready:
            self.retest_prepare(org, goals, gmap, state, ready)
        done = sum(i["stage"] == "done" for i in rt["items"])
        if done == len(rt["items"]):
            rt["active"], rt["finished"] = False, ideas.now()
            self.save_state(state)
            self.log("every saved change is re-tested on %s" % rt["release"])
            self.retest_publish(org, state, "re-tested everything on %s" % rt["release"])
        elif done != done_before:
            self.retest_publish(org, state, "re-test on %s: %d of %d" % (rt["release"], done, len(rt["items"])))

    def retest_bases(self, org, goals, gmap, state, todo, room):
        """-> up to room items whose untouched tree is measured. A missing measurement is started (or read, once its
        run has finished) without waiting: its items come round again at a later tick."""
        bases = state["retest"].setdefault("bases", {})
        ready, looked = [], set()
        for item in todo:
            if len(ready) >= room:
                break
            goal = gmap.get(item["goal"])
            if not goal:  # retest_prepare retires it
                ready.append(item)
                continue
            key = self.base_key(goals, item["file"], goal)
            if os.path.exists(self.base_path(key)):
                bases.pop(key, None)
                ready.append(item)
                continue
            if key in looked:
                continue
            looked.add(key)
            run = bases.get(key)
            if not run or "id" not in run:
                old = state.get("base_run")
                mine = old if old and old["key"] == key else self.start_base(org, goal, item["file"], key)
                bases[key] = dict(mine, since=time.time(), broken=(run or {}).get("broken", 0))
                self.save_state(state)
                continue
            self.github_down = False
            done, score = self.score_now(org, "base/" + run["id"], run["sha"], run["id"])
            if not done and self.github_down:
                run["since"] = time.time()
            if not done and time.time() - run["since"] < self.cfg.get("score_timeout_seconds", 3 * 3600):
                continue
            if self.save_base(key, run, score):
                bases.pop(key)
            else:
                broken = run["broken"] + 1
                bases[key] = {"broken": broken}
                if broken >= BROKEN_LIMIT:
                    raise self.stop_error("%d base measurements in a row gave no result" % broken)
            self.save_state(state)
        return ready

    def retest_publish(self, org, state, message):
        """Pushes what changed; a batch that only moved keepers on to their suite changes no file."""
        self.save_state(state)
        if state.get("bank_files"):
            self.publish(org, state, message)

    def retest_prepare(self, org, goals, gmap, state, items):
        """Re-applies each change to the new file (asking the agent to rebase the ones that clash) and pushes it."""
        rt = state["retest"]
        ready, asks = [], []
        for item in items:
            goal = gmap.get(item["goal"])
            entry = state["bank"].get(item["key"]) if item["type"] == "idea" else None
            if not goal:
                self.retire(state, item, "its goal is gone")
                continue
            if item["type"] == "idea" and not (entry or {}).get("sha"):
                self.retire(state, item, "there is no saved change to re-test")
                continue
            try:
                old, changed = self.retest_texts(rt, item, entry)
                new_base = self.untouched_text(item["file"])
            except (OSError, prompting.Refused, self.skip_error) as e:
                self.log("re-test %s: %s" % (item["key"], e))
                self.retire(state, item, "no longer applies: its file or its saved change is missing")
                continue
            text = None if item["rebased"] else apply_change(old, changed, new_base)
            if text is not None and not (text == new_base):
                ready.append((item, goal, new_base, text))
            elif not item["rebased"] and already_has(old, changed, new_base):
                self.retire(state, item, "Wuber %s already has this change" % rt["release"])
            elif item["repairs"] >= REPAIRS:
                self.retire(state, item, "no longer applies to %s, after %d repairs" % (rt["release"], REPAIRS))
            else:
                most = goal["diff_rules"]["max_added_lines_net_per_try"]
                prompt = rebase_prompt(self.page_text(goal), item["file"], item["idea"],
                                       ideas.diff_text(item["file"], old, changed), new_base, item["failures"],
                                       "The whole change may add at most %d lines (added minus removed)." % most)
                asks.append((item, goal, new_base, prompt))
        self.save_state(state)
        again, unanswered = [], 0
        if asks:
            self.halted = None
            self.check_pause()
            workers = max(1, min(self.parallel(), len(asks)))
            self.log("re-test: asking for %d repairs" % len(asks))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(self.ask_agent, a[3]) for a in asks]
                for (item, goal, new_base, _), future in zip(asks, futures):
                    try:
                        reply = future.result()
                    except self.no_answer_error:
                        unanswered += 1  # nobody answered: no repair try is used up
                        continue
                    except self.skip_error as e:
                        reply = str(e)
                    item["repairs"] += 1
                    item["rebased"] = True
                    _, edits, refused = answer.parse_answer(reply, item["file"], new_base)
                    text = None
                    if not refused:
                        try:
                            text = rules.apply_edits(new_base, edits)
                            rules.check_rules(new_base, text, 0, self.retest_rules(goal))
                        except rules.Refused:
                            text = None
                    if text is None:
                        again.append(item)
                    else:
                        ready.append((item, goal, new_base, text))
        for item, goal, new_base, text in ready:
            self.retest_push(org, goals, state, item, goal, new_base, text)
        if asks and unanswered == len(asks) and not ready:
            raise self.stop_error("no coding agent gave an answer")
        if again:  # the second repair, or the end
            self.save_state(state)
            self.retest_prepare(org, goals, gmap, state, again)

    @staticmethod
    def retest_rules(goal):
        """A kept file may hold several kept changes: it may be as big as a whole file's allowance."""
        r = goal["diff_rules"]
        return dict(r, max_added_lines_net_per_try=r["max_added_lines_net_per_file_per_run"])

    def retest_texts(self, rt, item, entry):
        """-> (the file the change was made on, the changed file)."""
        if item["type"] == "keeper":
            return self.kept_text(rt, item["key"] + ".old"), self.kept_text(rt, item["key"] + ".changed")
        if not entry or not entry.get("sha"):
            raise self.skip_error("no saved change")
        changed = self.variant_text(entry["sha"], item["file"])
        code, old, _ = self.run(["git", "-C", self.repo, "show", "%s^:winners/%s" % (entry["sha"], item["file"])])
        if code:  # no winner then: it was made on the old release's own file
            old_tree = self.cfg["source_tree"]
            first = os.path.join(self.cfg["state_dir"], "source", rt["from"])
            old_tree = first if os.path.isdir(first) else self.first_source
            old = self.file_text(prompting.safe_path(old_tree, item["file"]))
        return old.replace("\r\n", "\n"), changed

    def retest_push(self, org, goals, state, item, goal, new_base, text):
        rt = state["retest"]
        item["tries"] += 1
        item["id"] = "%s-v%s-%d" % (item["key"], rt["commit"][:7], item["tries"])
        key, base = self.ensure_base(org, goals, goal, item["file"], state)
        meta = {"id": item["id"], "goal": goal["id"], "file": item["file"], "idea": item["idea"][:200], "retest": True}
        sha = self.commit_variant(meta, text, base)
        if sha is None:
            self.retire(state, item, "the scrub check refused it")
            return
        self.keep_text(rt, item["key"] + ".new", text)
        self.keep_text(rt, item["key"] + ".base", new_base)
        item.update(sha=sha, stage="measure")
        self.save_state(state)
        self.push(org, "%s:refs/heads/variant/%s" % (sha, item["id"]))

    def no_verdict(self, state, item):
        item["broken"] += 1
        if item["broken"] < BROKEN_LIMIT:
            item["stage"] = "todo"
            if item["rebased"]:
                item["repairs"] -= 1
                item["rebased"] = False
            return
        self.retire(state, item, "could not be tested on %s: the test run gave no result %d times" % (
            state["retest"]["release"], BROKEN_LIMIT))

    def retest_measured(self, state, item, score):
        rt = state["retest"]
        if not score or score.get("sha") != item["sha"] or not score.get("complete"):
            self.no_verdict(state, item)
            return
        why = score.get("why") or ""
        scores = score.get("scores") or {}
        clears = score.get("improved") is True
        tests = why.startswith("own tests differ")
        broke = tests or why.startswith("the file does not parse") or why.startswith("check.lua failed")
        if broke and item["rebased"] and item["repairs"] < REPAIRS:
            item.update(stage="todo", rebased=False, failures=score.get("failures") or [])
            return
        if item["type"] == "keeper":
            if clears:
                item.update(stage="suite", scores=scores, why=why)
            else:
                self.retire(state, item, "no longer wins on %s: %s" % (rt["release"], self.plain_why(why)))
            return
        entry = state["bank"][item["key"]]
        if clears:  # good enough to be kept now: back to the bank for the full gate
            self.stays(state, item, entry, scores, why, status=ideas.OPEN, kind="failed_tests", regated=False,
                       failures=[], origin="new", repairs=0, counted=True, members=[])
        elif ideas.improved(scores):
            status = entry["status"]
            if status == ideas.STALE:
                status = ideas.OPEN
            kind = entry["kind"] if entry["kind"] in ("stack", "failed_guard") else "under_bar"
            self.stays(state, item, entry, scores, why, status=status, kind=kind)
        elif tests and entry["kind"] == "failed_tests":  # as before: it saves enough but breaks a test
            self.stays(state, item, entry, entry.get("scores"), why, failures=score.get("failures") or [])
        else:
            self.retire(state, item, "no longer helps on %s: %s" % (rt["release"], self.plain_why(why)))

    @staticmethod
    def plain_why(why):
        from . import plain
        return plain.reason(why)

    def stays(self, state, item, entry, scores, why, **change):
        rt = state["retest"]
        old = self.kept_text(rt, item["key"] + ".base")
        new = self.kept_text(rt, item["key"] + ".new")
        entry.update(change)
        entry.update(sha=item["sha"], base_hash=ideas.text_hash(old), scores=scores or {}, why=why,
                     gain=ideas.gain_pct(scores), retested=rt["release"])
        self.queue_bank_files(state, entry, ideas.diff_text(item["file"], old, new))
        item.update(stage="done", result="stays")
        self.log("re-test: %s still holds on %s" % (item["key"], rt["release"]))

    def retest_suite(self, org, state, item):
        """The whole suite for one keeper whose numbers still win (waits for it)."""
        if not self.retest_suite_push(org, state, item):
            return
        score = self.wait_for_score(org, "suite/" + item["id"], item["suite_sha"], item["id"])
        self.retest_suite_done(state, item, score)

    def retest_suite_push(self, org, state, item):
        """-> True when the suite run is on its way."""
        rt = state["retest"]
        if not item.get("suite_sha"):
            meta = {"id": item["id"], "goal": item["goal"], "file": item["file"], "idea": item["idea"][:200],
                    "retest": True}
            files = {"variant/numbers.json": json.dumps({"keep": True, "why": item["why"], "scores": item["scores"]}) + "\n",
                     "variant/meta.json": self.meta(meta), "variant/" + item["file"]: self.kept_text(rt, item["key"] + ".new")}
            sha = self.commit_files(files, "HEAD", "suite %s" % item["id"])
            if sha is None:
                self.retire(state, item, "the scrub check refused it")
                return False
            item.update(suite_sha=sha, suite_pushed=False)
            self.save_state(state)
        if not item["suite_pushed"]:
            self.push(org, "%s:refs/heads/suite/%s" % (item["suite_sha"], item["id"]))
            item["suite_pushed"] = True
            self.save_state(state)
            self.log("re-test: running the suite for %s" % item["file"])
        return True

    def retest_suite_done(self, state, item, score):
        rt = state["retest"]
        if not score or score.get("sha") != item["suite_sha"] or not score.get("complete"):
            item.pop("suite_sha")
            item["broken"] += 1
            if item["broken"] >= BROKEN_LIMIT:
                self.retire(state, item, "could not be tested on %s: the test run gave no result" % rt["release"])
            self.save_state(state)
            return
        if not score.get("keep"):
            self.retire(state, item, "no longer wins on %s: %s" % (rt["release"], self.plain_why(score.get("why", ""))))
            self.save_state(state)
            return
        state.setdefault("bank_files", {})["winners/" + item["file"]] = self.kept_text(rt, item["key"] + ".new")
        for e in state["bank"].values():
            if e["status"] == ideas.KEPT and e["file"] == item["file"]:
                e["retested"] = rt["release"]
                self.queue_bank_files(state, e)
        item.update(stage="done", result="stays")
        self.save_state(state)
        self.mark_keeper(item["file"], rt["release"], None)
        self.log("re-test: %s still wins on %s" % (item["file"], rt["release"]))

    def retire(self, state, item, why):
        """Moves a keeper or an idea to the retired section with the reason. Never deletes it."""
        rt = state["retest"]
        item.update(stage="done", result="retired", why=why)
        self.log("re-test: retired %s: %s" % (item["key"], why))
        if item["type"] == "keeper":
            folder = "retired/%s/%s" % (rt["release"], item["file"])
            files = state.setdefault("bank_files", {})
            files[folder] = self.kept_text(rt, item["key"] + ".changed")
            files[folder + ".md"] = "# Retired on Wuber %s\n\n%s: %s\n" % (rt["release"], item["file"], why)
            for e in state["bank"].values():
                if e["status"] == ideas.KEPT and e["file"] == item["file"]:
                    self.retire_entry(state, e, why)
            self.mark_keeper(item["file"], rt["release"], why)
            return
        e = state["bank"].get(item["key"])
        if e:
            self.retire_entry(state, e, why)

    def retire_entry(self, state, e, why):
        e.update(status=ideas.RETIRED, end=why, counted=True, retested=state["retest"]["release"])
        e.pop("busy", None)
        for mid in e.get("members") or []:  # a retired stack frees its ideas
            m = state["bank"].get(mid)
            if m and m["status"] == ideas.IN_STACK:
                m["status"] = ideas.OPEN
        self.queue_bank_files(state, e)

    def mark_keeper(self, rel, name, retired_why):
        """keepers/README.md: marks the file's rows "re-tested on <release>", or moves them to the Retired section."""
        folder = self.cfg.get("keepers_dir")
        path = os.path.join(folder or "", "README.md")
        if not folder or not os.path.exists(path):
            return
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        top, mark, bottom = text.partition(RETIRED_HEAD)
        keep, gone = [], []
        for row in top.rstrip("\n").split("\n"):
            cells = [c.strip() for c in row.split("|")]
            if row.startswith("|") and len(cells) > 4 and cells[3] == rel:
                if retired_why:
                    gone.append("%s %s: %s |" % (row.rstrip(), name, retired_why.replace("|", "/")))
                    continue
                cells[4] = cells[4].split(" · re-tested on ")[0] + " · re-tested on " + name
                row = "| %s |" % " | ".join(cells[1:-1])
            keep.append(row)
        new = "\n".join(keep) + "\n"
        if gone or mark:
            old_rows = bottom.strip("\n").split("\n")[2:] if mark else []
            new += "\n" + RETIRED_HEAD + "\n\n" + RETIRED_COLUMNS + "".join(r + "\n" for r in old_rows + gone)
        with open(path + ".new", "w", encoding="utf-8") as fh:
            fh.write(new)
        os.replace(path + ".new", path)


RETIRED_HEAD = "## Retired"
RETIRED_COLUMNS = ("| When (UTC) | Goal | File | Gain | Garage commit | Retired on: reason |\n"
                   "|---|---|---|---|---|---|\n")
