import sys

import pytest

from driver import agent_errors as ae
from driver import loop, prompting

BURST = (1, "", "429 Resource has been exhausted (e.g. check quota). Please retry in 37s.")
MONTHLY = (1, "", "429: You have reached your monthly quota for AI Ultra.")
SIGNIN = (1, "", "400 invalid_grant: Token has been expired or revoked.")
UNSUPPORTED = (1, "", "400 Unsupported value: this model does not support that.")
ANSWER = (0, "IDEA: none", "")


@pytest.mark.parametrize("result,kind", [
    (BURST, ae.BURST),
    ((1, "", "429 Too Many Requests: rate limit exceeded"), ae.BURST),
    ((1, "", "RESOURCE_EXHAUSTED, retry in 20s"), ae.BURST),
    ((1, "", "429 quota exceeded for requests per minute"), ae.BURST),
    ((0, "", "429 rate limited"), ae.BURST),
    (MONTHLY, ae.QUOTA),
    ((1, "", "429 allowance used up"), ae.QUOTA),
    ((1, "", "429 Quota exceeded."), ae.QUOTA),
    ((1, "", "429 quota exceeded, retry in 12h"), ae.QUOTA),
    (SIGNIN, ae.SIGNIN),
    ((1, "", "401 invalid_dpop_proof"), ae.SIGNIN),
    ((1, "", "Please reconnect your Google account"), ae.SIGNIN),
    ((1, "", "Not signed in. Use /login"), ae.SIGNIN),
    (UNSUPPORTED, ae.UNSUPPORTED),
    ((1, "", "403 This client is unsupported"), ae.UNSUPPORTED),
    (ANSWER, None),
    ((0, "IDEA: cache the PLAYER_LOGIN table, rate 429", ""), None),
    ((124, "", "timed out"), None),
    ((1, "", "could not generate an answer"), None),
    ((1, "f:RegisterEvent('PLAYER_LOGIN')", "connection reset"), None),
])
def test_classify(result, kind):
    assert ae.classify(*result) == kind


def setup(tmp_path, results):
    """A driver with a fake pilot agent (answers from results) and a claude agent behind it."""
    calls, sleeps, logs = [], [], []

    def run(cmd, **kw):
        calls.append("pi" if "google-ai-ultra" in cmd else "claude")
        if calls[-1] == "claude":
            return ANSWER
        return results.pop(0) if len(results) > 1 else results[0]

    cfg = {"org_file": str(tmp_path / "flags" / "org.txt"), "flags_dir": str(tmp_path / "flags"),
           "pause_flags": [str(tmp_path / "pause.flag")], "state_dir": str(tmp_path / "state"),
           "source_tree": str(tmp_path),
           "agents": [{"name": "pi", "command": [sys.executable, "--provider", "google-ai-ultra"]},
                      {"name": "claude", "command": [sys.executable]}]}
    d = loop.Driver(cfg, repo=str(tmp_path), run=run, sleep=sleeps.append, log=logs.append)
    return d, calls, sleeps, logs


def flag(tmp_path, name):
    path = tmp_path / "flags" / name
    return path.read_text(encoding="utf-8") if path.exists() else None


def test_a_burst_is_waited_out(tmp_path):
    d, calls, sleeps, _ = setup(tmp_path, [BURST, BURST, ANSWER])
    assert d.ask_agent("p") == "IDEA: none"
    assert calls == ["pi"] * 3 and sum(sleeps) == 120
    assert flag(tmp_path, "garage-quota.flag") is None


def test_the_fifth_retry_can_still_succeed(tmp_path):
    d, calls, _, _ = setup(tmp_path, [BURST] * 5 + [ANSWER])
    assert d.ask_agent("p") == "IDEA: none"
    assert calls == ["pi"] * 6


def test_five_failed_retries_stop_the_loop(tmp_path):
    d, calls, sleeps, _ = setup(tmp_path, [BURST])
    with pytest.raises(loop.Stop):
        d.ask_agent("p")
    assert calls == ["pi"] * 6 and sum(sleeps) == 300
    assert "after 5 retries" in flag(tmp_path, "garage-quota.flag")


def test_monthly_allowance_stops_without_claude(tmp_path):
    d, calls, sleeps, _ = setup(tmp_path, [MONTHLY])
    with pytest.raises(loop.Stop):
        d.ask_agent("p")
    assert calls == ["pi"] and sleeps == []
    text = flag(tmp_path, "garage-quota.flag")
    assert text.startswith("20") and "monthly quota" in text


