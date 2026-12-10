"""Goal 3 (desync): rides that end badly when addon messages are lost, doubled, late or out of order, or one side
reloads or logs out in the middle of a ride. Counted in Wuber's own fake game.

scorer/desync.lua plays whole rides (request, invite, summon, the summon box, the trade, the thank click) between a
rider window and a driver window, built by the tree's own bug-hunt core (tests/hunt/lib.lua), with a fault mix on the
addon-message path seeded per session. It reports each session and the kind of bad ending (see desync.lua's header).

Score: bad sessions per 1,000 (sessions that end badly / sessions built). The sessions are fixed (mix name + number
give the seed; each message's fate comes from a hash of the seed, its sender, its kind and its count), so the untouched
tree and a variant see the same faults on the same messages, and a tree measured twice counts the same, session by
session. A variant job measures the untouched tree again beside the change and judges against that.
"""
import os
import re
from concurrent.futures import ThreadPoolExecutor

from . import measure
from .measure import MeasureError

TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "desync.lua")
# sessions per fault mix (desync.lua MIXES): what one measurement of a tree plays
# (measured 10 Dec: lone message faults end no ride badly, Wuber resends; the reloads do, so most sessions have one)
PLAN = (("reload", 280), ("mixed", 200), ("drop", 40), ("dup", 20), ("late", 20), ("swap", 20))
CHUNK = 20
KINDS = ("error", "stuck", "rider_only", "driver_only", "paid_lost", "unending")
FAULTS = ("drop", "dup", "late", "swap")
HEAD_KEYS = ("sessions_total", "sessions_built", "bad_total") + tuple("bad_" + k for k in KINDS) + tuple(
    "faults_" + f for f in FAULTS)
# the part played a second time, session by session the same or the measurement is not trusted
AGAIN = (("reload", 1, CHUNK), ("mixed", 1, CHUNK))
PROCS = 4
TIMEOUT_S = 1800

# What each file of the goal handles, for the coding agent's page (the classes come from classify()).
FILE_ROLES = {
    "Wuber/Net/Rides.lua": ("rider side of a ride: its states and their time limits (W.CheckRide), A/N/S/P from the "
                            "driver, picking a saved ride up again after a /reload or a logout (restoreRide), the "
                            "rider's view of the fare"),
    "Wuber/Net/Requests.lua": ("driver side of a request: an incoming R or C, accept/decline, stages and queue places "
                               "sent to the rider, W.RestoreIncoming after a /reload"),
    "Wuber/Net/Inbox.lua": ("the dispatcher of every addon message and of the chat-only request ('WTB summon to ...' "
                            "when no R came)"),
    "Wuber/Net/Transport.lua": "the outgoing queue (W.SendTo, priorities, coalescing), invites and the summon box",
    "Wuber/Net/Base.lua": "the ride states, their time limits (STATE_LIMIT) and the network timings (NETK)",
    "Wuber/Drive/Queue.lua": ("the driver's queue: customers' states, a PAID (fare) for a rider on or just off the "
                              "queue, removing a rider who left"),
    "Wuber/Drive/Core.lua": "the driver engine: the queue saved and restored across a /reload (DR.RestoreQueue)",
    "Wuber/Drive/Team.lua": "the driver's own WUBERT messages (DR.Do: PAID, DROP, CAST, END...) and their handling",
}
# which trigger classes each file's code handles
FILE_CLASSES = {
    "Wuber/Net/Rides.lua": ("rider reload or logout", "request lost", "driver reload or logout", "late or doubled reply"),
    "Wuber/Net/Requests.lua": ("request lost", "driver reload or logout", "rider reload or logout"),
    "Wuber/Net/Inbox.lua": ("request lost", "late or doubled reply"),
    "Wuber/Net/Transport.lua": ("request lost", "rider reload or logout", "driver reload or logout"),
    "Wuber/Net/Base.lua": ("rider reload or logout", "request lost", "driver reload or logout"),
    "Wuber/Drive/Queue.lua": ("driver reload or logout", "rider reload or logout", "request lost", "lost crew message"),
    "Wuber/Drive/Core.lua": ("driver reload or logout",),
    "Wuber/Drive/Team.lua": ("lost crew message", "driver reload or logout"),
}

