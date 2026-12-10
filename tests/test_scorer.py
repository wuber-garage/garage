import importlib.util
import os

from scorer import ci

META = {"id": "v1", "file": "Wuber/Drive/Places.lua"}
OK = {"ok": True, "why": ""}
WIN = {"keep": True, "why": "lower", "scores": {}}


def suites(bad=None, groups=24):
    out = [{"groups": groups, "parts": {str(g): None, str(g + groups): None}} for g in range(1, groups + 1)]
    if bad:
        out[0]["parts"]["1"] = bad
    return out


def final(cheap=OK, numbers=WIN, suite=None):
    return ci.final_score(META, cheap, numbers, suites() if suite is None else suite, "abc")


def test_keep_needs_every_stage():
    s = final()
    assert s["keep"] and s["complete"]


def test_rejects_are_complete():
    for s in (final(cheap={"ok": False, "why": "rules"}), final(numbers=dict(WIN, keep=False)),
              final(suite=suites("what players see differs"))):
        assert s["complete"] and not s["keep"]


def test_missing_results_are_no_verdict():
    for s in (final(cheap=None), final(numbers=None), final(suite=[]), final(suite=suites()[:-1]),
              final(suite=suites("broken: the untouched part did not finish"))):
        assert not s["complete"] and not s["keep"]


def part(transcript, passed=3):
    return {"passed": passed, "failed": 0, "failed_names": []}, transcript


def records(n, changed=None):
    return b"\n".join(b"=== t%d\n%s" % (i, b"other" if i == changed else b"same") for i in range(n))


def test_compare_part():
    a = records(200)
    assert ci.compare_part(part(a), part(a)) is None
    assert ci.compare_part(part(a), part(a, passed=2))
    assert ci.compare_part(part(a), part(records(200, 7))) == "what players see differs"
    assert ci.compare_part(part(a), (None, None)) == "the part did not finish"
    assert ci.compare_part((None, None), part(a)).startswith("broken:")
    # a record that also changes between two untouched runs does not count against the variant
    assert ci.compare_part(part(a), part(records(200, 7)), part(records(200, 7))) is None


def test_separation_judge():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "separation-test.py")
    spec = importlib.util.spec_from_file_location("septest", path)
    sep = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sep)
    assert sep.judge([20] * 25, [(11, 0, 0)])[0]
    assert not sep.judge([20] * 24, [(11, 0, 0)])[0]
    assert not sep.judge([20] * 24 + [200], [(11, 0, 0)])[0]
    assert not sep.judge([20] * 25, [(40, 5, 120)])[0]
