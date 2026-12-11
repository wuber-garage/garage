"""Goal 5 (ui-simple): fewer words on Wuber's screens, every function kept. Proposals only: nothing visible reaches
Wuber without the maintainer's look.

The score is Wuber's own word rule. tools/layout-check.lua --words walks the Lab's photo tour in the fake game (every
screen, folded and unfolded, with the shipped fonts' real metrics) and prints, for every shot, the words that show
(tests/layout/words.lua: budget by kind, tests/layout/engine.lua E.countWords: the most at any size). Every screen
weighs the same: the score is the plain sum over the shots.

  words_total          the words of every shot added up (down is better)
  screens_over_budget  shots over their kind's budget (Card 12, Action 40, Working 70/120, Reading 150, Float 40)
  layout_problems      the layout check's failing problems (cut, overlap, clipped, spill, ...; never more)

A change is kept when words_total falls by keep_if.words_lower_by or more, no shot shows more words, no shot is gone,
no shot is newly over budget, the quick layout check finds no problem the untouched tree does not have and
tools/i18n/i18n.lua check --lenient finds no new failure. The suite stage then runs the whole layout check (three
game windows at three sizes, the Daylight pass, the route walks and the nine languages' text fit gate, split as
Wuber's own CI splits it) on both trees: a problem only the change has rejects it; and the whole test suite with the
button and probe gates must pass with the same counts (the transcript is not compared: the words change on purpose).

English is the translation key (W.L["Time saved"]). A shortened text is a new key that no language file has yet; the
gate adds it to the nine files as an untranslated line (-- L["new"] = "new", shown in English until Wuber's own
translation step), exactly as tools/i18n/i18n.lua sync writes one. The old key may stay (an extra key is allowed by
the suite's lenient check). The texts themselves may only get shorter (text_rule).

scorer/words.lua names, for every text that shows, the Wuber file that made it (the engine's own widget tag), for the
files list and the coding agent's page.
"""
import collections
import os
import re
from concurrent.futures import ThreadPoolExecutor

from . import measure
from .measure import MeasureError

TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "words.lua")
LAYOUT = "tools/layout-check.lua"
QUICK = [LAYOUT, "--quick", "--words", "--no-languages", "--no-daylight", "--no-routes", "--jobs", "2"]
# the whole layout check, split as Wuber's .github/workflows/ci.yml splits it (one runner each in the suite stage)
PARTS = {
    "w2662": [[LAYOUT, "--no-daylight", "--no-routes", "--jobs", "2", "--config", "2662x2089@1", "--config",
               "2662x2089@1.5", "--config", "2662x2089@2.2"]],
    "w1920": [[LAYOUT, "--no-daylight", "--no-routes", "--jobs", "2", "--config", "1920x1080@1", "--config",
               "1920x1080@1.5", "--config", "1920x1080@2.2"]],
    "w3840": [[LAYOUT, "--no-daylight", "--no-routes", "--jobs", "2", "--config", "3840x2160@1", "--config",
               "3840x2160@1.5", "--config", "3840x2160@2.2"]],
    "extra": [[LAYOUT, "--daylight-only"], [LAYOUT, "--routes-only"]],
    "lang-a": [[LAYOUT, "--languages-only", "--locales", "deDE,ruRU", "--jobs", "2"]],
    "lang-b": [[LAYOUT, "--languages-only", "--locales", "zhCN,frFR,esES,esMX,ptBR,koKR,zhTW", "--jobs", "2"]],
}
LOCALES = ("deDE", "esES", "esMX", "frFR", "koKR", "ptBR", "ruRU", "zhCN", "zhTW")
TIMEOUT_S = 3000
SCORES = ("words_total", "screens_over_budget", "layout_problems")
TOP_TEXTS = 8
CHANGED_SHOTS = 6


# ---------------------------------------------------------------------------- parsing

_WORDS = re.compile(r"WORDS (\S+) (\d+) budget (\d+) (\S+)\s*$")
_GAUNTLET = re.compile(r"GAUNTLET layout result=(\w+) shots=(\d+) problems=(\d+)")
_RESULT = re.compile(r"^layout-check: result (\d)")  # the last line of every run (--routes-only and --daylight-only have no GAUNTLET line)
_RESULT_WORD = {"0": "pass", "1": "fail", "2": "error"}


