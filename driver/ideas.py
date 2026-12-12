"""The ideas bank: a good idea is never thrown away.

Every try that lowered its goal's score at all, or cleared the bar but failed tests, is banked: its diff against the
untouched file, the idea, the goal, the numbers and why it was not kept. Banked ideas get a second chance:
  regate  a past idea whose failing tests are not known is scored and gated again as it is (the gate now records them);
          also, once, an idea that failed tests of a goal that now lists tests to update (scorer/moved.py): the tests
          that only check a text the idea removed no longer reject it
  repair  an idea that cleared the bar but failed tests: Pi fixes the CODE (never a test), up to REPAIRS times
  stack   two or three ideas under the bar on the same file of the same goal are merged into one variant
Each of these is scored and suite-gated exactly as a new idea. Pure functions; the loop does the pushing.

An entry's status: open (waiting for a regate, repair or stack), busy (one is being measured), in_stack (merged into a
stack entry, whose fate it shares), kept, unkept, stale (its file changed since: a kept change), spent (a repair, regate
or stack try, kept for the record; its root entry carries the outcome), retired (a new Wuber release: it no longer
helps or applies there; see retest.py).
"""
import datetime
import difflib
import hashlib
import re

REPAIRS = 2
STACK_MAX = 3
OPEN, BUSY, IN_STACK, KEPT, UNKEPT, STALE, SPENT = "open", "busy", "in_stack", "kept", "unkept", "stale", "spent"
RETIRED = "retired"
FINAL = (KEPT, UNKEPT, STALE, RETIRED)
KIND_WORDS = {"failed_tests": "cleared the bar, failed tests", "under_bar": "under the bar",
              "failed_guard": "a guard rose", "out_of_date": "out of date", "stack": "stack"}


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def text_hash(text):
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8", "surrogateescape")).hexdigest()[:16]


def _pairs(scores):
    out = []
    for s in (scores or {}).values():
        if isinstance(s, dict) and isinstance(s.get("untouched"), (int, float)) and isinstance(s.get("variant"), (int, float)):
            out.append((s["untouched"], s["variant"]))
    return out


def improved(scores):
    """Some score lower and none higher."""
    pairs = _pairs(scores)
    return any(v < u for u, v in pairs) and not any(v > u for u, v in pairs)


def gain_pct(scores):
    """The biggest drop of one score, in percent (0 when nothing dropped or nothing was measured)."""
    best = 0.0
    for u, v in _pairs(scores):
        if u:
            best = max(best, (u - v) * 100.0 / u)
    return round(best, 1)


def gain_words(scores):
    """'calls_driver -7.5% (570572.5 -> 527863.3)' for every score that dropped."""
    parts = []
    for k, s in sorted((scores or {}).items()):
        if isinstance(s, dict) and isinstance(s.get("untouched"), (int, float)) and s["untouched"] and s["variant"] < s["untouched"]:
            parts.append("%s -%.1f%% (%s -> %s)" % (k, (s["untouched"] - s["variant"]) * 100.0 / s["untouched"],
                                                   s["untouched"], s["variant"]))
    return ", ".join(parts)


def kind_of(why, scores):
    """Which kind of near miss a rejected try is, or None (nothing worth banking)."""
    why = why or ""
    if why.startswith("out of date") or why.startswith("its file already has all"):
        return "out_of_date" if improved(scores) else None
    if why.startswith("own tests differ") or (why.startswith("suite part ") and "broken:" not in why):
        return "failed_tests"
    if improved(scores):
        return "failed_guard" if " rose " in why or any(w in why for w in GUARD_WORDS) else "under_bar"
    return None


# (goal 5, ui-simple) rejects of a change with fewer words that broke a guard (scorer/words.py, scorer/ci.py layout)
GUARD_WORDS = ("new layout problem", "layout check could not run", "the language check fails", "a screen of the tour is gone",
               "newly over its word budget", "shows more words", "the layout check did not finish")


def deferred(kind):
    """These kinds count as a reject only when they end unkept (after their repairs or their stack)."""
    return kind in ("failed_tests", "under_bar")


def diff_text(rel, old, new):
    a = old.replace("\r\n", "\n").splitlines(True)
    b = new.replace("\r\n", "\n").splitlines(True)
    lines = difflib.unified_diff(a, b, "a/" + rel, "b/" + rel, n=3)
    return "".join(l if l.endswith("\n") else l + "\n\\ No newline at end of file\n" for l in lines)


