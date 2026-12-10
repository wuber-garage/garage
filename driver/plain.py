"""The status page in plain words: what each banked idea changes, why it is not kept yet, the whole table of banked
ideas, and which Wuber release is under test. Pure functions over the bank; nothing here scores anything."""
import html
import re

from . import ideas

# what a player knows each file as
AREAS = {
    "UI/Driver/Rows.lua": "Driver list", "UI/Driver/Draw.lua": "Driver screen", "UI/Window.lua": "Main window",
    "UI/Map/Map.lua": "Map", "UI/Minimap.lua": "Minimap button", "Theme/Tokens.lua": "Text and boxes on every screen",
    "Theme/Forms.lua": "Settings pages and scrolling lists", "FX/Effects.lua": "Visual effects",
    "Drive/Core.lua": "Driving mode", "Drive/Places.lua": "Reading ride requests in chat",
    "Core/Runtime.lua": "The addon's background engine", "Core/Places.lua": "Finding where you are",
    "Net/Rides.lua": "The rider's side of a ride", "Net/Requests.lua": "The driver's side of a ride request",
}
EFFECTS = {"memory": "uses less memory", "calls-and-messages": "does less repeated work, so the game runs lighter",
           "desync": "fewer rides go wrong after a reload or a lost message"}
GOAL_NAMES = {"memory": "Less memory", "calls-and-messages": "Less work for the game", "desync": "Fewer broken rides"}
CODE_NAME = re.compile(r"`|\.lua\b|\(\)|[A-Za-z0-9]_[A-Za-z0-9]|\b[A-Za-z]+\.[A-Z]\w*|\b[a-z]+[A-Z]\w*|\b[A-Z][a-z]+[A-Z]\w*")
LONGEST = 120
CLOSED = (ideas.UNKEPT, ideas.STALE, ideas.RETIRED)


def esc(x):
    return html.escape(str(x))


def clean(text):
    """True for a line a non-programmer can read: short, no code names."""
    return bool(text) and len(text) <= LONGEST and not CODE_NAME.search(text)


def area(rel):
    short = rel.replace("Wuber/", "")
    return AREAS.get(short, "Part of the addon")


def line(e):
    """What the idea changes and what players would notice, in one line."""
    if clean(e.get("plain")):
        return e["plain"]
    return "%s: %s" % (area(e["file"]), EFFECTS.get(e["goal"], "a small improvement"))


def reason(why):
    """A recorded reason in plain words."""
    why = why or ""
    if "repairs did not pass; the last:" in why:
        return reason(why.split("the last:", 1)[1]) + ", even after repairs"
    if "what players see differs" in why:
        return "a screen looked different"
    m = re.search(r"(\d+) passed, (\d+) failed; untouched (\d+) passed, (\d+) failed", why)
    if m or why.startswith("own tests differ"):
        n = int(m.group(2)) - int(m.group(4)) if m else 0
        if not m:
            f = re.search(r"'failed': (\d+).*?'failed': (\d+)", why)
            n = int(f.group(1)) - int(f.group(2)) if f else 1
        return "one test failed" if n <= 1 else "%d tests failed" % n
    if " rose " in why:
        return "it helped, but used more memory" if "memory" in why else "it helped, but made something else worse"
    m = re.search(r"not (\d+)% fewer", why) or re.search(r"lower by (\d+)%", why)
    if m:
        return "helped, but less than the %s%% bar" % m.group(1)
    if "no score lower" in why:
        return "it did not help enough"
    if "added lines" in why:
        return "the change grew too big for the rules"
    if "waiting for the full test run" in why or why == "lower":
        return "not through the full test run yet"
    if why.startswith("out of date") or "file changed" in why or "already has all" in why:
        return "that file changed before it could be used"
    if "does not parse" in why or "check.lua" in why:
        return "the code did not pass the basic checks"
    if "no verdict" in why:
        return "the test run did not finish"
    if "tried before" in why:
        return "the same change was already tried"
    return "it did not pass the checks"


def why(e):
    """Why the idea is not kept (yet); "" for a kept one."""
    if e["status"] == ideas.KEPT:
        return ""
    if e["status"] == ideas.RETIRED:
        return e.get("end") or "retired"
    if e["status"] == ideas.STALE:
        return reason("file changed")
    if e["kind"] == "stack" and not e.get("why"):
        return "several small ideas being tried together"
    return reason(e.get("why") or e.get("end"))


def state_words(e, state):
    """waiting / in the suite / repair try n of 2 / stacked with ... / kept / retired: reason."""
    status = e["status"]
    if status == ideas.KEPT:
        return "kept"
    if status == ideas.RETIRED:
        return "retired: %s" % why(e)
    if status in (ideas.UNKEPT, ideas.STALE):
        return "retired: %s" % why(e)
    retest = state.get("retest") or {}
    if retest.get("active") and any(i.get("key") == e["id"] and i["stage"] != "done" for i in retest["items"]):
        return "waiting to be re-tested on %s" % retest["release"]
    pend = state.get("pending") or {}
    for item in pend.get("items") or []:
        if e["id"] in (item.get("id"), item.get("bank_root")):
            if pend.get("phase") == "suite":
                return "in the suite"
            if item.get("bank_kind") == "repair":
                return "repair try %d of %d" % (e["repairs"] + 1, ideas.REPAIRS)
            return "being tested"
    if status == ideas.IN_STACK:
        for other in (state.get("bank") or {}).values():
            if e["id"] in (other.get("members") or []):
                n = len(other["members"]) - 1
                return "stacked with %d other idea%s" % (n, "" if n == 1 else "s")
        return "stacked with others"
    if any(e["id"] in (i.get("id"), i.get("bank_root")) for i in state.get("promising") or []):
        return "waiting for the suite"
    if e.get("repairs"):
        return "waiting for repair try %d of %d" % (e["repairs"] + 1, ideas.REPAIRS)
    return "waiting"