def problem_key(line):
    """A failing line of the layout check -> a key that does not move when the change moves lines or shortens the text:
    shot | frame | kind (source line numbers as #, a row's number as #, the quoted text left out)."""
    p = [x.strip() for x in line.split(" | ")]
    if len(p) >= 5:
        shot, what, kind = p[0], p[3], p[4].split(":", 1)[0].strip()
    else:
        shot, what, kind = p[0], " | ".join(p[1:]), ""
    what = re.sub(r'\s*".*$', "", what)
    what = re.sub(r":\d+", ":#", what)
    what = re.sub(r"\.\d+", ".#", what)
    return "%s | %s | %s" % (shot, what, kind)


def parse_layout(text):
    """One layout-check output -> {result, shots, problems: {key: line}, stale: [lines], words: {shot: [n, budget,
    kind]}, errors: [lines]}. A run without its GAUNTLET line raises MeasureError."""
    out = {"result": None, "shots": 0, "problems": {}, "stale": [], "words": {}, "errors": []}
    for raw in text.replace("\r\n", "\n").split("\n"):
        line = raw.rstrip()
        m = _GAUNTLET.search(line)
        if m:
            out["result"], out["shots"] = m.group(1), int(m.group(2))
            continue
        m = _WORDS.match(line)
        if m:
            out["words"][m.group(1)] = [int(m.group(2)), int(m.group(3)), m.group(4)]
            continue
        m = _RESULT.match(line)
        if m and out["result"] is None:
            out["result"] = _RESULT_WORD[m.group(1)]
            continue
        if line.startswith("layout-check: "):
            if re.search(r"Lua error in the fake game|broken run|could not run|the checker itself failed", line):
                out["errors"].append(line[14:][:300])
            continue
        if " | " not in line or line.startswith(("note:", "WORDS")):
            continue
        if ":fit_known | " in line and "now fits" in line:
            out["stale"].append(line[:300])  # a known language problem that now fits: better, never a new problem
            continue
        if "[known: " in line or "[allowed: " in line:
            continue
        out["problems"][problem_key(line)] = line[:300]
    if out["result"] is None:
        raise MeasureError("the layout check gave no result line: " + text.strip()[-300:])
    return out


def parse_i18n(text):
    m = re.search(r"i18n check: \d+ languages, (\d+) keys, (\d+) failures", text)
    if not m:
        raise MeasureError("the i18n check gave no summary line: " + text.strip()[-300:])
    fails = [l[5:].strip()[:200] for l in text.splitlines() if l.startswith("FAIL ")]
    return {"keys": int(m.group(1)), "failures": int(m.group(2)), "fail_lines": fails[:5]}


def parse_texts(text):
    """scorer/words.lua's report -> {"shots": {shot: n}, "texts": {shot: [[file, line, words, text]]}}."""
    shots, texts, broken, done = {}, {}, [], False
    for raw in text.replace("\r\n", "\n").split("\n"):
        f = raw.split("\t")
        if f[0] == "SHOT" and len(f) >= 3:
            shots[f[1]] = int(f[2])
        elif f[0] == "TEXT" and len(f) >= 6:
            texts.setdefault(f[1], []).append([f[2], int(f[3]), int(f[4]), f[5]])
        elif f[0] in ("BROKEN", "ERR") and len(f) >= 2:
            broken.append(f[1][:300])
        elif f[0] == "DONE":
            done = True
    if not done:
        raise MeasureError("words.lua did not finish: " + text.strip()[-300:])
    if not shots:
        raise MeasureError("words.lua took no shot: " + "; ".join(broken[:3]))
    return {"shots": shots, "texts": texts, "broken": broken[:5]}


def by_file(texts):
    """{file name: {"words": n, "shots": k, "texts": {(line, text): [words, shots]}}}."""
    out = {}
    for shot, rows in texts.items():
        seen = set()
        for name, line, n, text in rows:
            f = out.setdefault(name, {"words": 0, "shots": 0, "texts": {}})
            f["words"] += n
            if name not in seen:
                seen.add(name)
                f["shots"] += 1
            t = f["texts"].setdefault((line, text), [n, 0])
            t[1] += 1
    return out


