"""Tests to update (a visible goal: goal 5, ui-simple).

Wuber's tests check the exact English of many texts, and some check a layout that was built around one text. A change
that shortens a text fails such a test by design, so the gate could never keep one. When the goal's "tests_to_update"
block is on, a test that fails on the change and not on the untouched tree no longer rejects the change when the gate
can tie the failure to a text the change removed. It is listed in the proposal as a test to update; the maintainer
sees the list with the proposal, and the test is changed in the same pull request if he takes it.

A failing test is a test to update only when one of these holds:
  quotes   its failure line quotes a text the change removed ("expected Best hours, last 7 days, got Best hours")
  built    the test's own code quotes such a text, whole or a piece of it that the changed file no longer has: its
           name, its body, the comment right above it, or a helper or constant of the file's shared setup (above its
           first test) that the test's body uses by name (a wording check, or a layout check built on the old words)
  ratchet  it is a counter the goal names ("ratchets") and it rose by no more than the texts the change touched

Everything else is a real failure and rejects as before: a Lua error, a run that did not finish, a test in a file
the goal keeps exact ("exact" and the goal's gate_tests: the button and probe gates), a failure with no test file
named, and any failure nothing ties to the old text. One real failure rejects the change, however many of its other
failures are only wording. More tests to update than "max_tests" also reject: that is not a small proposal.

Pure Python (no file is read here: the caller hands in read(path)); runs on the runner, tested on the PC.
"""
import difflib
import re

from . import rules

STAGES = ("cheap", "suite")
MAX_TESTS = 12
LINE_MIN_LETTERS = 4   # a removed text with fewer letters proves nothing when a failure line quotes it
CODE_MIN_LETTERS = 8   # quoted in a test's code: at least this many letters ...
CODE_MIN_WORDS = 2     # ... and this many words ("last" or "Open" alone is in any test)
PIECE_WORDS = 3        # a quoted piece of a removed text proves it alone from this many words ...
PIECE_LETTERS = 12     # ... and letters; a shorter piece only when the changed file no longer has it anywhere
HEAD_LINES = 12        # the comment right above a test belongs to it, up to this many lines
HELPERS = ("tests/run.lua", "tests/harness.lua", "tests/lib/")  # a failure raised there is looked up in its test
WHY_WORDS = {"quotes": "its failure quotes the old text", "built": "its code is built on the old text",
             "ratchet": "a count that rises with a new text"}

_PLACE = re.compile(r"%\d*\$?[-+#0]*\d*(?:\.\d+)?[sdifgxXcq%]|\{\w+\}|\|c[0-9a-fA-F]{8}|\|r|\|T[^|]*\|t|\|n|\\n|\n")
_BROKEN = re.compile(r"attempt to (?:index|call|perform|compare|concatenate)|bad argument #|stack overflow|"
                     r"Lua errors?\b|timed out|did not finish|not enough memory", re.I)
_SITE = re.compile(r"(tests/[\w./-]+?\.lua):(\d+)")
_DECL = re.compile(r"^\s*test\w*\s*\(")
_OWNER = re.compile(r"^(?:local\s+)?(?:function\s+([\w.:]+)|([A-Za-z_][\w.]*)\s*=)")  # a top-level definition
_LETTER = re.compile(r"[^\W_]", re.U)


# ---------------------------------------------------------------------------- the goal's switch

def settings(goal):
    """The goal's "tests_to_update" block when it is on, else None. Only a visible goal may list tests to update."""
    block = (goal or {}).get("tests_to_update")
    if not isinstance(block, dict) or block.get("on") is not True or goal.get("kind") != "visible":
        return None
    return block


def on(goal, stage):
    """Does this gate stage ("cheap" or "suite") list tests to update for the goal?"""
    block = settings(goal)
    return block is not None and stage in block.get("stages", STAGES)


def most(goal):
    """The most tests one proposal may ask to update, or None when the goal lists none."""
    block = settings(goal)
    return None if block is None else int(block.get("max_tests", MAX_TESTS))


def exact_paths(goal):
    """The test files (and folders) whose failures always reject: the block's "exact" and the goal's gate tests."""
    block = settings(goal) or {}
    out = [str(p) for p in block.get("exact") or []]
    gate = (goal.get("gate_tests") or {}).get("value") or ""
    return out + ["tests/%s.lua" % name.strip() for name in gate.split(",") if name.strip()]


def ratchets(goal):
    return list((settings(goal) or {}).get("ratchets") or [])


# ---------------------------------------------------------------------------- the change's texts

def _shown(text):
    """A text as it stands in Lua source -> as a player (and a failure line) shows it: its escapes undone."""
    raw = text.encode("utf-8", "surrogateescape")
    raw = re.sub(rb"\\(\d{1,3})", lambda m: bytes([int(m.group(1)) & 255]), raw)
    raw = re.sub(rb"\\([\"'\\])", rb"\1", raw)
    return raw.decode("utf-8", "replace")