# which measured triggers ("a logout of the rider after the land step -> paid_lost") each file's code handles
FILE_TRIGGERS = {
    "Wuber/Net/Rides.lua": r"of the rider|of the driver after the (request|group) step",
    "Wuber/Net/Requests.lua": r"of the driver|driver_only",
    "Wuber/Net/Base.lua": r"of the rider",
    "Wuber/Drive/Core.lua": r"of the driver",
    "Wuber/Drive/Queue.lua": r"of the driver after the land step|driver_only",
    "Wuber/Drive/Team.lua": r"of the driver after the land step",
    "Wuber/Net/Inbox.lua": r"request lost|late or doubled",
    "Wuber/Net/Transport.lua": r"request lost",
}


# ---------------------------------------------------------------------------- parsing

def parse_report(text):
    """One desync.lua report -> its counts. A missing, doubled or non-number line raises MeasureError."""
    v = measure._read_keys(text, HEAD_KEYS)
    mix = None
    wire, sessions = {}, {}
    for line in text.splitlines():
        if line.startswith("mix="):
            if mix is not None:
                raise MeasureError("line mix appears twice")
            mix = line[4:].strip()
        elif line.startswith("wire "):
            m = re.fullmatch(r"wire (\S+)=(\d+)", line.strip())
            if not m:
                raise MeasureError("unreadable wire line: %r" % line[:80])
            wire[m.group(1)] = int(m.group(2))
        elif line.startswith("session "):
            m = re.match(r"session (\S+) (\d+) (\S+)", line)
            if not m:
                raise MeasureError("unreadable session line: %r" % line[:80])
            sessions["%s %s" % (m.group(1), m.group(2))] = line.rstrip()
    if mix is None:
        raise MeasureError("missing line(s): mix")
    if len(sessions) != v["sessions_total"]:
        raise MeasureError("%d session lines, sessions_total=%d" % (len(sessions), v["sessions_total"]))
    bad = sum(1 for s in sessions.values() if session_kinds(s))
    if bad != v["bad_total"]:
        raise MeasureError("bad_total=%d but %d session lines end badly" % (v["bad_total"], bad))
    return {"mix": mix, "total": v["sessions_total"], "built": v["sessions_built"], "bad": v["bad_total"],
            "kinds": {k: v["bad_" + k] for k in KINDS}, "faults": {f: v["faults_" + f] for f in FAULTS},
            "wire": wire, "sessions": sessions}


def session_kinds(line):
    """The bad-ending kinds of one session line ([] for a good or unbuilt session)."""
    word = line.split(" ", 3)[3].split(" ", 1)[0] if line.count(" ") >= 3 else ""
    if word in ("ok", "unbuilt"):
        return []
    return [k for k in word.split(",") if k]


def classify(line):
    """What set a bad session off: the reload or logout if there was one, else the lost request, a lost crew message,
    or a late or doubled reply."""
    m = re.search(r"\b(reload|logout):(rider|driver)@", line)
    if m:
        return "%s reload or logout" % m.group(2)
    faults = line.split(" | ")[3] if line.count(" | ") >= 3 else ""
    if re.search(r"\bdrop:WUBER:R\b", faults):
        return "request lost"
    if re.search(r"\bdrop:WUBERT:", faults):
        return "lost crew message"
    if re.search(r"\b(late|dup|swap):", faults):
        return "late or doubled reply"
    return "other"


def trigger(line):
    """The reload or logout of a bad session in words ("a logout of the rider after the land step"), else its class."""
    m = re.search(r"\b(reload|logout):(rider|driver)@(\w+)", line)
    if m:
        return "a %s of the %s after the %s step" % (m.group(1).replace("reload", "/reload"), m.group(2), m.group(3))
    return classify(line)


