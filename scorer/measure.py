"""Reads the measuring tools' output and decides keep or put back.

A line that is missing, doubled or not a number raises MeasureError: it is never read as 0.
Timing lines are never read.
"""
import itertools
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor

LUA = os.environ.get("WUBER_LUA") or "lua5.1"
MINUTES = 10
LONG_MINUTES = 30
SCREEN_ROWS = 42
TIMEOUT_S = 900
LONG_TIMEOUT_S = 1800
ROLES = ("driver", "rider")
SCORES = ("driver_own", "rider_own")
# screen table cells by position (cells 1 and 2 are stopwatch figures and are never touched)
CELLS = 15
C_STEP, C_KB, C_SETPOINT, C_SETTEXT, C_SETSIZE, C_MEASURE, C_SHOWHIDE = 0, 3, 7, 8, 9, 10, 11
SCREEN_CALLS = ("SetPoint", "SetText", "SetSize", "measure", "Show", "Hide")
SESSION_KEYS = ("own_garbage_kb_per_minute_avg", "garbage_kb_per_minute_avg", "kb_end", "tables_kb_end",
                "loadkb_total", "widgets_login", "widgets_end", "calls_total", "fake_game_errors")
LONG_KEYS = ("own_garbage_kb_per_minute_after_10", "kb_end", "kb_at_010min", "fake_game_errors")
_serial = itertools.count(1)


class MeasureError(Exception):
    """A measurement that cannot be trusted. The try is not scored."""


# ---------------------------------------------------------------- parsing

def _number(key, text):
    if not re.fullmatch(r"-?\d+(\.\d+)?", text):
        raise MeasureError("line %s is not a number: %r" % (key, text[:60]))
    return int(round(float(text)))


def _read_keys(text, wanted, prefix=None):
    """Only the wanted keys (and keys starting with prefix) are looked at; every other line is skipped unread."""
    found = {}
    for line in text.splitlines():
        key, eq, value = line.partition("=")
        if not eq or not (key in wanted or (prefix and key.startswith(prefix))):
            continue
        if key in found:
            raise MeasureError("line %s appears twice" % key)
        found[key] = _number(key, value.strip())
    missing = [k for k in wanted if k not in found]
    if missing:
        raise MeasureError("missing line(s): " + ", ".join(missing))
    return found


def parse_session(text):
    """One 10-minute --own report."""
    v = _read_keys(text, SESSION_KEYS, prefix="calls_")
    calls = {k[len("calls_"):]: n for k, n in v.items() if k.startswith("calls_") and k != "calls_total"}
    if not calls:
        raise MeasureError("missing line(s): calls_<Method>")
    # the total is how a dropped per-method line is noticed (an absent method would otherwise look like 0 calls)
    if sum(calls.values()) != v["calls_total"]:
        raise MeasureError("calls_total=%d but the per-method lines add up to %d" % (v["calls_total"], sum(calls.values())))
    out = {k: v[k] for k in SESSION_KEYS}
    out["calls"] = calls
    return out


def parse_long(text):
    """The 30-minute driver report of the confirm step."""
    v = _read_keys(text, LONG_KEYS)
    if v["fake_game_errors"]:
        raise MeasureError("the 30-minute run had %d fake-game errors" % v["fake_game_errors"])
    return {"held_growth_30": v["kb_end"] - v["kb_at_010min"], "own_after_10": v["own_garbage_kb_per_minute_after_10"]}


def parse_screens(text):
    """The first table of profile-tests --screens: sum of the KB column and of six call columns over its 42 rows."""
    kb, calls, steps, errors = 0, dict.fromkeys(SCREEN_CALLS, 0), set(), None
    in_table = True
    for line in text.splitlines():
        if line.startswith("== "):
            in_table = False  # the "worst N" table repeats rows
        m = re.fullmatch(r"errors in the fake game: (\d+)\s*", line)
        if m:
            errors = int(m.group(1))
        if not in_table or not line.startswith("|"):
            continue
        cells = [c.strip() for c in line[1:].split("|")]
        if cells[C_STEP] == "step":
            continue  # the heading
        if len(cells) != CELLS:
            raise MeasureError("screen row %r has %d cells, expected %d" % (cells[C_STEP], len(cells), CELLS))
        if cells[C_STEP] in steps:
            raise MeasureError("screen step %r appears twice" % cells[C_STEP])
        steps.add(cells[C_STEP])
        kb += _number("screen KB", cells[C_KB])
        for name, col in (("SetPoint", C_SETPOINT), ("SetText", C_SETTEXT), ("SetSize", C_SETSIZE), ("measure", C_MEASURE)):
            calls[name] += _number("screen " + name, cells[col])
        show, slash, hide = cells[C_SHOWHIDE].partition("/")
        if not slash:
            raise MeasureError("screen row %r: no show/hide cell" % cells[C_STEP])
        calls["Show"] += _number("screen Show", show.strip())
        calls["Hide"] += _number("screen Hide", hide.strip())
    if len(steps) != SCREEN_ROWS:
        raise MeasureError("%d screen rows, expected %d" % (len(steps), SCREEN_ROWS))
    if errors is None:
        raise MeasureError("missing line: errors in the fake game")
    return {"screens": kb, "screens_calls": calls, "errors": errors}