def literal_parts(text):
    """The text's own words: what is left between its places (%s, {name}), colour codes, pictures and line breaks."""
    return [p.strip() for p in _PLACE.split(_shown(text)) if p.strip()]


def weight(text):
    """(words, letters) of the text's literal parts: how much a quote of it proves."""
    joined = " ".join(literal_parts(text))
    return sum(1 for t in joined.split() if _LETTER.search(t)), len(_LETTER.findall(joined))


def _squeeze(text):
    return " ".join(text.split())


def pieces(code):
    """The quoted strings of a piece of Lua code that are long enough to prove something, as shown."""
    out = []
    for kind, raw in rules._tokens(code):
        if kind in ("string", "longstring"):
            s = _squeeze(_shown(rules._string_value(kind, raw)))
            words, letters = weight(s)
            if words >= CODE_MIN_WORDS and letters >= CODE_MIN_LETTERS:
                out.append(s)
    return out


def text_pattern(text):
    """A pattern that finds the text as shown, its places filled with anything; None when it has no words of its own."""
    parts = literal_parts(text)
    if not parts:
        return None
    body = r".{0,60}?".join(r"\s+".join(re.escape(w) for w in p.split()) for p in parts)
    head = r"(?<![^\W_])" if _LETTER.match(parts[0]) else ""
    tail = r"(?![^\W_])" if _LETTER.match(parts[-1][-1]) else ""
    return re.compile(head + body + tail)


def change_texts(old_text, new_text):
    """The player texts of the file before and after -> {"gone": the texts the change removed, "fresh": the ones it
    brings, "now": {gone text: the new text that most likely stands in for it, or ""}, "touched": how many texts
    went or came, "after": the changed file as shown}. A removed text that still reads inside a new one (its pattern
    finds it there) proves nothing and is left out of "gone"."""
    old_keys, old_sent = rules._player_texts(rules._tokens(old_text))
    new_keys, new_sent = rules._player_texts(rules._tokens(new_text))
    old_all, new_all = old_keys | old_sent, new_keys | new_sent
    fresh = sorted(new_all - old_all)
    went = sorted(old_all - new_all)
    gone = []
    for g in went:
        pat = text_pattern(g)
        if pat is not None and not any(pat.search(_shown(f)) for f in fresh):
            gone.append(g)
    gone.sort(key=lambda g: (-weight(g)[1], g))  # the longest first: the strongest proof names the entry
    # each new text stands in for one text that went: the most alike pairs first
    pairs = sorted(((difflib.SequenceMatcher(None, g, f).ratio(), g, f) for g in went for f in fresh), reverse=True)
    now, used = {g: "" for g in went}, set()
    for ratio, g, f in pairs:
        if not now[g] and f not in used and (ratio >= 0.3 or len(went) == len(fresh) == 1):
            now[g] = f
            used.add(f)
    return {"gone": gone, "fresh": fresh, "now": now, "touched": len(went) + len(fresh),
            "after": _squeeze(_shown(new_text))}


# ---------------------------------------------------------------------------- one failing test

def sites(line):
    """[(test file, line number)] named in a failure line, in order."""
    return [(p, int(n)) for p, n in _SITE.findall(line or "")]


def test_site(line):
    """The (file, line) of the test itself: the first one that is not the runner or the shared harness."""
    for path, n in sites(line):
        if not path.startswith(HELPERS):
            return path, n
    return None


def shared_blocks(shared):
    """The shared part of a test file, cut at its top-level definitions: [(name, first line index, text)]. The lines
    above the first definition have the name ""."""
    blocks, name, start, held = [], "", 0, []
    for i, line in enumerate(shared.split("\n")):
        m = _OWNER.match(line)
        if m:
            blocks.append((name, start, "\n".join(held)))
            name, start, held = m.group(1) or m.group(2), i, []
        held.append(line)
    blocks.append((name, start, "\n".join(held)))
    return blocks


def used_setup(shared, body, n):
    """The shared code a test stands on: the helpers and constants its body uses by name; for a failure inside the
    shared part itself (no body), the helper that holds line n."""
    blocks = shared_blocks(shared)
    if not body:
        at = [b for b in blocks if b[1] <= n - 1]
        return at[-1][2] if at and at[-1][0] else ""
    return "\n".join(text for name, _, text in blocks
                     if name and re.search(r"(?<![\w.:])" + re.escape(name) + r"(?!\w)", body))


def test_code(code, n):
    """(the code of the test around line n with the comment right above it, the file's shared part above its first
    test). A line in the shared part belongs to no test: ("", shared)."""
    lines = code.replace("\r\n", "\n").split("\n")
    decls = [i for i, l in enumerate(lines) if _DECL.match(l)]
    shared = "\n".join(lines[:decls[0]] if decls else lines)
    at = min(max(n - 1, 0), len(lines) - 1)
    starts = [i for i in decls if i <= at]
    if not starts:
        return "", shared
    start = starts[-1]
    end = next((i for i in decls if i > at), len(lines))
    while end - 1 > at and (not lines[end - 1].strip() or lines[end - 1].lstrip().startswith("--")):
        end -= 1  # the comment above the next test is the next test's
    head = start
    while head > 0 and start - head < HEAD_LINES and lines[head - 1].lstrip().startswith("--"):
        head -= 1
    return "\n".join(lines[head:end]), shared