def make_entry(item, goal_id, kind, why, scores, failures=None, origin="new"):
    status = OPEN if deferred(kind) and origin in ("new", "stack") else (SPENT if origin in ("regate", "repair") else UNKEPT)
    return {"id": item["id"], "goal": goal_id, "file": item["file"], "idea": item.get("idea", ""),
            "sha": item.get("sha", ""), "kind": kind, "why": why, "scores": scores or {}, "gain": gain_pct(scores),
            "failures": list(failures or []), "origin": origin, "from": list(item.get("bank_of") or []),
            "members": list(item.get("members") or []), "status": status, "repairs": 0, "regated": False,
            "work": None, "attempts": [], "base_hash": item.get("base_hash", ""), "priority": item.get("priority", 1),
            "counted": False, "when": now(), "end": ""}


# ---------------------------------------------------------------- what to do next

def candidates(bank, current_hash=None, relist=()):
    """[(what, [entries])] in the order to work them: what is regate, repair or stack. Never across goals: a stack takes
    ideas of one goal and one file. current_hash(goal, file) -> the hash of the file's text now (for staleness).
    relist: the goals whose gate now lists tests to update (goal ids, or a function of the entry): their ideas that
    failed tests are gated again once."""
    out = []
    unders = {}
    for e in bank.values():
        if e["status"] != OPEN:
            continue
        if current_hash and e.get("base_hash") and current_hash(e["goal"], e["file"]) != e["base_hash"]:
            continue  # the loop marks it stale
        if e["kind"] == "failed_tests":
            if not e.get("relisted") and (relist(e) if callable(relist) else e["goal"] in relist):
                out.append(("regate", [e]))
            elif not e["regated"] and not e["failures"] and e["origin"] == "new":
                out.append(("regate", [e]))
            elif e["repairs"] < REPAIRS:
                out.append(("repair", [e]))
        elif e["kind"] == "under_bar" and e["origin"] == "new":
            unders.setdefault((e["goal"], e["file"]), []).append(e)
    for members in unders.values():
        if len(members) >= 2:
            members = sorted(members, key=lambda m: (-m["gain"], m["id"]))[:STACK_MAX]
            out.append(("stack", members))
    order = {"regate": 0, "repair": 0, "stack": 1}
    out.sort(key=lambda w: (min(m["priority"] for m in w[1]), order[w[0]], -max(m["gain"] for m in w[1]), w[1][0]["id"]))
    return out


def stale_ones(bank, current_hash):
    """Open entries whose file changed since they were measured."""
    return [e for e in bank.values() if e["status"] == OPEN and e.get("base_hash")
            and current_hash(e["goal"], e["file"]) != e["base_hash"]]


# ---------------------------------------------------------------- results

def budget_words(net_now, most):
    """The added-lines budget for a second chance, in words for the prompt."""
    return ("Counted against the untouched file, the whole change may add at most %d lines (added minus removed); "
            "it adds %d now, so your fix may add at most %d more, or must remove some." % (most, net_now, max(0, most - net_now)))


def finish(bank, entry, status, why):
    """Ends an entry (and the members of a stack). -> the entries that must now count as a reject (new ideas that end
    unkept and were not counted yet)."""
    entry["status"], entry["end"] = status, why
    entry.pop("busy", None)
    counted = []
    if entry["origin"] == "new" and status != KEPT and not entry["counted"]:
        entry["counted"] = True
        counted.append(entry)
    for mid in entry.get("members") or []:
        m = bank.get(mid)
        if m and m["status"] == IN_STACK:
            counted += finish(bank, m, status, "its stack %s: %s" % (entry["id"], why))
    return counted


