"""The steps the scoring workflow runs. Each writes one JSON file into out/; score() joins them.

  python -m scorer.ci trees                      build work/base and work/variant from the pinned checkout in wuber/
  python -m scorer.ci cheap                      rules, parse, check.lua, the file's own tests
  python -m scorer.ci measure base|variant       two measurements and one 30-minute run
  python -m scorer.ci numbers                    do the numbers beat variant/base.json (the cached measurement)?
  python -m scorer.ci suite GROUP GROUPS         the whole suite's parts for one runner, both trees
  python -m scorer.ci layout PART                (a visible goal's suite stage) one part of the whole layout check, both trees
  python -m scorer.ci score                      out/score.json

The branch says what a run does: base/<name> measures the untouched tree; variant/<id> checks and measures one
change; suite/<id> runs the whole suite for a change whose numbers won.

A visible goal whose "tests_to_update" block is on (scorer/moved.py): a test that fails only on the change because it
checks a text the change removed does not reject it. cheap and suite name such tests ("tests_to_update" in cheap.json,
"to_update" in suite-N.json), score() puts them into score.json and the driver lists them in the proposal. Any other
failing test rejects as before.
"""
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

from . import calls, desync, measure, moved, rules, words

OUT = "out"
PARTS_PER_GROUP = 2
PART_TIMEOUT_S = 2100


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def save(name, data):
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, name), "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, sort_keys=True)
    print(json.dumps(data, sort_keys=True)[:4000])


def goal_and_meta():
    goals = load_json("goals.json")
    meta = load_json("variant/meta.json")
    goal = next(g for g in goals["goals"] if g["id"] == meta["goal"])
    entry = next((f for f in goal.get("files", []) if f["path"] == meta["file"]), None)
    if entry is None:
        raise SystemExit("not a file of this goal: %r" % meta["file"])
    return goal, meta, entry


def read_text(path):
    with open(path, "rb") as fh:
        return fh.read().decode("utf-8", "surrogateescape")


def trees():
    _, meta, _ = goal_and_meta()
    rel = meta["file"]
    for name in ("base", "variant"):
        tree = os.path.join("work", name)
        shutil.copytree("wuber", tree, ignore=shutil.ignore_patterns(".git"), symlinks=True)
        winner = os.path.join("winners", rel)
        if os.path.exists(winner):
            shutil.copyfile(winner, os.path.join(tree, rel))
    if os.path.exists(os.path.join("variant", rel)):  # a base/ run has no change
        shutil.copyfile(os.path.join("variant", rel), os.path.join("work", "variant", rel))
        goal = goal_and_meta()[0]
        if uses_words(goal):
            # a shortened English text is a new key: the nine language files get it untranslated (shown in English
            # until Wuber's own translation step), as tools/i18n/i18n.lua sync would write it
            new = words.sync_new_keys(os.path.join("work", "base"), os.path.join("work", "variant"))
            print("new English keys, added untranslated to the language files: %d" % len(new))


