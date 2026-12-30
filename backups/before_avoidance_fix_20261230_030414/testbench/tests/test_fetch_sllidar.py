"""fetch_sllidar.sh: identity / pin / origin / clean-tree verification; never resets, overwrites or deletes. Local file:// upstream, no network."""
import pytest
from deploy_helpers import REPO, clean_env, git, make_upstream, tree_state
import subprocess

FETCH = REPO / "deploy/deps/fetch_sllidar.sh"


@pytest.fixture
def ws(tmp_path):
    url, c1, c2, pin = make_upstream(tmp_path)
    deps = tmp_path / "deps"
    def run(*a):
        return subprocess.run(["bash", str(FETCH), *a], capture_output=True, text=True, timeout=60,
                              env=clean_env(AMR_DEPS=str(deps), AMR_SLLIDAR_PIN=str(pin)))
    return run, deps / "src/sllidar_ros2", url, c1, c2, tmp_path


def test_fresh_fetch_is_verified_then_idempotent(ws):
    run, dst, url, c1, c2, _ = ws
    r = run(); assert r.returncode == 0 and "fetched and verified" in r.stdout, r.stderr
    assert git(dst, "rev-parse", "HEAD") == c1 and (dst / "a.txt").read_text() == "1"
    assert not list(dst.parent.glob("*.partial.*")), "temp dir must not be left behind"
    before = tree_state(dst); r = run()
    assert r.returncode == 0 and "verified" in r.stdout and tree_state(dst) == before


def test_plan_and_check_create_nothing(ws):
    run, dst, *_ = ws
    for mode in ("--plan", "--check"):
        r = run(mode); assert r.returncode == 0, r.stderr
        assert not dst.parent.exists() and not dst.exists()


def test_failed_fetch_leaves_nothing_behind(ws, tmp_path):
    _, dst, url, c1, c2, tp = ws
    bad = tp / "bad.pin"; bad.write_text(f"SLLIDAR_URL=file://{tp}/nowhere\nSLLIDAR_COMMIT={c1}\n")
    r = subprocess.run(["bash", str(FETCH)], capture_output=True, text=True, env=clean_env(AMR_DEPS=str(tp / "deps"), AMR_SLLIDAR_PIN=str(bad)))
    assert r.returncode != 0 and not dst.exists() and not list(dst.parent.glob("*.partial.*"))


def test_empty_directory_is_acceptable(ws):
    run, dst, url, c1, *_ = ws
    dst.mkdir(parents=True); r = run()
    assert r.returncode == 0 and git(dst, "rev-parse", "HEAD") == c1


def _fetched(ws):
    run, dst, url, c1, c2, tp = ws
    assert run().returncode == 0
    return run, dst, c1, c2


def _refuses(run, dst, expect):
    before = tree_state(dst)
    for mode in ((), ("--plan",), ("--check",)):
        r = run(*mode)
        assert r.returncode == 1 and expect in r.stderr, (mode, r.stdout, r.stderr)
        assert "mv '" in r.stderr, "recovery instructions required"
    assert tree_state(dst) == before, "refusal must not modify the directory"


def test_modified_tracked_file_is_rejected(ws):
    run, dst, c1, c2 = _fetched(ws); (dst / "a.txt").write_text("edited"); _refuses(run, dst, "local changes")


def test_untracked_file_is_rejected(ws):
    run, dst, c1, c2 = _fetched(ws); (dst / "junk.txt").write_text("x"); _refuses(run, dst, "local changes")


def test_wrong_revision_is_rejected_not_reset(ws):
    run, dst, c1, c2 = _fetched(ws)
    git(dst, "fetch", "-q", "--depth", "1", "origin", c2); git(dst, "checkout", "-q", "FETCH_HEAD")
    _refuses(run, dst, f"is at {c2}")
    assert git(dst, "rev-parse", "HEAD") == c2, "must never reset to the pin automatically"


def test_wrong_origin_is_rejected(ws):
    run, dst, c1, c2 = _fetched(ws); git(dst, "remote", "set-url", "origin", "https://example.invalid/other.git"); _refuses(run, dst, "has origin")


def test_nonempty_non_git_directory_is_rejected(ws):
    run, dst, *_ = ws
    dst.mkdir(parents=True); (dst / "mine.txt").write_text("precious"); _refuses(run, dst, "not a git checkout")
    assert (dst / "mine.txt").read_text() == "precious"


def test_interrupted_init_without_commit_is_rejected(ws):
    run, dst, url, *_ = ws
    dst.mkdir(parents=True); git(dst, "init", "-q"); git(dst, "remote", "add", "origin", url)
    _refuses(run, dst, "no commit")


def test_bad_arguments_exit_2(ws):
    run, *_ = ws
    assert run("--bogus").returncode == 2