# ---------------------------------------------------------------------------- running

def _run(tree, cmd, what, timeout_s=TIMEOUT_S, allowed=(0, 1)):
    res = measure._run_low([measure.LUA] + list(cmd), tree, measure._env({}), timeout_s)
    measure._check_exit(what, res, allowed)
    return res


def _text_of(res):
    """The output of a measure._run_low result (stdout and stderr together)."""
    return res.get("out", "") if isinstance(res, dict) else str(res)


def quick(tree):
    return parse_layout(_text_of(_run(tree, QUICK, "layout-check --quick --words")))


def i18n(tree):
    return parse_i18n(_text_of(_run(tree, ["tools/i18n/i18n.lua", "check", "--lenient"], "i18n check", 300)))


def attribution(tree):
    out = measure._out_path(tree, "words-texts")
    _run(tree, [TOOL, "--config", "1920x1080@1", "--out", out], "words.lua", allowed=(0,))
    return parse_texts(measure._read("words.lua", out))


def measure_tree(tree, targets=None):
    """One measurement of a tree: the quick layout check with its words, the lenient i18n check and words.lua's texts.
    targets: the goal's files (a base run): their hot spots go into the result for the coding agent's page."""
    with ThreadPoolExecutor(max_workers=2) as pool:
        q = pool.submit(quick, tree)
        a = pool.submit(attribution, tree)
        lay, att = q.result(), a.result()
    got = summarize(lay)
    got["i18n"] = i18n(tree)
    got["texts"] = att["texts"]
    got["text_broken"] = att["broken"]
    if targets:
        got["hot"] = hot_spots(got, targets)
    return got


def summarize(lay):
    words = lay["words"]
    if lay["result"] == "error" or lay["errors"]:
        raise MeasureError("the layout check could not run: " + "; ".join(lay["errors"][:3]))
    if not words:
        raise MeasureError("the layout check printed no WORDS line")
    return {"words_total": sum(v[0] for v in words.values()), "screens": len(words),
            "screens_over_budget": sum(1 for v in words.values() if v[0] > v[1]),
            "over": sorted(s for s, v in words.items() if v[0] > v[1]),
            "shots": {s: v[0] for s, v in words.items()}, "budgets": {s: [v[1], v[2]] for s, v in words.items()},
            "problems": lay["problems"], "stale": lay["stale"], "result": lay["result"]}


def layout_part(tree, part):
    """One part of the whole layout check (the suite stage) -> {problems, stale, errors, result, shots}."""
    got = {"problems": {}, "stale": [], "errors": [], "result": "pass", "shots": 0}
    for cmd in PARTS[part]:
        lay = parse_layout(_text_of(_run(tree, cmd, "layout-check %s" % part)))
        got["problems"].update(lay["problems"])
        got["stale"] += lay["stale"]
        got["errors"] += lay["errors"]
        got["shots"] += lay["shots"]
        if lay["result"] == "error":
            got["result"] = "error"
        elif lay["result"] == "fail" and got["result"] == "pass":
            got["result"] = "fail"
    return got


def compare_part(base, variant):
    """None when the change's part has no problem the untouched part lacks, else why (a string). base None or an error
    on the untouched tree: "broken: ..." (no verdict)."""
    if base is None or base.get("result") == "error" or base.get("errors"):
        return "broken: the untouched part did not run (%s)" % "; ".join((base or {}).get("errors", [])[:2])
    if variant is None:
        return "the part did not finish"
    if variant.get("result") == "error" or variant.get("errors"):
        return "the layout check could not run on the change: %s" % "; ".join(variant.get("errors", [])[:2])
    new = sorted(set(variant["problems"]) - set(base["problems"]))
    if new:
        return "new layout problem: %s" % variant["problems"][new[0]][:240]
    return None


# ---------------------------------------------------------------------------- the language files

def lua_quote(s):
    """tools/i18n/i18n.lua's quote()."""
    def one(c):
        if c == "\n":
            return "\\n"
        if c == "\t":
            return "\\t"
        if c == '"':
            return '\\"'
        if c == "\\":
            return "\\\\"
        if ord(c) < 32 or ord(c) == 127:
            return "\\%03d" % ord(c)
        return c
    return '"' + "".join(one(c) for c in s) + '"'