def combine(reports):
    """The reports of one tree -> one measurement."""
    out = {"built": 0, "total": 0, "bad": 0, "kinds": dict.fromkeys(KINDS, 0), "by_mix": {}, "faults": dict.fromkeys(FAULTS, 0),
           "wire": [], "bad_sessions": {}, "classes": {}, "triggers": {}}
    wire = set()
    seen = set()
    for r in reports:
        for name in r["sessions"]:
            if name in seen:
                raise MeasureError("session %s was played twice" % name)
            seen.add(name)
        out["built"] += r["built"]
        out["total"] += r["total"]
        out["bad"] += r["bad"]
        for k in KINDS:
            out["kinds"][k] += r["kinds"][k]
        for f in FAULTS:
            out["faults"][f] += r["faults"][f]
        m = out["by_mix"].setdefault(r["mix"], {"built": 0, "bad": 0})
        m["built"] += r["built"]
        m["bad"] += r["bad"]
        wire |= set(r["wire"])
        for name, line in r["sessions"].items():
            kinds = session_kinds(line)
            if kinds:
                out["bad_sessions"][name] = ",".join(kinds)
                c = classify(line)
                out["classes"][c] = out["classes"].get(c, 0) + 1
                t = trigger(line) + " -> " + ",".join(kinds)
                out["triggers"][t] = out["triggers"].get(t, 0) + 1
    out["wire"] = sorted(wire)
    out["unbuilt"] = out["total"] - out["built"]
    out["per_1000"] = per_1000(out["bad"], out["built"])
    return out


def per_1000(bad, built):
    return round(bad * 1000.0 / built, 1) if built else 0.0


# ---------------------------------------------------------------------------- running

def chunks(plan=PLAN, size=CHUNK):
    """(mix, first, count) parts of the plan."""
    for mix, n in plan:
        first = 1
        while first <= n:
            yield mix, first, min(size, n - first + 1)
            first += size


def _run(tree, mix, first, count):
    what = "desync.lua %s %d-%d" % (mix, first, first + count - 1)
    out = measure._out_path(tree, "desync-%s-%d" % (mix, first))
    cmd = [measure.LUA, TOOL, "--mix", mix, "--first", str(first), "--sessions", str(count), "--out", out]
    res = measure._run_low(cmd, tree, measure._env({}), TIMEOUT_S)
    measure._check_exit(what, res)
    return parse_report(measure._read(what, out))


def play(tree, parts, procs=PROCS):
    with ThreadPoolExecutor(max_workers=max(1, int(procs))) as pool:
        return list(pool.map(lambda p: _run(tree, *p), list(parts)))


def measure_tree(tree, procs=PROCS, plan=PLAN):
    """One measurement of the whole plan, and the AGAIN part played a second time (it must match session by session)."""
    first = play(tree, chunks(plan), procs)
    got = combine(first)
    again = play(tree, AGAIN, procs)
    played = {}
    for r in first:
        played.update(r["sessions"])
    for r in again:
        for name, line in r["sessions"].items():
            if played.get(name) != line:
                raise MeasureError("not repeatable: session %s played differently the second time" % name)
    got["again"] = sum(r["total"] for r in again)
    return got


# ---------------------------------------------------------------------------- deciding

