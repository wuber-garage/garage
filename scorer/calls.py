"""Goal 2 (calls-and-messages): how much Wuber asks of the game, counted in the fake game.

scorer/calls.lua runs the memory goal's driver and rider sessions (the tree's own tools/perf-audit.lua, 10 simulated
minutes each) with wrappers installed in the fake game, never in Wuber. It counts every call from Wuber's code into a
game function (widget setters such as SetText, SetPoint, Show, Hide, SetShown, SetAlpha, reads such as GetText,
GetPoint, IsShown, UnitName, GetTime, and every other game function), and every addon message a Wuber client sends with
its bytes (prefix + text). The plain Lua library is not the game and is not counted (see LUA_NAMES).

Scores, per simulated minute:
  calls_driver   game calls + addon messages in the driver session
  calls_rider    the same in the rider session
  msg_bytes      addon message bytes, both sessions
The counts are exact and repeat to the call (two runs of the same tree agree), so there is no noise to allow for; two
runs of each tree are still made and must agree.
"""
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor

from . import measure
from .measure import MeasureError

MINUTES = 10
ROLES = ("driver", "rider")
SCORES = ("calls_driver", "calls_rider", "msg_bytes")
TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "calls.lua")
KEYS = ("calls_total", "msgs_total", "msg_bytes_total", "fake_game_errors", "own_garbage_kb_per_minute_avg", "kb_end")
# names the fake game hands the addon that are the plain Lua library in the real game: never counted as game calls
LUA_NAMES = frozenset((
    "assert", "collectgarbage", "date", "error", "gcinfo", "getfenv", "getmetatable", "ipairs", "load", "loadstring",
    "next", "pairs", "pcall", "print", "rawequal", "rawget", "rawset", "select", "setfenv", "setmetatable", "time",
    "tonumber", "tostring", "type", "unpack", "xpcall"))
LUA_PREFIXES = ("string.", "table.", "math.", "os.", "io.", "coroutine.", "bit.", "debug.")
HOT_LINES = 10


def is_game(name):
    return name not in LUA_NAMES and not name.startswith(LUA_PREFIXES)


def parse_report(text):
    """One calls.lua report -> its counts. A missing, doubled or non-number line raises MeasureError."""
    v = measure._read_keys(text, KEYS, prefix="calls_")
    calls = {k[len("calls_"):]: n for k, n in v.items() if k.startswith("calls_") and k != "calls_total"}
    if not calls:
        raise MeasureError("missing line(s): calls_<Method>")
    if sum(calls.values()) != v["calls_total"]:
        raise MeasureError("calls_total=%d but the per-method lines add up to %d" % (v["calls_total"], sum(calls.values())))
    game = {k: n for k, n in calls.items() if is_game(k)}
    return {"game_calls": sum(game.values()), "calls": game, "msgs": v["msgs_total"], "msg_bytes": v["msg_bytes_total"],
            "errors": v["fake_game_errors"], "own_kb": v["own_garbage_kb_per_minute_avg"], "kb_end": v["kb_end"]}


def per_minute(n):
    return round(n / float(MINUTES), 1)


def combine(d, r):
    """The driver's and the rider's report -> one measurement."""
    return {
        "calls_driver": per_minute(d["game_calls"] + d["msgs"]),
        "calls_rider": per_minute(r["game_calls"] + r["msgs"]),
        "msg_bytes": per_minute(d["msg_bytes"] + r["msg_bytes"]),
        "msgs": per_minute(d["msgs"] + r["msgs"]),
        "own_kb": [d["own_kb"], r["own_kb"]],
        "held": [d["kb_end"], r["kb_end"]],
        "errors": d["errors"] + r["errors"],
        "calls_by_role": {"driver": d["calls"], "rider": r["calls"]},
    }


def _run(tree, role, sites=False):
    what = "calls.lua %s" % role
    out = measure._out_path(tree, "calls-%s%s" % (role, "-sites" if sites else ""))
    cmd = [measure.LUA, TOOL, "--role", role, "--minutes", str(MINUTES), "--out", out] + (["--sites"] if sites else [])
    res = measure._run_low(cmd, tree, measure._env({}), measure.TIMEOUT_S)
    measure._check_exit(what, res)
    return measure._read(what, out)