def lua_unquote(lit):
    """A Lua double-quoted string literal (as i18n.lua keys prints it) -> its text."""
    if len(lit) < 2 or lit[0] != '"' or lit[-1] != '"':
        raise ValueError("not a quoted string: %r" % lit[:60])
    body, out, i = lit[1:-1], [], 0
    simple = {"n": "\n", "t": "\t", '"': '"', "\\": "\\", "'": "'", "r": "\r", "a": "\a", "b": "\b", "f": "\f",
              "v": "\v"}
    raw = body.encode("utf-8", "surrogateescape")
    b = bytearray()
    while i < len(raw):
        c = raw[i:i + 1]
        if c == b"\\" and i + 1 < len(raw):
            nxt = chr(raw[i + 1])
            if nxt.isdigit():
                j = i + 1
                while j < len(raw) and j < i + 4 and chr(raw[j]).isdigit():
                    j += 1
                b.append(int(raw[i + 1:j]))
                i = j
                continue
            b += simple.get(nxt, nxt).encode("utf-8")
            i += 2
            continue
        b += c
        i += 1
    return b.decode("utf-8", "surrogateescape")


def code_keys(tree):
    """Every translation key the tree's code uses (tools/i18n/i18n.lua keys)."""
    res = _run(tree, ["tools/i18n/i18n.lua", "keys"], "i18n keys", 300, (0,))
    keys = set()
    for line in _text_of(res).splitlines():
        f = line.split("\t")
        if len(f) >= 3 and f[2].startswith('"'):
            keys.add(lua_unquote(f[2]))
    if not keys:
        raise MeasureError("i18n keys listed no key")
    return keys


def add_untranslated(path, keys):
    """Adds "-- L[key] = key" for each key the file lacks, above its retired part (or its last "end"). -> count added."""
    with open(path, "rb") as fh:
        text = fh.read().decode("utf-8", "surrogateescape")
    have = set()
    for m in re.finditer(r'^\s*(?:-- )?L\[("(?:\\.|[^"\\])*")\]', text, re.M):
        try:
            have.add(lua_unquote(m.group(1)))
        except ValueError:
            pass
    new = [k for k in sorted(keys) if k not in have]
    if not new:
        return 0
    nl = "\r\n" if "\r\n" in text else "\n"
    block = nl + "-- (garage, goal ui-simple) shortened English, not translated yet" + nl + "".join(
        "-- L[%s] = %s%s" % (lua_quote(k), lua_quote(k), nl) for k in new)
    m = re.search(r"^\s*-- No longer in the code", text, re.M)
    if m:
        at = m.start()
    else:
        at = text.rstrip().rfind("end")
        if at < 0:
            raise MeasureError("%s has no closing end" % path)
    text = text[:at].rstrip("\r\n") + nl + block + nl + text[at:]
    with open(path, "wb") as fh:
        fh.write(text.encode("utf-8", "surrogateescape"))
    return len(new)


def sync_new_keys(base_tree, variant_tree):
    """The keys the change brings (in the variant's code, not the untouched tree's) go into the variant's nine language
    files as untranslated lines. -> the new keys."""
    new = sorted(code_keys(variant_tree) - code_keys(base_tree))
    if new:
        for loc in LOCALES:
            path = os.path.join(variant_tree, "Wuber", "Locales", loc + ".lua")
            if os.path.exists(path):
                add_untranslated(path, new)
    return new


# ---------------------------------------------------------------------------- the text rule

_PLACE = re.compile(r"%\d*\$?[-+ #0]*\d*(?:\.\d+)?[sdifgxXcq%]|\{\w+\}|\|c[0-9a-fA-F]{8}|\|r|\|T[^|]*\|t|\|n|\\n|\n")


def count_words(text):
    """Words as the word rule counts them, near enough for the rule on texts: tokens with a letter or digit."""
    plain = re.sub(r"\|c[0-9a-fA-F]{8}|\|r|\|T[^|]*\|t", " ", text).replace("|n", " ")
    return sum(1 for t in plain.split() if re.search(r"[^\W_]", t, re.U))