def _says(line):
    return (line or "").split(" | stack traceback:")[0].strip()[:300]


def hopeless(failure, exact=()):
    """True when no change of texts makes this failure a test to update: a Lua error or a run that did not finish, no
    test file named in its line, or a test file that stays exact."""
    line = failure.get("line", "") or ""
    found = sites(line)
    return bool(_BROKEN.search(line) or not found or (exact and any(p.startswith(tuple(exact)) for p, _ in found)))


def explain(failure, texts, read=None, exact=(), ratchet_rules=()):
    """One test that fails only on the change -> its entry for the proposal's list, or None: a real failure.
    failure: {"test", "line"} as the gate records it; texts: change_texts(); read(path) -> the test file's text or
    None; exact: test paths (or folders) that never count; ratchet_rules: the goal's "ratchets"."""
    name, line = failure.get("test", ""), failure.get("line", "") or ""
    if hopeless(failure, exact):
        return None
    site = test_site(line) or sites(line)[0]
    entry = {"test": name, "line": line, "file": site[0], "at": site[1], "says": _says(line), "was": "", "now": ""}
    for rule in ratchet_rules:
        m = re.search(rule["pattern"], line)
        if m:
            rise = int(m.group(1)) - int(m.group(2))
            if 1 <= rise <= texts.get("touched", len(texts["fresh"])):
                return dict(entry, why="ratchet", note=rule.get("what", ""))
            return None
    shown = _shown(line)
    for g in texts["gone"]:
        if weight(g)[1] >= LINE_MIN_LETTERS and text_pattern(g).search(shown):
            return dict(entry, why="quotes", was=g, now=texts["now"].get(g, ""))
    code = read(site[0]) if read else None
    body, shared = test_code(code, site[1]) if code else ("", "")
    setup = used_setup(shared, body, site[1]) if shared else ""
    where = _shown("\n".join((name, body, setup)))
    for g in texts["gone"]:
        words, letters = weight(g)
        if words >= CODE_MIN_WORDS and letters >= CODE_MIN_LETTERS and text_pattern(g).search(where):
            return dict(entry, why="built", was=g, now=texts["now"].get(g, ""))
    quoted = pieces(body + "\n" + setup) if body or setup else []
    for g in texts["gone"]:  # a piece of the old text (text:find("Only you and your own windows")) the file has lost
        whole = _squeeze(_shown(g))
        for piece in quoted:
            words, letters = weight(piece)
            strong = words >= PIECE_WORDS and letters >= PIECE_LETTERS
            if piece in whole and (strong or piece not in texts.get("after", "")):
                return dict(entry, why="built", was=g, now=texts["now"].get(g, ""))
    return None


def split(failures, texts, read=None, exact=(), ratchet_rules=()):
    """The tests that fail only on the change -> (tests to update, real failures). Each test file is read once."""
    seen = {}

    def cached(path):
        if path not in seen:
            try:
                seen[path] = read(path) if read else None
            except (OSError, ValueError):
                seen[path] = None
        return seen[path]

    update, real = [], []
    for f in failures:
        got = explain(f, texts, cached, exact, ratchet_rules)
        if got is None:
            real.append(f)
        else:
            update.append(got)
    return update, real


def for_goal(goal, old_text, new_text, failures, read=None):
    """split() with the goal's own settings: -> (tests to update, real failures)."""
    return split(failures, change_texts(old_text, new_text), read, exact_paths(goal), ratchets(goal))


def counts_fit(base, variant, n):
    """Do the two trees' test counts differ by exactly n tests that pass untouched and fail on the change?"""
    if not base or not variant:
        return False
    return (variant["failed"] == base["failed"] + n and variant["passed"] == base["passed"] - n
            and variant.get("pending", 0) == base.get("pending", 0) and variant.get("skipped", 0) == base.get("skipped", 0))


def merge(*lists):
    """Several lists of tests to update -> one, each test once (the first entry of a test wins)."""
    out, seen = [], set()
    for entries in lists:
        for e in entries or []:
            if e.get("test") not in seen:
                seen.add(e.get("test"))
                out.append(e)
    return out


def count_words(n):
    """'1 test to update', '3 tests to update'."""
    return "%d test%s to update" % (n, "" if n == 1 else "s")


def why_words(entry):
    """'its failure quotes the old text "Best hours, last 7 days" (now "Best hours")'."""
    words = WHY_WORDS.get(entry.get("why"), entry.get("why") or "?")
    if entry.get("why") == "ratchet":
        return entry.get("note") or words
    if entry.get("was"):
        words += ' "%s"' % entry["was"]
        words += ' (now "%s")' % entry["now"] if entry.get("now") else " (now gone)"
    return words