def row(e, state):
    return {"id": e["id"], "goal": e["goal"], "file": e["file"].replace("Wuber/", ""), "line": line(e), "why": why(e),
            "gain": e["gain"], "state": state_words(e, state), "when": e.get("when", ""),
            "retested": e.get("retested", ""), "technical": "%s (%s)" % (e.get("idea", ""), e.get("why", "")),
            "closed": e["status"] in CLOSED}


def _entries(state):
    return [e for e in (state.get("bank") or {}).values() if e["status"] != ideas.SPENT]


def best(state, n=3):
    """The best ideas still alive."""
    live = sorted((e for e in _entries(state) if e["status"] not in CLOSED), key=lambda e: (-e["gain"], e["id"]))
    return [row(e, state) for e in live[:n]]


def groups(state, goals):
    """[{"goal", "name", "rows"}]: the newest goal first, the best gain first within a goal."""
    order = {g["id"]: g.get("priority", 0) for g in (goals or {}).get("goals", [])}
    by = {}
    for e in _entries(state):
        by.setdefault(e["goal"], []).append(e)
    return [{"goal": g, "name": GOAL_NAMES.get(g, g.replace("-", " ")),
             "rows": [row(e, state) for e in sorted(by[g], key=lambda e: (-e["gain"], e["id"]))]}
            for g in sorted(by, key=lambda g: -order.get(g, 0))]


def details(r):
    return ('<details data-key="%s"><summary>technical</summary><div class="why">%s</div></details>'
            % (esc(r["id"]), esc(r["technical"])))


def _tr(r):
    note = ('<div class="why">Not kept yet: %s</div>' % esc(r["why"])) if r["why"] and not r["closed"] else ""
    again = ('<div class="why">re-tested on %s</div>' % esc(r["retested"])) if r["retested"] else ""
    return ('<tr data-id="%s"%s><td>%s</td><td class="mono">%s</td><td>%s%s%s</td><td><b>%s%%</b></td>'
            '<td>%s%s</td><td class="dim">%s</td></tr>'
            % (esc(r["id"]), ' class="closed"' if r["closed"] else "", esc(GOAL_NAMES.get(r["goal"], r["goal"])),
               esc(r["file"]), esc(r["line"]), note, details(r), esc(r["gain"]), esc(r["state"]), again, esc(r["when"])))


def table_html(state, goals):
    """The whole "Banked ideas" table: the 3 best on top, then every idea grouped by goal."""
    found = groups(state, goals)
    if not found:
        return '<div class="dim">No ideas banked yet</div>'

    def head(text):
        return '<tr><th colspan="6">%s</th></tr>' % esc(text)

    out = ['<table class="banked"><tr><th>Goal</th><th>File</th><th>The idea</th><th>Gain</th><th>State</th>'
           '<th>Banked</th></tr>']
    top = best(state)
    if top:
        out.append(head("The %d best still alive" % len(top)))
        out += [_tr(r) for r in top]
    for g in found:
        n = len(g["rows"])
        out.append(head("%s · %d idea%s" % (g["name"], n, "" if n == 1 else "s")))
        out += [_tr(r) for r in g["rows"]]
    out.append("</table>")
    return "".join(out)


def pin_line(goals):
    short = str((goals or {}).get("wuber_commit", "?"))[:7]
    name = (goals or {}).get("wuber_release")
    if name:
        return "Testing against Wuber %s (%s)" % (name, short)
    return "Testing against Wuber, newer than the last release (%s)" % short


def retest_line(state):
    r = state.get("retest") or {}
    if not r.get("active"):
        return ""
    return "Re-testing %d saved changes on %s: %d done" % (
        len(r["items"]), r["release"], sum(i["stage"] == "done" for i in r["items"]))


# ---------------------------------------------------------------- plain lines written by the coding agent

def undescribed(bank):
    return [e for e in bank.values() if e["status"] != ideas.SPENT and not clean(e.get("plain"))]


def describe_prompt(entries, bank=None):
    out = []
    for e in entries:
        text = e.get("idea", "")
        parts = [bank[m]["idea"] for m in e.get("members") or [] if bank and m in bank]
        if parts:
            text = "several ideas combined: " + " AND ".join(parts)
        out.append("%s | screen or part: %s | %s" % (e["id"], area(e["file"]), " ".join(text.split())[:500]))
    return ("These are small code changes to a World of Warcraft addon for giving and booking rides. For each, write "
            "one line that a person who does not program understands: what it changes and what players would notice "
            "(usually the same behaviour, with less work for the game). Example: Driver list repaints only rows that "
            "changed. At most 90 characters. No code names, no function names, no file names, no underscores, no "
            "dots inside words, no backticks. Make each line different from the others.\n"
            "Answer with one line per change, exactly: id | the sentence\nNothing else.\n\n%s\n" % "\n".join(out))


def read_descriptions(reply, bank):
    """Stores the readable lines on their entries. -> how many."""
    n = 0
    for text in str(reply).splitlines():
        vid, sep, words = text.partition("|")
        vid, words = vid.strip().strip("`*- "), words.strip().rstrip(".")
        if sep and vid in bank and clean(words):
            bank[vid]["plain"] = words
            n += 1
    return n