def run(cmd, tree, timeout_s=900, extra=None):
    env = measure._env(extra or {})
    try:
        p = subprocess.run(cmd, cwd=tree, env=env, timeout=timeout_s, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except subprocess.TimeoutExpired:
        return 124, "timed out"
    return p.returncode, p.stdout.decode("utf-8", "replace")


def test_reader(tree=None):
    """read(path) for scorer/moved.py: a test file of the untouched tree (tests/...lua), or None."""
    tree = tree or os.path.join("work", "base")

    def read(path):
        parts = path.replace("\\", "/").split("/")
        full = os.path.join(tree, *parts)
        if parts[0] != "tests" or ".." in parts or not os.path.isfile(full):
            return None
        return read_text(full)
    return read


def failure_lines(out, limit=12):
    """[{"test", "line"}] from a run's "FAIL  name" lines and the indented error lines under them."""
    lines = out.replace("\r\n", "\n").split("\n")
    found = []
    for i, line in enumerate(lines):
        if line.startswith("FAIL  "):
            err = []
            for nxt in lines[i + 1:i + 5]:
                if not nxt.startswith("      "):
                    break
                err.append(nxt.strip())
            found.append({"test": line[6:].strip(), "line": " | ".join(err)[:400]})
    return found[:limit]


def cheap():
    goal, meta, entry = goal_and_meta()
    rel = meta["file"]

    def result(ok, why, failures=None, to_update=None):
        got = {"ok": ok, "why": why}
        if failures:
            got["failures"] = failures
        if to_update:
            got["tests_to_update"] = to_update
        save("cheap.json", got)
        output("ok", "true" if ok else "false")

    old = read_text(os.path.join("work", "base", rel))
    new = read_text(os.path.join("work", "variant", rel))
    try:
        limits = goal["diff_rules"]
        if meta.get("retest"):  # a kept file moved onto a new release may hold several kept changes
            limits = dict(limits, max_added_lines_net_per_try=limits["max_added_lines_net_per_file_per_run"])
        rules.check_rules(old, new, int(meta.get("added_so_far", 0)), limits)
        if uses_words(goal):
            why = words.text_rule(old, new)
            if why:
                raise rules.Refused(why)
    except rules.Refused as e:
        return result(False, "rules: %s" % e)
    variant = os.path.join("work", "variant")
    code, out = run([measure.LUA, "-e", "assert(loadfile(os.getenv('GATE_PARSE')))"], variant, 60, {"GATE_PARSE": rel})
    if code:
        return result(False, "the file does not parse: " + out.strip()[-300:])
    code, out = run([measure.LUA, "tools/check.lua"], variant, 300)
    if code:
        return result(False, "check.lua failed: " + out.strip()[-600:])
    counts, fails = {}, {}
    files = entry["own_tests"]["value"]
    gate = (goal.get("gate_tests") or {}).get("value")
    if gate:  # (a visible goal) the button and probe gates and the language tests, beside the file's own tests
        files = ",".join(dict.fromkeys(files.split(",") + gate.split(",")))
    for name in ("base", "variant"):
        code, out = run([measure.LUA, "tests/run.lua", "--files=" + files], os.path.join("work", name), 1500 if gate else 600)
        counts[name] = rules._counts(out)
        fails[name] = failure_lines(out, 50)
        if name == "base" and (code or not counts[name] or not counts[name]["passed"]):
            raise SystemExit("the file's own tests do not pass on the untouched tree: " + out.strip()[-600:])
    if counts["variant"] != counts["base"]:
        known = {f["test"] for f in fails["base"]}
        broke = [f for f in fails["variant"] if f["test"] not in known]
        why = "own tests differ: %s, untouched %s" % (counts["variant"], counts["base"])
        if moved.on(goal, "cheap"):
            update, real = moved.for_goal(goal, old, new, broke, test_reader())
            verdict = cheap_verdict(counts["base"], counts["variant"], update, real, moved.most(goal))
            if verdict is None:
                return result(True, "rules, check.lua and %d own tests pass; %s" % (
                    counts["variant"]["passed"], moved.count_words(len(update))), to_update=update)
            listed = {u["test"] for u in update}
            broke = real + [f for f in broke if f["test"] in listed]  # the real failures first
            why += verdict
        return result(False, why, broke[:12])
    result(True, "rules, check.lua and %d own tests pass" % counts["base"]["passed"])


def cheap_verdict(base, variant, update, real, most):
    """The cheap step's test counts differ and the goal lists tests to update. -> None when every test that fails only
    on the change is a test to update (and the counts differ by exactly those), else what to add to the reject's why."""
    if real or not update:
        return ""
    if not moved.counts_fit(base, variant, len(update)):
        return " (not only the %d tests that check the old text)" % len(update)
    if len(update) > most:
        return " (%s, at most %d)" % (moved.count_words(len(update)), most)
    return None


def uses_calls(goal):
    """Goal 2 is scored by scorer/calls.py; the memory goal by scorer/measure.py."""
    return goal.get("scorer") == "calls"


def uses_desync(goal):
    """Goal 3 is scored by scorer/desync.py (whole rides with faults on the addon-message path)."""
    return goal.get("scorer") == "desync"


def uses_words(goal):
    """Goal 5 is scored by scorer/words.py (the words on every screen of the Lab's photo tour)."""
    return goal.get("scorer") == "words"


def visible(goal):
    """A visible goal changes what players see on purpose: its suite stage compares test counts, not the transcript,
    and runs the whole layout check."""
    return goal.get("kind") == "visible"


def measure_tree(name):
    tree = os.path.join("work", name)
    goal, meta, _ = goal_and_meta()
    if uses_words(goal):
        if name == "base":
            # a base run also says, for every file of the goal, which words it shows (for the coding agent's page)
            save("measure-base.json", words.measure_tree(tree, [f["path"] for f in goal.get("files", [])]))
            return
        # the untouched tree is measured again beside the change (the same runner)
        with ThreadPoolExecutor(max_workers=2) as pool:
            here = pool.submit(words.measure_tree, os.path.join("work", "base"))
            mine = pool.submit(words.measure_tree, tree)
            save("measure-base-here.json", here.result())
            save("measure-%s.json" % name, mine.result())
        return
    if uses_desync(goal):
        if name == "base":
            # a base run also says, for every file of the goal, what it handles and how many bad endings it touches
            got = desync.measure_tree(tree)
            got["hot"] = desync.hot_spots(got, [f["path"] for f in goal.get("files", [])])
            save("measure-base.json", got)
            return
        # the untouched tree is played again in this job, beside the change (same runner, same sessions)
        save("measure-base-here.json", desync.measure_tree(os.path.join("work", "base")))
        save("measure-%s.json" % name, desync.measure_tree(tree))
        return
    if uses_calls(goal):
        if name == "base":
            # a base run also finds the busiest functions of every file of the goal, for the coding agent's prompt
            save("measure-base.json", calls.measure_tree(tree, [f["path"] for f in goal.get("files", [])]))
            return
        # The counts repeat exactly on one machine, but differ a little between machines (or hours): the untouched
        # tree is counted again here, side by side with the change, and the change is judged against that.
        with ThreadPoolExecutor(max_workers=2) as pool:
            here = pool.submit(calls.measure_tree, os.path.join("work", "base"))
            mine = pool.submit(calls.measure_tree, tree)
            save("measure-base-here.json", here.result())
            save("measure-%s.json" % name, mine.result())
        return
    runs = [measure.measure(tree, 4), measure.measure(tree, 4)]
    save("measure-%s.json" % name, {"runs": runs, "long": measure.confirm_extra(tree)})


def judge(goal, base, variant):
    """Keep only if the first measurement wins, no guard is worse, and the second one agrees."""
    summary = measure.summarize(base["runs"])
    best = dict(summary["best"], **base["long"])
    first, second = variant["runs"][0], variant["runs"][1]
    verdict = measure.verdict(goal, best, dict(first, **variant["long"]), summary["wobble"])
    if verdict["keep"]:
        again = measure.agrees(goal, first, second, summary["wobble"])
        if not again["keep"]:
            verdict = again
    scores = {s: {"untouched": best[s], "variant": first[s]} for s in measure.SCORES}
    return {"keep": verdict["keep"], "why": verdict["why"], "scores": scores}


def numbers():
    goal, _, _ = goal_and_meta()
    base = load_json("variant/base.json")
    judge_ = judge
    if uses_calls(goal) or uses_desync(goal) or uses_words(goal):
        judge_ = desync.judge if uses_desync(goal) else words.judge if uses_words(goal) else calls.judge
        here = os.path.join(OUT, "measure-base-here.json")
        if os.path.exists(here):
            base = load_json(here)
        elif uses_desync(goal) or uses_words(goal):
            raise SystemExit("no measurement of the untouched tree in this job")
    got = judge_(goal, base, load_json(os.path.join(OUT, "measure-variant.json")))
    save("numbers.json", got)


def part_result(tree, k, total):
    try:
        with open(os.path.join(tree, "tests", "out", "results.%d-of-%d.txt" % (k, total)), "rb") as fh:
            lines = fh.read().split(b"\n")
    except OSError:
        return None
    end, failed = None, []
    for line in lines:
        p = line.rstrip(b"\r").split(b"\t")
        if p[0] == b"T" and len(p) >= 6 and p[2] == b"0":
            failed.append(p[5].decode("utf-8", "replace"))
        elif p[0] == b"E" and len(p) >= 4:
            end = p
    if end is None:
        return None
    return {"passed": int(end[2]), "failed": int(end[3]), "failed_names": sorted(failed)}


def part_errors(tree, k, total):
    """{test name: its error} of the part's failed tests (the results file's T lines)."""
    try:
        with open(os.path.join(tree, "tests", "out", "results.%d-of-%d.txt" % (k, total)), "rb") as fh:
            lines = fh.read().split(b"\n")
    except OSError:
        return {}
    out = {}
    for line in lines:
        p = line.rstrip(b"\r").split(b"\t")
        if p[0] == b"T" and len(p) >= 6 and p[2] == b"0":
            err = p[6].decode("utf-8", "replace") if len(p) > 6 else ""
            out[p[5].decode("utf-8", "replace")] = err.replace("\\n", " | ").replace("\\t", " ")[:400]
    return out


def chance_split(base1, variant1, base2, variant2):
    """Failed test names of two runs of one part on both trees -> (tests the change breaks: failed on it both times and
    on the untouched tree neither time, tests that failed by chance)."""
    real = (set(variant1) & set(variant2)) - set(base1) - set(base2)
    return sorted(real), sorted((set(base1) | set(base2) | set(variant1) | set(variant2)) - real)


def transcript_diffs(base, variant, base_again=None, limit=8):
    """[{"test", "line"}]: the transcript records (one per test) that differ, with their first differing line.
    Records that differ between two untouched runs are left out."""
    a = rules._records(base or b"")
    unstable = set()
    if base_again:
        second = dict(rules._records(base_again))
        unstable = {name for name, rec in a if second.get(name) != rec}
    mine = dict(rules._records(variant or b""))
    out = []
    for name, rec in a:
        if name in unstable or mine.get(name) == rec:
            continue
        old = rec.decode("utf-8", "replace").split("\n")
        new = (mine.get(name) or b"").decode("utf-8", "replace").split("\n")
        line = "(the test left no record)" if name not in mine else ""
        for i in range(max(len(old), len(new))):
            o = old[i] if i < len(old) else "(nothing)"
            n = new[i] if i < len(new) else "(nothing)"
            if o != n and not line:
                p = 0
                while p < min(len(o), len(n)) and o[p] == n[p]:
                    p += 1
                at = max(0, p - 60)
                line = "line %d: players saw %r where the untouched tree shows %r" % (
                    i + 1, ("..." if at else "") + n[at:p + 90], ("..." if at else "") + o[at:p + 90])
        out.append({"test": name, "line": line})
        if len(out) >= limit:
            break
    return out


def transcript(tree, k, total):
    try:
        with open(os.path.join(tree, "tests", "out", "transcript.%d-of-%d.txt" % (k, total)), "rb") as fh:
            return fh.read()
    except OSError:
        return None


def compare_part(base, variant, base_again=None, look=True):
    """None when the variant's part equals the untouched part, else why not.
    base, variant, base_again: (result, transcript bytes). Records that differ between two untouched runs are ignored.
    look False (a visible goal): only the test counts are compared, not what players see."""
    if base[0] is None or (look and base[1] is None):
        return "broken: the untouched part did not finish"
    if variant[0] is None or (look and variant[1] is None):
        return "the part did not finish"
    if variant[0] != base[0]:
        return "%d passed, %d failed; untouched %d passed, %d failed" % (
            variant[0]["passed"], variant[0]["failed"], base[0]["passed"], base[0]["failed"])
    if not look or variant[1] == base[1]:
        return None
    if base_again is None or base_again[1] is None:
        return "what players see differs"
    a, b, v = (rules._records(x) for x in (base[1], base_again[1], variant[1]))
    second = dict(b)
    unstable = {name for name, rec in a if second.get(name) != rec}
    if len(unstable) * 100 > len(a):
        return "broken: %d of %d records change between two untouched runs" % (len(unstable), len(a))
    if [r for r in a if r[0] not in unstable] != [r for r in v if r[0] not in unstable]:
        return "what players see differs"
    return None


def part_update(goal, texts, real, errors, base, variant, read=None):
    """A suite part's counts differ. real: the tests that fail on the change in both runs and untouched in neither;
    errors: {test: its failure line} on the change; base, variant: the part's results of the second run.
    -> the part's tests to update when every one of them only checks a text the change removed and no test went
    missing, else None (the part rejects as before)."""
    if not real or base is None or variant is None:
        return None
    if base["passed"] + base["failed"] != variant["passed"] + variant["failed"]:
        return None
    update, broke = moved.split([{"test": n, "line": errors.get(n, "")} for n in real], texts, read,
                                moved.exact_paths(goal), moved.ratchets(goal))
    return None if broke else update


def suite(group, groups):
    goal, meta, _ = goal_and_meta()
    look = not visible(goal)
    texts = None
    if moved.on(goal, "suite"):  # (a visible goal) tests that only check a text the change removed are listed
        rel = meta["file"]
        texts = moved.change_texts(read_text(os.path.join("work", "base", rel)),
                                   read_text(os.path.join("work", "variant", rel)))
    total = groups * PARTS_PER_GROUP
    parts = [group + i * groups for i in range(PARTS_PER_GROUP)]

    def one(job):
        name, k = job
        tree = os.path.join("work", name)
        os.makedirs(os.path.join(tree, "tests", "out"), exist_ok=True)
        run([measure.LUA, "tests/run.lua", "--record-transcript", "--shard", "%d/%d" % (k, total)], tree, PART_TIMEOUT_S)

    def read(name, k):
        tree = os.path.join("work", name)
        return part_result(tree, k, total), transcript(tree, k, total)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(one, [(n, k) for n in ("base", "variant") for k in parts]))
    def errors(name, k):
        return part_errors(os.path.join("work", name), k, total)

    def by_chance(k, base, variant):
        """The part's test counts differ. Some tests fail now and then (one reads the machine's git state), on either
        tree: both trees run the part again, and only a test that fails on the change both times and on the untouched
        tree neither time counts. -> (why or None, the tests that failed by chance)."""
        eb1, ev1 = errors("base", k), errors("variant", k)
        one(("base", k))
        one(("variant", k))
        base2, variant2 = read("base", k), read("variant", k)
        if base2[0] is None or variant2[0] is None:
            return compare_part(base, variant, look=look), []
        real, chance = chance_split(eb1, ev1, errors("base", k), errors("variant", k))
        if real:
            reals[k] = (real, chance, base2[0], variant2[0])
            return compare_part(base2, variant2, look=look) or compare_part(base, variant, look=look), []
        if not look:
            return None, chance

        def same(b, v):
            keep = lambda data: [r for r in rules._records(data) if r[0] not in chance]
            return b[1] is not None and v[1] is not None and keep(b[1]) == keep(v[1])

        if same(base, variant) or same(base2, variant2):
            return None, chance
        return "what players see differs", chance

    results, failures, chance, reals, updates = {}, {}, {}, {}, {}
    for k in parts:
        base, variant = read("base", k), read("variant", k)
        why = compare_part(base, variant, look=look)
        again = None
        if why == "what players see differs":
            one(("base", k))
            again = read("base", k)
            why = compare_part(base, variant, again)
        elif why and not why.startswith("broken:") and why != "the part did not finish":
            why, flaky = by_chance(k, base, variant)
            if why and texts is not None and k in reals:
                real, flaky, base2, variant2 = reals[k]
                listed = part_update(goal, texts, real, errors("variant", k), base2, variant2, test_reader())
                if listed is None:
                    flaky = []
                else:
                    why, updates[str(k)] = None, listed
            if flaky:
                chance[str(k)] = flaky
        results[str(k)] = why
        if why and not why.startswith("broken:"):
            known = part_errors(os.path.join("work", "base"), k, total)
            mine = part_errors(os.path.join("work", "variant"), k, total)
            found = [{"test": n, "line": e} for n, e in sorted(mine.items()) if n not in known]
            found += [{"test": n, "line": "passes on the changed tree, fails untouched: %s" % e[:200]}
                      for n, e in sorted(known.items()) if n not in mine]
            if why == "what players see differs":
                found += transcript_diffs(base[1], variant[1], again and again[1])
            if texts is not None:  # the failures nothing ties to a removed text go first: they are why it rejects
                wording = {u["test"] for u in moved.split(found, texts, test_reader(), moved.exact_paths(goal),
                                                          moved.ratchets(goal))[0]}
                found = [f for f in found if f["test"] not in wording] + [f for f in found if f["test"] in wording]
            failures[str(k)] = found[:12]
    save("suite-%d.json" % group, {"group": group, "groups": groups, "parts": results, "failures": failures,
                                   "chance": chance, "to_update": updates})