def text_rule(old_text, new_text):
    """None, or why the change's player texts break the goal's rule: a text may only get shorter or go. Each new text
    must stand in for a text that went (no more new texts than gone ones), the new texts together have fewer words and
    fewer characters than the gone ones, and they keep no place, colour code, picture or line break the gone ones lack."""
    from . import rules
    old_keys, old_sent = rules._player_texts(rules._tokens(old_text))
    new_keys, new_sent = rules._player_texts(rules._tokens(new_text))
    old_all, new_all = old_keys | old_sent, new_keys | new_sent
    fresh = sorted(new_all - old_all)
    gone = sorted(old_all - new_all)
    if not fresh:
        return None
    if len(fresh) > len(gone):
        return "a new player text that replaces none: %r" % fresh[0][:80]
    fw, gw = sum(count_words(t) for t in fresh), sum(count_words(t) for t in gone)
    if fw >= gw and sum(len(t) for t in fresh) >= sum(len(t) for t in gone):
        return "the new texts are not shorter: %r" % fresh[0][:80]
    if fw > gw:
        return "the new texts have more words (%d) than the ones they replace (%d)" % (fw, gw)
    have = collections.Counter(p for t in gone for p in _PLACE.findall(t))
    want = collections.Counter(p for t in fresh for p in _PLACE.findall(t))
    extra = want - have
    if extra:
        return "a new text brings a place or code the old ones lack: %s" % ", ".join(sorted(extra))[:80]
    return None


# ---------------------------------------------------------------------------- deciding

def verdict(goal, base, now):
    rule = goal.get("keep_if") or {}
    need = int(rule.get("words_lower_by", 1))
    gone = sorted(set(base["shots"]) - set(now["shots"]))
    if gone:
        return {"keep": False, "why": "a screen of the tour is gone: %s" % ", ".join(gone[:3])}
    new = sorted(set(now["problems"]) - set(base["problems"]))
    if new:
        return {"keep": False, "why": "new layout problem: %s" % now["problems"][new[0]][:240]}
    newly_over = sorted(set(now.get("over", [])) - set(base.get("over", [])))
    if newly_over or now["screens_over_budget"] > base["screens_over_budget"]:
        return {"keep": False, "why": "a screen is newly over its word budget: %s" % ", ".join(newly_over[:3])}
    bi, ni = base.get("i18n") or {}, now.get("i18n") or {}
    if ni.get("failures", 0) > bi.get("failures", 0):
        return {"keep": False, "why": "the language check fails: %s" % "; ".join(ni.get("fail_lines", [])[:2])}
    rose = sorted((s for s in now["shots"] if now["shots"][s] > base["shots"].get(s, 0)),
                  key=lambda s: base["shots"].get(s, 0) - now["shots"][s])
    if rose:
        s = rose[0]
        return {"keep": False, "why": "%s shows more words (%d -> %d)" % (s, base["shots"].get(s, 0), now["shots"][s])}
    saved = base["words_total"] - now["words_total"]
    fewer = sum(1 for s in now["shots"] if now["shots"][s] < base["shots"].get(s, 0))
    if saved < need:
        return {"keep": False, "why": "words %d -> %d: not %d fewer" % (base["words_total"], now["words_total"], need)}
    why = "words %d -> %d (-%d on %d screens)" % (base["words_total"], now["words_total"], saved, fewer)
    if now["screens_over_budget"] < base["screens_over_budget"]:
        why += "; over budget %d -> %d" % (base["screens_over_budget"], now["screens_over_budget"])
    return {"keep": True, "why": why}


def changed_shots(base, now, limit=CHANGED_SHOTS):
    """The proposal's before/after: for the shots whose words changed, the texts that showed before and after."""
    out = []
    shots = sorted((s for s in now["shots"] if now["shots"][s] != base["shots"].get(s)),
                   key=lambda s: (now["shots"][s] - base["shots"].get(s, 0), s))
    bt, nt = base.get("texts") or {}, now.get("texts") or {}
    for s in shots[:limit]:
        # words.lua takes one size (1920x1080 at 1): its shots are named as the layout check's
        before = [r[3] for r in bt.get(s, [])]
        after = [r[3] for r in nt.get(s, [])]
        b, a = collections.Counter(before), collections.Counter(after)
        out.append({"shot": s, "words": [base["shots"].get(s, 0), now["shots"][s]],
                    "before_only": sorted((b - a).elements())[:12], "after_only": sorted((a - b).elements())[:12]})
    return out