def parse_scenes(text):
    """The two "login KB N" lines of tests/run.lua scenes: with WUBER_SCENES_PRINT=1."""
    got = [int(n) for n in re.findall(r"^login KB (\d+) \(", text, re.M)]
    if len(got) != 2:
        raise MeasureError("%d 'login KB' lines, expected 2" % len(got))
    return got


def parse_hints(text, target):
    """--funcs report -> at most 8 hint lines for target, biggest own garbage first.
    The tool puts a stopwatch field between the name and the memory field; it is cut away before anything is read."""
    short = target.replace("\\", "/")
    short = short.split("Wuber/", 1)[1] if "Wuber/" in short else short
    own, rows = {}, 0
    for line in text.splitlines():
        if not re.match(r"prof_\d+=", line):
            continue
        fields = line.split("=", 1)[1].split(" | ")
        name, memory = fields[0], fields[-1]
        m = re.fullmatch(r"alloc_kb/min=\d+ \(of it the addon's own code: (\d+)\)", memory.strip())
        if not m:
            raise MeasureError("unreadable profile line: " + name[:80])
        rows += 1
        chain = name.split(" < ")
        path, colon, at = chain[0].rpartition(":")
        if colon and path == short:
            kb, callers = own.get(at, (0, None))
            own[at] = (kb + int(m.group(1)), callers or chain[1:2])
    if not rows:
        raise MeasureError("missing line(s): prof_NN")
    best = sorted(((kb, at, c) for at, (kb, c) in own.items() if kb > 0), key=lambda r: (-r[0], int(r[1])))[:8]
    return ["rough hint: the function starting at line %s makes about %d KB a minute of its own garbage%s"
            % (at, kb, (" (one caller: %s)" % c[0]) if c else "") for kb, at, c in best]


# ---------------------------------------------------------------- running

