"""Self-tests for the harness itself (ros_helpers.Proc / stop_all): the evidence they report must be trustworthy."""
import signal, time, pytest
from ros_helpers import Bench, Proc, stop_all, wait_for


def test_clean_exit_is_reaped_and_idempotent(tmp_path):
    p = Proc(["sleep", "30"], tmp_path / "p.log")
    rc = p.interrupt()
    assert rc == -signal.SIGINT and not p.forced and not p.leaked and p.log.closed and not p._group_alive()
    t = time.monotonic()
    assert p.interrupt(sig=signal.SIGKILL) == rc and p.interrupt() == rc      # repeat: same result, nothing re-signalled
    assert time.monotonic() - t < 0.5 and not p.forced and not p.leaked


def test_leaked_child_is_recorded_killed_and_not_forgotten_on_repeat(tmp_path):
    p = Proc(["bash", "-c", "sleep 60 & exit 0"], tmp_path / "p.log")        # wrapper exits, its child stays in the group
    p.p.wait(5)                                                               # wrapper really gone before we interrupt
    assert p.interrupt() == 0
    assert p.leaked and not p._group_alive(), "leak must be reported AND the group cleaned up"
    p.interrupt(); p.kill()
    assert p.leaked, "a repeated interrupt()/kill() must not clear the leak flag"


def test_forced_termination_is_recorded_and_not_forgotten_on_repeat(tmp_path):
    p = Proc(["bash", "-c", "trap '' INT TERM; while true; do sleep 0.1; done"], tmp_path / "p.log")
    time.sleep(0.5)                                                           # let bash install the trap
    assert p.interrupt(timeout=0.5) is None and p.forced and not p._group_alive() and p.log.closed
    assert p.interrupt() is None and p.forced


def test_stop_all_stops_everything_then_fails_on_leak(tmp_path):
    ok, bad = Proc(["sleep", "30"], tmp_path / "a.log"), Proc(["bash", "-c", "sleep 60 & exit 0"], tmp_path / "b.log")
    bad.p.wait(5)
    with pytest.raises(AssertionError, match="outlived its wrapper"):
        stop_all(bad, ok)
    assert not ok.alive() and ok._done, "a leak in one process must not prevent stopping the others"


def test_teardown_with_partially_started_fixture_still_closes_bench():
    from test_integration_perception import _teardown                          # f and p are None: setup failed before they existed
    b = Bench()
    _teardown(b, None, None)
    assert wait_for(lambda: not b.th.is_alive(), 5), "executor thread still running after teardown"