def _layout_tree(name, part):
    try:
        return words.layout_part(os.path.join("work", name), part)
    except (measure.MeasureError, subprocess.TimeoutExpired, OSError) as e:
        return {"result": "error", "errors": [str(e)[:300]], "problems": {}, "stale": [], "shots": 0}


def layout(part):
    """A visible goal's suite stage: one part of the whole layout check (words.PARTS) on both trees, side by side.
    Any other goal: the part is not needed (it says so and runs nothing)."""
    goal = goal_and_meta()[0]
    if not visible(goal):
        return save("layout-%s.json" % part, {"part": part, "skipped": True})
    if part not in words.PARTS:
        raise SystemExit("no such layout part: %s" % part)
    with ThreadPoolExecutor(max_workers=2) as pool:
        b = pool.submit(_layout_tree, "base", part)
        v = pool.submit(_layout_tree, "variant", part)
        base, variant = b.result(), v.result()
    why = words.compare_part(base, variant)
    save("layout-%s.json" % part, {"part": part, "why": why,
                                   "shots": {"base": base.get("shots"), "variant": variant.get("shots")},
                                   "problems": {"base": len(base.get("problems") or {}),
                                                "variant": len(variant.get("problems") or {})},
                                   "now_fits": len(variant.get("stale") or [])})