def judge(goal, base, variant):
    """base, variant: measure_tree() results (the untouched tree measured in the same job, and the change)."""
    v = verdict(goal, base, variant)
    scores = {k: {"untouched": base[k] if k != "layout_problems" else len(base["problems"]),
                  "variant": variant[k] if k != "layout_problems" else len(variant["problems"])} for k in SCORES}
    got = {"keep": v["keep"], "why": v["why"], "scores": scores}
    if v["keep"]:
        got["proposal"] = changed_shots(base, variant)
    return got


# ---------------------------------------------------------------------------- the coding agent's page

def _basename(path):
    return path.replace("\\", "/").rsplit("/", 1)[-1]


def hot_spots(base, targets):
    """{target path: lines}: the words the file draws on the tour (one size), its wordiest texts and the over-budget
    screens it draws on."""
    files = by_file(base.get("texts") or {})
    names = collections.Counter(_basename(t) for t in targets)
    over = set(base.get("over") or [])
    out = {}
    for target in targets:
        name = target if target in files else _basename(target)
        f = files.get(name)
        lines = []
        if not f:
            out[target] = lines
            continue
        same = " (one of %d files called %s: the tag names only the file)" % (names[name], name) if name != target and names[name] > 1 else ""
        lines.append("- this file's texts show %d words over %d of the tour's %d screens%s" % (
            f["words"], f["shots"], base.get("screens", 0), same))
        on_over = sorted({s for s, rows in (base.get("texts") or {}).items() if s in over and any(r[0] == name for r in rows)})
        if on_over:
            lines.append("- screens over their word budget that show this file's texts: %s" % ", ".join(
                "%s (%d, budget %d)" % (s, base["shots"][s], base["budgets"][s][0]) for s in on_over[:8]))
        top = sorted(f["texts"].items(), key=lambda kv: (-kv[1][0] * kv[1][1], kv[0]))[:TOP_TEXTS]
        for (line, text), (n, k) in top:
            lines.append("- line %d: %d words, shown %d times on the tour: %s" % (line, n, k, text[:100]))
        out[target] = lines
    return out


def hot_lines(hot, source=None):
    return list(hot or [])


def summary_lines(base):
    lines = ["- %d words over %d screens (folded and unfolded views); %d screens over their budget" % (
        base["words_total"], base["screens"], base["screens_over_budget"])]
    worst = sorted(base["shots"].items(), key=lambda kv: (-(kv[1] - base["budgets"][kv[0]][0]), kv[0]))[:6]
    lines.append("- furthest over budget: " + ", ".join("%s %d of %d (%s)" % (
        s, n, base["budgets"][s][0], base["budgets"][s][1]) for s, n in worst))
    return lines


# ---------------------------------------------------------------------------- the files list (by hand)

def files_table(tree, wuber_dir="Wuber"):
    """[(path, words, screens)] of every file that shows words on the tour (one size), wordiest first. A file name
    that is not unique names all its paths."""
    att = attribution(tree)
    files = by_file(att["texts"])
    paths = collections.defaultdict(list)
    for d, _, names in os.walk(os.path.join(tree, wuber_dir)):
        for n in names:
            if n.endswith(".lua"):
                paths[n].append(os.path.relpath(os.path.join(d, n), tree).replace("\\", "/"))
    rows = []
    for name, f in files.items():
        rows.append((name if "/" in name else " or ".join(sorted(paths.get(name) or [name])), f["words"], f["shots"]))
    return sorted(rows, key=lambda r: (-r[1], r[0]))


if __name__ == "__main__":
    import json
    import sys
    tree = sys.argv[1] if len(sys.argv) > 1 else "."
    for path, n, k in files_table(tree):
        print("%6d words  %4d screens  %s" % (n, k, path))
    if "--json" in sys.argv:
        print(json.dumps(summarize(quick(tree)), sort_keys=True)[:2000])