def measure_calls(tree, with_screens=True):
    with ThreadPoolExecutor(max_workers=3) as pool:
        runs = {r: pool.submit(_run, tree, r) for r in ROLES}
        screens = pool.submit(measure._screens, tree) if with_screens else None
        got = combine(*(parse_report(runs[r].result()) for r in ROLES))
        if screens:
            s = screens.result()
            got["screens_calls"] = s["screens_calls"]
            got["errors"] += s["errors"]
    return got


def parse_sites(text, target):
    """--sites report -> the target file's busiest functions: [{"line", "calls", "by"}], and its message senders."""
    short = target.replace("\\", "/")
    found = {"calls": {}, "msgs": {}}
    for line in text.splitlines():
        m = re.fullmatch(r"(site|msgsite) (Wuber/[^=]+):(\d+)=(\d+) \| ?(.*)", line.strip())
        if not m or m.group(2) != short:
            continue
        kind = "calls" if m.group(1) == "site" else "msgs"
        row = found[kind].setdefault(int(m.group(3)), {"n": 0, "by": {}})
        row["n"] += int(m.group(4))
        for part in filter(None, (p.strip() for p in m.group(5).split(","))):
            name, _, n = part.rpartition(" ")
            if name and n.isdigit():
                row["by"][name] = row["by"].get(name, 0) + int(n)
    return found


def hot_spots(tree, targets):
    """{file: its busiest functions over both sessions (calls a minute)} for every target, for the coding agent's
    prompt. The base measurement is of the whole untouched tree and is shared by every file of the goal, so it holds the
    hot spots of all of them."""
    with ThreadPoolExecutor(max_workers=2) as pool:
        texts = list(pool.map(lambda r: _run(tree, r, sites=True), ROLES))
    return {target: _hot_one(texts, target) for target in targets}


def _hot_one(texts, target):
    total = {"calls": {}, "msgs": {}}
    for text in texts:
        for kind, rows in parse_sites(text, target).items():
            for at, row in rows.items():
                t = total[kind].setdefault(at, {"n": 0, "by": {}})
                t["n"] += row["n"]
                for k, n in row["by"].items():
                    if kind == "calls" and not is_game(k):
                        t["n"] -= n  # the Lua library is not the game (the report names a site's top 6 methods)
                        continue
                    t["by"][k] = t["by"].get(k, 0) + n
    for rows in total.values():
        for at in [at for at, row in rows.items() if row["n"] <= 0]:
            del rows[at]
    out = {}
    for kind, rows in total.items():
        best = sorted(rows.items(), key=lambda kv: (-kv[1]["n"], kv[0]))[:HOT_LINES]
        out[kind] = [{"line": at, "per_minute": per_minute(row["n"]),
                      "by": [[k, per_minute(n)] for k, n in sorted(row["by"].items(), key=lambda kv: (-kv[1], kv[0]))[:5]]}
                     for at, row in best]
    return out


def hot_lines(hot, source):
    """Prompt lines for hot_spots() output; source: the file's text, to quote the line each function starts at."""
    if not hot:
        return []
    lines = source.split("\n")

    def quote(at):
        text = lines[at - 1].strip() if 0 < at <= len(lines) else ""
        return (" `%s`" % text[:100]) if text else ""

    out = []
    for row in hot.get("calls", []):
        by = ", ".join("%s %s" % (k, _n(n)) for k, n in row["by"])
        out.append("- the function starting at line %d%s: %s game calls a minute (%s)" % (
            row["line"], quote(row["line"]), _n(row["per_minute"]), by))
    for row in hot.get("msgs", []):
        out.append("- the function starting at line %d%s: %s addon messages a minute" % (
            row["line"], quote(row["line"]), _n(row["per_minute"])))
    return out


def _n(x):
    return ("%d" % x) if float(x).is_integer() else ("%.1f" % x)


# ---------------------------------------------------------------- deciding

def summarize(runs):
    """The middle run and the spread, with measure.summarize's checks (no fake-game errors, the same figures)."""
    return measure.summarize(runs)


def _rise(label, before, after, allowed=0):
    return "%s rose from %s to %s" % (label, _n(before), _n(after)) if after > before + allowed else None