def layout_verdict(layouts):
    """None when every part of the whole layout check came back clean, else (complete, why)."""
    got = {l["part"]: l for l in layouts or [] if isinstance(l, dict) and l.get("part")}
    missing = sorted(set(words.PARTS) - set(got))
    if missing:
        return False, "the layout check did not finish (missing: %s)" % ", ".join(missing)
    for part in sorted(got):
        l = got[part]
        if l.get("skipped"):
            return False, "the layout part %s was skipped for a visible goal" % part
        if l.get("why"):
            return (not l["why"].startswith("broken:")), "layout %s: %s" % (part, l["why"])
    return None


def base_score(meta, base_r, sha):
    return {"id": meta["id"], "file": meta["file"], "sha": sha, "keep": False, "complete": base_r is not None,
            "stage": "base", "why": "", "scores": {}, "base": base_r}


def final_score(meta, cheap_r, numbers_r, suite_rs, sha, phase="suite", layouts=None, look=True, most=None):
    """The one answer the driver reads. complete False means "no verdict", never "rejected".
    look False (a visible goal): the suite stage also needs every part of the whole layout check (layouts).
    most: the most tests one proposal may ask to update (scorer/moved.py); the tests the cheap step and the suite parts
    named go into "tests_to_update", for the proposal's page."""
    score = {"id": meta["id"], "file": meta["file"], "sha": sha, "keep": False, "complete": False,
             "stage": "cheap", "why": "", "scores": {}}
    if cheap_r is None:
        score["why"] = "the cheap checks gave no result"
        return score
    if not cheap_r["ok"]:
        score.update(complete=True, why=cheap_r["why"])
        if cheap_r.get("failures"):
            score["failures"] = cheap_r["failures"]
        return score
    score["stage"] = "numbers"
    if numbers_r is None:
        score["why"] = "the measurement gave no result"
        return score
    score["scores"] = numbers_r["scores"]
    if numbers_r.get("proposal"):
        score["proposal"] = numbers_r["proposal"]
    if not numbers_r["keep"]:
        score.update(complete=True, why=numbers_r["why"])
        return score
    if phase == "variant":  # the gate is passed; the driver decides whether this one gets the suite
        score.update(complete=True, improved=True, why=numbers_r["why"])
        if cheap_r.get("tests_to_update"):
            score["tests_to_update"] = cheap_r["tests_to_update"]
        return score
    score["stage"] = "suite"
    parts, groups, fails, updates = {}, 0, {}, {}
    for s in suite_rs:
        groups = s["groups"]
        parts.update(s["parts"])
        fails.update(s.get("failures") or {})
        updates.update(s.get("to_update") or {})
    listed = moved.merge(*([updates[k] for k in sorted(updates, key=int)] + [numbers_r.get("tests_to_update")]))
    bad = {k: w for k, w in parts.items() if w}
    real = sorted((k for k, w in bad.items() if not w.startswith("broken:")), key=int)
    if real:
        score.update(complete=True, why="suite part %s: %s" % (real[0], bad[real[0]]))
        score["failures"] = [dict(f, part=k) for k in real for f in fails.get(k) or [
            {"test": "(part %s)" % k, "line": bad[k]}]][:12]
    elif bad or not groups or len(parts) != groups * PARTS_PER_GROUP:
        score["why"] = "the suite did not finish (%d parts reported)" % len(parts)
    elif not look and layout_verdict(layouts):
        complete, why = layout_verdict(layouts)
        score.update(complete=complete, why=why)
    elif len(listed) > (moved.MAX_TESTS if most is None else most):
        first = min(updates, key=int) if updates else "0"
        score.update(complete=True, why="suite part %s: %s, at most %d" % (
            first, moved.count_words(len(listed)), moved.MAX_TESTS if most is None else most))
        score["failures"] = [{"test": u["test"], "line": u["line"]} for u in listed][:12]
    else:
        score.update(complete=True, keep=True, stage="done", why=numbers_r["why"])
        if listed:
            score["why"] += "; " + moved.count_words(len(listed))
            score["tests_to_update"] = listed
    return score