def verdict(goal, best, now):
    """Keep only if bad sessions fall by the goal's share (relative), no new kind of bad ending appears, nothing that
    was built is now unbuilt, and no new message shape is sent. best: the untouched tree, now: this try."""
    rule = goal["keep_if"]
    pct = rule["bad_sessions_lower_by_pct"]
    if now["built"] < best["built"] or now["unbuilt"] > best["unbuilt"]:
        return {"keep": False, "why": "fewer sessions could be played (%d built, untouched %d)" % (now["built"], best["built"])}
    new_kinds = [k for k in KINDS if now["kinds"].get(k, 0) > 0 and best["kinds"].get(k, 0) == 0]
    if new_kinds:
        return {"keep": False, "why": "a new kind of bad ending: %s" % ", ".join(
            "%s %d" % (k, now["kinds"][k]) for k in new_kinds)}
    if now["kinds"].get("error", 0) > best["kinds"].get("error", 0):
        return {"keep": False, "why": "Lua errors rose from %d to %d sessions" % (best["kinds"]["error"], now["kinds"]["error"])}
    new_wire = sorted(set(now["wire"]) - set(best["wire"]))
    if rule.get("no_new_message_shape", True) and new_wire:
        return {"keep": False, "why": "a message shape the untouched tree never sends: %s" % ", ".join(new_wire[:4])}
    if best["bad"] <= 0:
        return {"keep": False, "why": "the untouched tree ends no session badly: nothing to win"}
    if (best["bad"] - now["bad"]) * 100.0 < best["bad"] * pct:
        return {"keep": False, "why": "bad sessions %d -> %d (%s -> %s per 1,000): not %s%% fewer" % (
            best["bad"], now["bad"], _n(best["per_1000"]), _n(now["per_1000"]), pct)}
    newly = sorted(set(now["bad_sessions"]) - set(best["bad_sessions"]))
    why = "bad sessions %d -> %d (%s -> %s per 1,000)" % (best["bad"], now["bad"], _n(best["per_1000"]), _n(now["per_1000"]))
    if newly:
        why += "; %d sessions newly bad (%s)" % (len(newly), ", ".join(newly[:3]))
    return {"keep": True, "why": why}


def judge(goal, base, variant):
    """base, variant: measure_tree() results (the untouched tree counted in the same job, and the change)."""
    v = verdict(goal, base, variant)
    scores = {"bad_per_1000": {"untouched": base["per_1000"], "variant": variant["per_1000"]},
              "bad_sessions": {"untouched": base["bad"], "variant": variant["bad"]}}
    return {"keep": v["keep"], "why": v["why"], "scores": scores}


def _n(x):
    return ("%d" % x) if float(x).is_integer() else ("%.1f" % x)


# ---------------------------------------------------------------------------- the coding agent's page

def hot_spots(base, targets):
    """{file: lines for the prompt}: what the file handles and the measured bad endings of the classes it handles."""
    classes = base.get("classes") or {}
    out = {}
    for target in targets:
        lines = []
        role = FILE_ROLES.get(target)
        if role:
            lines.append("- this file handles: %s" % role)
        mine = [(c, classes.get(c, 0)) for c in FILE_CLASSES.get(target, ())]
        for c, n in sorted(mine, key=lambda cn: -cn[1]):
            if n <= 0:
                continue
            lines.append("- %d of the untouched tree's %d bad sessions were set off by: %s" % (n, base.get("bad", 0), c))
        pattern = FILE_TRIGGERS.get(target)
        for t, n in sorted((base.get("triggers") or {}).items(), key=lambda tn: (-tn[1], tn[0])):
            if pattern and re.search(pattern, t):
                lines.append("- measured, handled in this file: %d x %s" % (n, t))
        out[target] = lines
    return out


def hot_lines(hot, source=None):
    return list(hot or [])


def summary_lines(base):
    """Plain lines about a measurement, for the prompt page's head."""
    lines = ["- %s of %s sessions ended badly (%s per 1,000)" % (base["bad"], base["built"], _n(base["per_1000"]))]
    kinds = ", ".join("%s %d" % (k, n) for k, n in base["kinds"].items() if n)
    if kinds:
        lines.append("- the kinds of bad ending: " + kinds)
    mixes = ", ".join("%s %d of %d" % (m, v["bad"], v["built"]) for m, v in sorted(base["by_mix"].items()))
    lines.append("- by fault mix: " + mixes)
    classes = ", ".join("%s %d" % (c, n) for c, n in sorted(base["classes"].items(), key=lambda cn: -cn[1]))
    if classes:
        lines.append("- what set them off: " + classes)
    for t, n in sorted((base.get("triggers") or {}).items(), key=lambda tn: (-tn[1], tn[0]))[:8]:
        lines.append("  - %d: %s" % (n, t))
    lines.append("- the ride steps: request, group (the invite), summon, land (the summon box), pay (the trade), thank, "
                 "leave; the bad endings: error, stuck, rider_only, driver_only, paid_lost, unending (see the page above)")
    return lines