def _run_low(cmd, cwd, env, timeout_s):
    p = subprocess.run(cmd, cwd=cwd, env=env, timeout=timeout_s, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return {"exit": p.returncode, "out": p.stdout.decode("utf-8", "replace")}


def _env(extra):
    env = {k: v for k, v in os.environ.items() if not re.search(r"TOKEN|SECRET|PASSWORD|API_?KEY", k, re.I)}
    env.update({"WUBER_LUA": LUA, "WUBER_WOW_RUNNING": "0"})
    env.update(extra)
    return env


def _out_path(tree, name):
    """A new file name every time, so an old report can never be read as this run's."""
    folder = os.path.join(os.path.abspath(tree), "tests", "out")
    os.makedirs(folder, exist_ok=True)
    while True:
        p = os.path.join(folder, "measure-%d-%d-%s.txt" % (os.getpid(), next(_serial), name)).replace("\\", "/")
        if not os.path.exists(p):
            return p


def _check_exit(what, res, allowed=(0,)):
    if res["exit"] not in allowed:
        raise MeasureError("%s ended with exit %s: %s" % (what, res["exit"], res.get("out", "")[-300:].strip()))


def _read(what, path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError as e:
        raise MeasureError("%s wrote no report (%s)" % (what, e.__class__.__name__))


def _perf(tree, role, minutes, flag, timeout_s):
    what = "perf-audit %s %d min %s" % (role, minutes, flag)
    out = _out_path(tree, "perf-%s-%d%s" % (role, minutes, flag.strip("-")))
    res = _run_low([LUA, "tools/perf-audit.lua", "--role", role, "--minutes", str(minutes), flag, "--out", out],
                   tree, _env({}), timeout_s)
    _check_exit(what, res)
    return _read(what, out)


def _screens(tree):
    out = _out_path(tree, "screens")
    res = _run_low([LUA, "tools/profile-tests.lua", "--screens"], tree, _env({"WUBER_PROF": out}), TIMEOUT_S)
    _check_exit("profile-tests --screens", res, (0, 1))  # 1 = it saw fake-game errors
    got = parse_screens(_read("profile-tests --screens", out))
    if res["exit"] and not got["errors"]:
        raise MeasureError("profile-tests --screens failed without naming an error")
    return got


def _scenes(tree):
    res = _run_low([LUA, "tests/run.lua", "scenes:"], tree, _env({"WUBER_SCENES_PRINT": "1"}), TIMEOUT_S)
    _check_exit("the login scenes", res)
    return parse_scenes(res["out"].replace("\r", ""))


def measure(tree, procs):
    with ThreadPoolExecutor(max_workers=max(1, min(int(procs), 4))) as pool:
        sessions = {r: pool.submit(_perf, tree, r, MINUTES, "--own", TIMEOUT_S) for r in ROLES}
        screens = pool.submit(_screens, tree)
        scenes = pool.submit(_scenes, tree)
        d, r = (parse_session(sessions[role].result()) for role in ROLES)
        s, login = screens.result(), scenes.result()
    calls = {m: d["calls"].get(m, 0) + r["calls"].get(m, 0) for m in sorted(set(d["calls"]) | set(r["calls"]))}
    return {
        "driver_own": d["own_garbage_kb_per_minute_avg"], "rider_own": r["own_garbage_kb_per_minute_avg"],
        "driver_total": d["garbage_kb_per_minute_avg"], "rider_total": r["garbage_kb_per_minute_avg"],
        "screens": s["screens"], "held_driver": d["kb_end"], "held_rider": r["kb_end"], "login_kb": login,
        "code_kb": d["loadkb_total"], "tables_kb": [d["tables_kb_end"], r["tables_kb_end"]],
        "widgets": [d["widgets_login"], d["widgets_end"], r["widgets_login"], r["widgets_end"]],
        "session_calls": calls, "screens_calls": s["screens_calls"],
        "errors": d["fake_game_errors"] + r["fake_game_errors"] + s["errors"],
        # beyond the contract: the same counts per session, so a rise in one cannot hide behind a fall in the other
        "session_calls_by_role": {"driver": d["calls"], "rider": r["calls"]},
    }


def confirm_extra(tree):
    return parse_long(_perf(tree, "driver", LONG_MINUTES, "--own", LONG_TIMEOUT_S))


def _combine(values, pick):
    """The same shape as the inputs, with pick() applied to each column of numbers. A key absent in one run counts
    only inside the call tables, where parse_session has already proved that absent means no calls."""
    first = values[0]
    if isinstance(first, dict):
        keys = sorted(set().union(*values))
        return {k: _combine([v.get(k, 0) if isinstance(first.get(k, 0), int) else v[k] for v in values], pick) for k in keys}
    if isinstance(first, list):
        return [_combine(list(col), pick) for col in zip(*values)]
    return pick(values)


def summarize(runs):
    if not runs:
        raise MeasureError("no baseline runs")
    if any(r["errors"] for r in runs):
        raise MeasureError("a baseline run had fake-game errors")
    if any(set(r) != set(runs[0]) for r in runs):
        raise MeasureError("the baseline runs do not hold the same figures")
    return {"best": _combine(runs, lambda v: sorted(v)[(len(v) - 1) // 2]),  # the middle run
            "wobble": _combine(runs, lambda v: max(v) - min(v))}


def baseline(tree, n):
    return summarize([measure(tree, 4) for _ in range(n)])


# ---------------------------------------------------------------- deciding

def _get(d, key, what):
    if key not in d or d[key] is None:
        raise MeasureError("%s has no figure %r" % (what, key))
    return d[key]


def _pair(best, now, key):
    return _get(best, key, "the best so far"), _get(now, key, "this try")


# guard name in goals.json -> figure(s) it watches
PCT_GUARDS = {"total_garbage_driver": "driver_total", "total_garbage_rider": "rider_total",
              "screens_garbage": "screens", "code_kb": "code_kb"}
KB_GUARDS = {"held_driver": "held_driver", "held_rider": "held_rider", "login_kb": "login_kb",
             "tables_kb": "tables_kb"}
GATE_GUARDS = ("suite", "seen_by_players")  # gate.suite's job
CONFIRM_GUARDS = ("held_growth_long_run", "held_out_view")  # judged when the try carries the 30-minute figures


def _each(guard, best, now, key, allowed):
    b, n = _pair(best, now, key)
    bs, ns = (b, n) if isinstance(b, list) else ([b], [n])
    if len(bs) != len(ns):
        raise MeasureError("%r has a different number of figures" % key)
    for i, (x, y) in enumerate(zip(bs, ns)):
        if y > x + allowed(x):
            return "%s: %s%s rose from %d to %d" % (guard, key, "[%d]" % i if len(bs) > 1 else "", x, y)
    return None


def _calls_rise(guard, label, b, n):
    if not b or not n:
        raise MeasureError("%s: no call counts for %s" % (guard, label))
    for method in sorted(n):
        if n[method] > b.get(method, 0):
            return "%s: %s%s calls rose from %d to %d" % (guard, label, method, b.get(method, 0), n[method])
    if sum(n.values()) > sum(b.values()):
        return "%s: %stotal calls rose" % (guard, label)
    return None


def _guard(name, rule, best, now):
    if name in PCT_GUARDS:
        pct = rule["max_rise_pct"]
        return _each(name, best, now, PCT_GUARDS[name], lambda x: x * pct / 100.0)
    if name in KB_GUARDS:
        kb = rule["max_rise_kb"]
        return _each(name, best, now, KB_GUARDS[name], lambda x: kb)
    if name == "widgets":
        return _each(name, best, now, "widgets", lambda x: rule["max_rise"])
    if name == "session_game_calls":
        b, n = _pair(best, now, "session_calls")
        why = _calls_rise(name, "", b, n)
        # per session too, when measure() gave it
        if not why and ("session_calls_by_role" in best or "session_calls_by_role" in now):
            br, nr = _pair(best, now, "session_calls_by_role")
            for role in ROLES:
                why = why or _calls_rise(name, role + " ", _get(br, role, "the best so far"), _get(nr, role, "this try"))
        return why
    if name == "screens_calls":
        b, n = _pair(best, now, "screens_calls")
        for method in rule["baseline"]:
            x, y = _pair(b, n, method)
            if y > x:
                return "%s: %s rose from %d to %d" % (name, method, x, y)
        return None
    if name == "fake_game_errors":
        e = _get(now, "errors", "this try")
        return "fake_game_errors: %d" % e if e > rule else None
    if name in GATE_GUARDS:
        return None
    if name in CONFIRM_GUARDS:
        if "held_growth_30" not in now and "own_after_10" not in now:
            return None  # step 8: the 30-minute run has not happened yet
        if name == "held_growth_long_run":
            m = re.search(r"plus (\d+) KB", rule["rule"])
            if not m:
                raise MeasureError("held_growth_long_run: no KB allowance in its rule text")
            return _each(name, best, now, "held_growth_30", lambda x: int(m.group(1)))
        b, n = _pair(best, now, "own_after_10")
        return None if n < b else "held_out_view: own garbage after minute 10 is %d, not under %d" % (n, b)
    raise MeasureError("goals.json has a guard this measurer does not know: %s" % name)


def _noise(goal, file_best, wobble):
    limit = goal["confirm"]["wobble_limit_pct_of_score"]
    for s in SCORES:
        w, b = _get(wobble, s, "the wobble"), _get(file_best, s, "the best so far")
        if w > b * limit / 100.0:
            return "too noisy to judge: %s wobbles by %d, over %s%% of %d" % (s, w, limit, b)
    return None


def verdict(goal, file_best, now, wobble):
    """Keep only if one score is clearly lower, the other is not higher, and no guard is worse."""
    rule = goal["keep_if"]
    noisy = _noise(goal, file_best, wobble)
    guards = [_guard(n, g, file_best, now) for n, g in goal["guards"].items()]  # all read first: a missing figure raises
    wins, worse = [], []
    for s in SCORES:
        b, n = _pair(file_best, now, s)
        gain = b - n
        if gain >= rule["and_lower_by_kb_min"] and gain * 100.0 >= b * rule["one_score_lower_by_pct"]:
            wins.append("%s %d -> %d KB a minute" % (s, b, n))
        if n * 100 > b * (100 + rule["no_other_score_higher_by_pct"]):  # (1 + pct/100) would round the limit down
            worse.append("%s rose from %d to %d" % (s, b, n))
    if noisy:
        return {"keep": False, "why": noisy}
    if worse:
        return {"keep": False, "why": "; ".join(worse)}
    if not wins:
        return {"keep": False, "why": "no score lower by %s%% and %d KB a minute" % (rule["one_score_lower_by_pct"], rule["and_lower_by_kb_min"])}
    broken = [g for g in guards if g]
    if broken:
        return {"keep": False, "why": "; ".join(broken)}
    return {"keep": True, "why": "; ".join(wins)}


def agrees(goal, first, second, wobble):
    """Confirm step: the second measurement of the same change gives the same scores, within the wobble."""
    limit = goal["confirm"]["wobble_limit_pct_of_score"]
    for s in SCORES:
        a, b = _get(first, s, "the first measurement"), _get(second, s, "the second measurement")
        allowed = max(_get(wobble, s, "the wobble"), a * limit / 100.0)
        if abs(a - b) > allowed:
            return {"keep": False, "why": "%s measured %d, then %d" % (s, a, b)}
    return {"keep": True, "why": "the second measurement agrees"}