def score():
    meta = load_json("variant/meta.json")

    def maybe(name):
        path = os.path.join(OUT, name)
        return load_json(path) if os.path.exists(path) else None

    names = os.listdir(OUT) if os.path.isdir(OUT) else []
    suites = [maybe(n) for n in names if n.startswith("suite-") and n.endswith(".json")]
    layouts = [maybe(n) for n in names if n.startswith("layout-") and n.endswith(".json")]
    sha = os.environ.get("GITHUB_SHA", "")
    phase = os.environ.get("GITHUB_REF_NAME", "").split("/")[0]
    if phase == "base":
        return save("score.json", base_score(meta, maybe("measure-base.json"), sha))
    cheap_r, numbers_r = maybe("cheap.json"), maybe("numbers.json")
    if phase == "suite":  # cheap and numbers passed in the variant/ run; the driver committed the numbers
        cheap_r, numbers_r = {"ok": True, "why": ""}, load_json("variant/numbers.json")
    look, most = True, None
    if phase == "suite":
        goals = load_json("goals.json")
        goal = next((g for g in goals["goals"] if g["id"] == meta["goal"]), {})
        look = not visible(goal)
        most = moved.most(goal)
    save("score.json", final_score(meta, cheap_r, numbers_r, suites, sha, phase, layouts, look, most))


def output(key, value):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("%s=%s\n" % (key, value))


if __name__ == "__main__":
    what, args = sys.argv[1], sys.argv[2:]
    if what == "trees":
        trees()
    elif what == "cheap":
        cheap()
    elif what == "measure":
        measure_tree(args[0])
    elif what == "numbers":
        numbers()
    elif what == "suite":
        suite(int(args[0]), int(args[1]))
    elif what == "layout":
        layout(args[0])
    elif what == "score":
        score()
    else:
        raise SystemExit(__doc__)
