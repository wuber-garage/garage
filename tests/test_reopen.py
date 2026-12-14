from driver import loop


def test_a_new_pin_reopens_used_up_goals_and_keeps_the_old_counters():
    state = dict(loop.fresh_state(), tries=137, kept=13, goal="calls-and-messages",
                 exhausted={"desync": {"why": "x"}}, stopped={"why": "x"})
    loop.Driver.reopen_goals(state, "cfd431823de9")
    assert (state["tries"], state["kept"], state["exhausted"], state["stopped"]) == (0, 0, {}, None)
    assert state["before_pins"]["cfd4318"]["tries"] == 137
    assert "desync" in state["before_pins"]["cfd4318"]["exhausted"]


def test_no_ready_goal_waits_for_a_release_only_when_asked(tmp_path):
    class Waited(Exception):
        pass

    def run(wait):
        d = loop.Driver({"state_dir": str(tmp_path), "pause_flags": [], "wait_for_release": wait},
                        log=lambda m: None)

        def one_try():
            raise loop.NoGoal("every goal is done")

        def nap(seconds):
            raise Waited

        d.one_try, d.nap = one_try, nap
        return d.loop()

    assert run(False) == 0
    try:
        run(True)
    except Waited:
        pass
    else:
        raise AssertionError("did not wait")