def settle(bank, item, outcome, kind, why, scores, failures):
    """A regate, repair or stack try has its final result. -> (entries ended, entries that now count as a reject)."""
    what = item["bank_kind"]
    root = bank[item["bank_root"]]
    root.pop("busy", None)
    if root["status"] == BUSY:
        root["status"] = OPEN
    root["attempts"].append({"id": item["id"], "what": what, "result": outcome, "why": why[:300], "when": now()})
    if what != "stack":
        child = make_entry(dict(item, bank_of=[root["id"]]), root["goal"], kind, why, scores, failures, origin=what)
        child["status"] = SPENT  # the root carries the outcome
        bank[child["id"]] = child
    else:  # the stack entry is the root itself: its first try is now known
        root.update(sha=item.get("sha", ""), scores=scores or {}, gain=gain_pct(scores), why=why)
    if outcome == "keep":
        return [root], finish(bank, root, KEPT, "kept after %s %s" % (what, item["id"]))
    if outcome == "broken":  # no verdict (a runner problem): the idea is not judged by it, once
        root["broken"] = root.get("broken", 0) + 1
        if what == "stack":
            for mid in root.get("members") or []:
                if mid in bank and bank[mid]["status"] == IN_STACK:
                    bank[mid]["status"] = OPEN
            root["members_back"], root["members"] = root.get("members"), []
            return [root], finish(bank, root, UNKEPT, "no verdict; its ideas wait again")
        if root["broken"] < 2:
            return [], []
        return [root], finish(bank, root, UNKEPT, "no verdict twice")
    if what == "regate":
        root["regated"] = root["relisted"] = True
        if kind == "failed_tests":
            root.update(failures=list(failures or []), work={"id": item["id"], "sha": item.get("sha", "")}, why=why)
            if scores:
                root.update(scores=scores, gain=gain_pct(scores))
            return [], []
        if kind == "under_bar":
            root.update(kind="under_bar", scores=scores, gain=gain_pct(scores), why=why)
            return [], []
        return [root], finish(bank, root, UNKEPT, "gated again: %s" % why)
    if what == "repair":
        root["repairs"] += 1
        if kind == "failed_tests":
            root.update(failures=list(failures or []), work={"id": item["id"], "sha": item.get("sha", "")})
        if root["repairs"] >= REPAIRS:
            return [root], finish(bank, root, UNKEPT, "%d repairs did not pass; the last: %s" % (root["repairs"], why))
        return [], []
    # a stack
    root["regated"] = True
    if kind == "failed_tests":  # cleared the bar together, failed tests: it gets its repairs
        root.update(kind="failed_tests", status=OPEN, failures=list(failures or []),
                    work={"id": item["id"], "sha": item.get("sha", "")})
        return [], []
    return [root], finish(bank, root, UNKEPT, "the stack was not kept: %s" % why)


# ---------------------------------------------------------------- the prompts

def _fail_lines(failures):
    if not failures:
        return "- (the gate did not name them)\n"
    return "".join("- %s: %s\n" % (f.get("test", "?"), f.get("line", "")) for f in failures[:12])


def repair_prompt(page, rel, idea, why, failures, diff, changed_text, budget=""):
    return ("%s\n\n## This time: repair a change that broke tests\n\n"
            "An earlier change to %s saved enough to be kept, but it broke tests.\n"
            "Its idea: %s\nWhy it was not kept: %s\nThe failing tests and their failure lines:\n%s\n"
            "The change, as a diff against the untouched file:\n\n%s\n"
            "Fix the CODE of %s so that these tests pass again and the saving stays. Never edit, skip or weaken a test: "
            "you can only edit this one file, and the tests are run unchanged. Keep the change's idea and all the rules "
            "above. %sYour OLD/NEW blocks are applied to the file WITH the change, shown below. If it cannot be fixed, "
            "answer only: IDEA: none\n\nTarget file: %s\nThe file with the change applied:\n\n%s\n\n"
            "Answer in the answer format above.\n" % (page, rel, idea, why, _fail_lines(failures), diff, rel,
                                                      budget + " " if budget else "", rel, changed_text))


def stack_prompt(page, rel, members, diffs, source, budget=""):
    parts = "".join("### Change %d (%s)\nIdea: %s\nNumbers: %s\n\n%s\n" % (n, m["id"], m["idea"], gain_words(m["scores"]),
                                                                       diffs[m["id"]])
                    for n, m in enumerate(members, 1))
    return ("%s\n\n## This time: merge changes that each saved too little\n\n"
            "Each of these %d changes to %s lowered the score a little, too little to be kept alone. Merge them into ONE "
            "change that keeps every saving. Drop a part only when two parts clash, and then keep the bigger saving. "
            "All the rules above apply to the merged change (also the limit of added lines). %s\n\n%s\n"
            "Your OLD/NEW blocks are applied to the UNTOUCHED file, shown below. If they cannot be merged, answer only: "
            "IDEA: none\n\nTarget file: %s\nThe untouched file:\n\n%s\n\nAnswer in the answer format above.\n"
            % (page, len(members), rel, budget, parts, rel, source))


# ---------------------------------------------------------------- files for the repository and the keepers folder

def _cell(text, n=160):
    return " ".join(str(text).split()).replace("|", "/")[:n]


def entry_paths(e):
    return "ideas/%s/%s.md" % (e["goal"], e["id"]), "ideas/%s/%s.diff" % (e["goal"], e["id"])