def test_a_second_stop_keeps_the_first_message(tmp_path):
    d, _, _, _ = setup(tmp_path, [MONTHLY])
    for _ in range(2):
        d.halted = None  # a new round
        with pytest.raises(loop.Stop):
            d.ask_agent("p")
    assert len(flag(tmp_path, "garage-quota.flag").splitlines()) == 2


def test_expired_sign_in_stops_without_claude(tmp_path):
    d, calls, _, _ = setup(tmp_path, [SIGNIN])
    with pytest.raises(loop.Stop):
        d.ask_agent("p")
    assert calls == ["pi"]
    assert "run /login in Pi" in flag(tmp_path, "garage-relogin.flag")


def test_unsupported_skips_without_claude(tmp_path):
    d, calls, _, _ = setup(tmp_path, [UNSUPPORTED])
    with pytest.raises(loop.Skip):
        d.ask_agent("p")
    assert calls == ["pi"]


def test_a_skipped_variant_is_logged_and_the_loop_goes_on(tmp_path, monkeypatch):
    d, _, _, logs = setup(tmp_path, [UNSUPPORTED])
    (tmp_path / "flags").mkdir()
    (tmp_path / "flags" / "org.txt").write_text("some-org")
    (tmp_path / "goals.json").write_text(
        '{"goals": [{"id": "g", "priority": 1, "state": "ready", "files": [{"path": "a.lua"}],'
        ' "trial": {"tries": 9, "max_kept": 9, "stop_after_rejects_in_a_row": 9}}]}')
    (tmp_path / "prompt.md").write_text("page")
    (tmp_path / "a.lua").write_text("local a")
    monkeypatch.setattr(d, "git", lambda *a, **k: "main")
    monkeypatch.setattr(d, "wait_for_quiet", lambda: None)
    monkeypatch.setattr(d, "ensure_base", lambda *a: ("key", {}))
    assert d.one_try() == "skip"
    assert any("skipped the variant" in m for m in logs)
    assert d.load_state()["pending"] is None and d.load_state()["tries"] == 0


def test_other_failures_still_fall_back_to_claude(tmp_path):
    d, calls, _, _ = setup(tmp_path, [(127, "", "no such file")])
    assert d.ask_agent("p") == "IDEA: none"
    assert calls == ["pi", "claude"]


# ---- what may go to the agent

def tree(tmp_path):
    for name in ("copy/Wuber", "copy/secrets", "copy/wuber-private", "secrets", "wuber-private", "repo"):
        (tmp_path / name).mkdir(parents=True)
    for name in ("copy/Wuber/a.lua", "copy/secrets/key.txt", "copy/wuber-private/b.lua", "secrets/key.txt",
                 "wuber-private/b.lua", "outside.txt"):
        (tmp_path / name).write_text("text of " + name)
    (tmp_path / "repo" / "prompt.md").write_text("page")
    return str(tmp_path / "repo"), str(tmp_path / "copy")


def test_the_prompt_holds_a_file_of_the_source_copy(tmp_path):
    repo, copy = tree(tmp_path)
    prompt, source = prompting.build_prompt(repo, copy, "Wuber/a.lua")
    assert source == "text of copy/Wuber/a.lua" and source in prompt


@pytest.mark.parametrize("rel", [
    "F" ":\\x\\secrets\\key.txt", "F" ":/wuber-private/b.lua", "/etc/passwd", "\\\\server\\share\\x",
    "../secrets/key.txt", "..\\wuber-private\\b.lua", "../outside.txt", "Wuber/../../outside.txt",
    "secrets/key.txt", "Secrets/key.txt", "wuber-private/b.lua", "C:key.txt",
])
def test_the_prompt_builder_refuses_the_path(tmp_path, rel):
    repo, copy = tree(tmp_path)
    with pytest.raises(prompting.Refused):
        prompting.build_prompt(repo, copy, rel)


@pytest.mark.parametrize("root", ["secrets", "wuber-private"])
def test_a_source_copy_in_a_forbidden_folder_is_refused(tmp_path, root):
    repo, _ = tree(tmp_path)
    name = "key.txt" if root == "secrets" else "b.lua"
    with pytest.raises(prompting.Refused):
        prompting.build_prompt(repo, str(tmp_path / root), name)