def verdict(goal, best, now, wobble):
    """Keep only if a session's calls fall by the goal's share (or the message bytes do), nothing rises, and no guard
    is worse. best: the untouched tree (middle run), now: this try, wobble: how far two untouched runs differed."""
    rule, guards = goal["keep_if"], goal["guards"]
    for s in SCORES:
        if wobble.get(s, 0) > 0:
            return {"keep": False, "why": "too noisy to judge: %s differed by %s between two untouched runs" % (s, _n(wobble[s]))}
    worse = [w for w in (_rise(s, best[s], now[s]) for s in SCORES + ("msgs",)) if w]
    if worse:
        return {"keep": False, "why": "; ".join(worse)}
    wins = []
    for s in ("calls_driver", "calls_rider"):
        if (best[s] - now[s]) * 100.0 >= best[s] * rule["calls_lower_by_pct"]:
            wins.append("%s %s -> %s a minute" % (s, _n(best[s]), _n(now[s])))
    if best["msg_bytes"] and (best["msg_bytes"] - now["msg_bytes"]) * 100.0 >= best["msg_bytes"] * rule["or_msg_bytes_lower_by_pct"]:
        wins.append("msg_bytes %s -> %s a minute" % (_n(best["msg_bytes"]), _n(now["msg_bytes"])))
    if not wins:
        return {"keep": False, "why": "no session's calls lower by %s%% and message bytes not lower by %s%% (driver %s -> %s, rider %s -> %s)" % (
            rule["calls_lower_by_pct"], rule["or_msg_bytes_lower_by_pct"], _n(best["calls_driver"]), _n(now["calls_driver"]),
            _n(best["calls_rider"]), _n(now["calls_rider"]))}
    broken = []
    if now["errors"] > guards.get("fake_game_errors", 0):
        broken.append("fake_game_errors: %d" % now["errors"])
    g = guards.get("own_garbage")
    if g:
        for i, role in enumerate(ROLES):
            broken.append(_rise("%s own garbage KB a minute" % role, best["own_kb"][i], now["own_kb"][i],
                                best["own_kb"][i] * g["max_rise_pct"] / 100.0))
    g = guards.get("held_memory")
    if g:
        for i, role in enumerate(ROLES):
            broken.append(_rise("%s memory held at the end (KB)" % role, best["held"][i], now["held"][i], g["max_rise_kb"]))
    for role in ROLES:
        b, n = best["calls_by_role"][role], now["calls_by_role"][role]
        if guards.get("per_method_no_rise"):
            for method in sorted(n):
                broken.append(_rise("%s %s calls" % (role, method), b.get(method, 0), n[method]))
    if guards.get("screens_calls") and "screens_calls" in best:
        if "screens_calls" not in now:
            raise MeasureError("this try has no screens_calls")
        for method in sorted(best["screens_calls"]):
            broken.append(_rise("screens %s calls" % method, best["screens_calls"][method], now["screens_calls"].get(method, 0)))
    broken = [b for b in broken if b]
    if broken:
        return {"keep": False, "why": "; ".join(broken[:3])}
    return {"keep": True, "why": "; ".join(wins)}


def agrees(first, second):
    """Two runs of the same changed tree must count the same."""
    for s in SCORES + ("msgs",):
        if first[s] != second[s]:
            return {"keep": False, "why": "%s counted %s, then %s" % (s, _n(first[s]), _n(second[s]))}
    return {"keep": True, "why": "the second count agrees"}


def judge(goal, base, variant):
    summary = summarize(base["runs"])
    best = summary["best"]
    first, second = variant["runs"][0], variant["runs"][1]
    v = verdict(goal, best, first, summary["wobble"])
    if v["keep"]:
        again = agrees(first, second)
        if not again["keep"]:
            v = again
    scores = {s: {"untouched": best[s], "variant": first[s]} for s in SCORES}
    return {"keep": v["keep"], "why": v["why"], "scores": scores}


def measure_tree(tree, hot_targets=None):
    """Two counts of the tree (the second without the screens table); for a base run also the hot spots of every file
    in hot_targets."""
    runs = [measure_calls(tree), measure_calls(tree, with_screens=False)]
    runs[1]["screens_calls"] = runs[0].get("screens_calls")
    out = {"runs": runs}
    if hot_targets:
        out["hot"] = hot_spots(tree, hot_targets)
    return out