def entry_md(e, diff_name):
    nums = "\n".join("- %s: %s -> %s" % (k, s.get("untouched"), s.get("variant"))
                     for k, s in sorted((e.get("scores") or {}).items()) if isinstance(s, dict)) or "- (not measured)"
    fails = "\n".join("- %s: %s" % (f.get("test", "?"), f.get("line", "")) for f in e.get("failures") or []) or "- (none recorded)"
    tries = "\n".join("- %s %s: %s, %s" % (a["when"], a["what"], a["id"], a["result"] + (" (" + a["why"] + ")" if a["why"] else ""))
                      for a in e.get("attempts") or []) or "- (none yet)"
    lines = ["# Idea %s" % e["id"], "",
             "- Goal: %s" % e["goal"], "- File: %s" % e["file"], "- Kind: %s" % KIND_WORDS.get(e["kind"], e["kind"]),
             "- Status: %s%s" % (e["status"], (" (" + e["end"] + ")") if e.get("end") else ""),
             "- Gain: %s%%" % e["gain"], "- Came from: %s%s" % (e["origin"], (" of " + ", ".join(e["from"] + e["members"])) if (e["from"] or e["members"]) else ""),
             "- Variant commit: %s" % (e.get("sha") or "?"), "- Banked: %s" % e["when"]]
    if e.get("retested"):
        lines.append("- Re-tested on: Wuber %s" % e["retested"])
    lines += ["",
             "## Idea", "", e["idea"] or "(none given)", "",
             "## Numbers (untouched -> changed)", "", nums, "",
             "## Why it was not kept", "", e["why"] or "?", "",
             "## Failing tests", "", fails, "",
             "## Second chances", "", tries, "",
             "The change: [%s](%s)" % (diff_name, diff_name), ""]
    return "\n".join(lines)


def table(bank, repo_url=""):
    """IDEAS.md: one row per banked idea (not the spent tries), sorted by gain; the retired ones in their own part."""
    rows = [e for e in bank.values() if e["status"] != SPENT]
    rows.sort(key=lambda e: (-e["gain"], e["id"]))
    head = ["| Gain | Goal | File | Status | Kind | Why not kept | Idea | Entry |", "|---:|---|---|---|---|---|---|---|"]

    def row(e):
        md, _ = entry_paths(e)
        link = "[%s](%s/blob/main/%s)" % (e["id"], repo_url, md) if repo_url else e["id"]
        status = e["status"] + (": " + _cell(e["end"], 80) if e.get("end") else "")
        if e.get("retested") and e["status"] != RETIRED:
            status += " (re-tested on %s)" % e["retested"]
        return "| %s%% | %s | %s | %s | %s | %s | %s | %s |" % (
            e["gain"], e["goal"], e["file"].replace("Wuber/", ""), status,
            KIND_WORDS.get(e["kind"], e["kind"]), _cell(e["why"]), _cell(e["idea"], 120), link)

    out = ["# Garage ideas bank", "",
           "Every try that lowered its goal's score at all, or cleared the bar but failed tests. Sorted by gain. "
           "Files: ideas/<goal>/<id>.md and .diff in the garage repository.", ""] + head
    out += [row(e) for e in rows if e["status"] != RETIRED]
    gone = [row(e) for e in rows if e["status"] == RETIRED]
    if gone:
        out += ["", "## Retired", "", "No longer helps, or no longer applies, on a newer Wuber release. Nothing is deleted.",
                ""] + head + gone
    return "\n".join(out) + "\n"


def stats(bank):
    """Counts for the status page."""
    ent = [e for e in bank.values() if e["status"] != SPENT]
    tries = [a for e in bank.values() for a in e.get("attempts") or []]
    best = sorted([e for e in ent if e["status"] in (OPEN, BUSY, KEPT, IN_STACK)], key=lambda e: -e["gain"])[:3]
    return {"count": len(ent), "open": sum(e["status"] in (OPEN, BUSY, IN_STACK) for e in ent),
            "kept": sum(e["status"] == KEPT for e in ent),
            "repairs_tried": sum(a["what"] == "repair" for a in tries),
            "repairs_passed": sum(a["what"] == "repair" and a["result"] == "keep" for a in tries),
            "stacks_tried": sum(a["what"] == "stack" for a in tries),
            "regates": sum(a["what"] == "regate" for a in tries),
            "best": [{"id": e["id"], "goal": e["goal"], "file": e["file"], "gain": e["gain"], "status": e["status"]}
                     for e in best]}
