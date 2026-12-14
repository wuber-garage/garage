"""Wuber's checks first: while Wuber's CI borrows the org's runners (its overflow repository), no new scoring run starts."""
import json
import time

from driver import loop
from test_driver import Fake, config


def driver(tmp_path, fake, sleeps=None, **cfg):
    return loop.Driver(config(tmp_path, **cfg), repo=str(tmp_path), run=fake,
                       sleep=(sleeps.append if sleeps is not None else lambda s: None), log=lambda m: None)


def yield_file(tmp_path, borrowing=True, age=0, runs=1):
    p = tmp_path / "yield.json"
    p.write_text(json.dumps({"time": time.time() - age, "borrowing": borrowing, "overflow_runs": runs}))
    return str(p)


def test_borrowing_blocks_without_asking_github(tmp_path):
    fake = Fake()
    why = driver(tmp_path, fake, overflow_yield_file=yield_file(tmp_path)).wuber_busy()
    assert why.startswith(loop.OVERFLOW_WHY)
    assert fake.calls == []


def test_borrowing_blocks_even_when_wuber_ci_is_not_watched(tmp_path):
    d = driver(tmp_path, Fake(), overflow_yield_file=yield_file(tmp_path), wait_for_wuber_ci=False)
    assert d.wuber_busy().startswith(loop.OVERFLOW_WHY)


def test_not_borrowing_stale_missing_or_broken_never_blocks(tmp_path):
    for path in (yield_file(tmp_path, borrowing=False), yield_file(tmp_path, age=301), str(tmp_path / "none.json")):
        assert driver(tmp_path, Fake(), overflow_yield_file=path, wait_for_wuber_ci=False).wuber_busy() is None
    bad = tmp_path / "bad.json"
    bad.write_text("[1, 2")
    assert driver(tmp_path, Fake(), overflow_yield_file=str(bad), wait_for_wuber_ci=False).wuber_busy() is None
    assert driver(tmp_path, Fake(), wait_for_wuber_ci=False).wuber_busy() is None


def test_push_waits_in_short_steps_while_wuber_borrows(tmp_path):
    path = yield_file(tmp_path)
    sleeps = []

    def nap(s):
        sleeps.append(s)
        if len(sleeps) == 3:  # Wuber is done borrowing
            with open(path, "w") as fh:
                json.dump({"time": time.time(), "borrowing": False}, fh)

    fake = Fake()
    d = loop.Driver(config(tmp_path, overflow_yield_file=path, wait_for_wuber_ci=False), repo=str(tmp_path), run=fake,
                    sleep=nap, log=lambda m: None)
    d.push("some-org", "abc:refs/heads/variant/x")
    assert sum(sleeps) == 60  # one short wait (no doubling back-off), then the push
    assert len(fake.pushes()) == 1
