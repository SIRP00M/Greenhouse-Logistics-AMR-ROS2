"""build.sh / colcon_test.sh must report colcon's REAL exit status and must not touch stale artefacts after a failed build.
A fake `python -m colcon` (first on PATH via a fake venv's activate) fails on demand; nothing is built. Evidence class: SIMULATED."""
import os, pathlib, subprocess
import pytest
from deploy_helpers import REPO, clean_env

BUILD, TEST = REPO / "testbench/tools/build.sh", REPO / "testbench/tools/colcon_test.sh"

SHIM = r'''#!/usr/bin/env bash
# fake `python`: only `-m colcon --log-base L <verb> ...` is emulated; exit status per verb from FAKE_RC_<VERB>
[ "$1" = "-m" ] && [ "$2" = "colcon" ] || { echo "unexpected python call: $*" >&2; exit 99; }
verb="$5"; echo "$verb" >> "$FAKE_LOG"
up=$(echo "$verb" | tr 'a-z-' 'A-Z_'); rcvar="FAKE_RC_$up"; rc="${!rcvar:-0}"
if [ "$rc" != 0 ]; then echo "fake colcon $verb failing with $rc" >&2; exit "$rc"; fi
case "$verb" in
  build) while [ $# -gt 0 ]; do [ "$1" = "--install-base" ] && ib="$2"; shift; done
         mkdir -p "$ib/greenhouse_vision/lib/greenhouse_vision"; echo '#!/fresh/python' > "$ib/greenhouse_vision/lib/greenhouse_vision/person_detector"
         echo 'echo FRESH_SETUP_SOURCED >> "$FAKE_LOG"' > "$ib/setup.bash"; echo "Summary: 6 packages finished [0.1s]";;
  test) echo "collected 3 items"; echo "== 3 passed in 0.1s ==";;
  test-result) echo "Summary: 64 tests, 0 errors, 0 failures, 1 skipped";;
esac
exit 0
'''


@pytest.fixture
def box(tmp_path):
    bin_, venv, root = tmp_path / "bin", tmp_path / "venv", tmp_path / "root"
    (venv / "bin").mkdir(parents=True); bin_.mkdir(); root.mkdir()
    (bin_ / "python").write_text(SHIM); (bin_ / "python").chmod(0o755)
    (venv / "bin/activate").write_text(f'export PATH="{bin_}:$PATH"\n')
    log = tmp_path / "calls.log"; log.write_text("")
    stale = root / "install"; (stale / "greenhouse_vision/lib/greenhouse_vision").mkdir(parents=True)
    (stale / "greenhouse_vision/lib/greenhouse_vision/person_detector").write_text("#!/STALE/python\n")
    (stale / "setup.bash").write_text(f'echo STALE_SETUP_SOURCED >> "{log}"\n')
    def run(script, *args, **rc):
        env = clean_env(AMR_VENV=str(venv), AMR_BUILD_ROOT=str(root), AMR_DEPS=str(tmp_path / "nodeps"), FAKE_LOG=str(log),
                        **{f"FAKE_RC_{k.upper().replace('-', '_')}": str(v) for k, v in rc.items()})
        return subprocess.run(["bash", str(script), *args], capture_output=True, text=True, env=env, timeout=120)
    return run, log, root


def calls(log):
    return [l for l in log.read_text().splitlines()]


def test_build_success_exit_0_and_reports_fresh_artefact(box):
    run, log, root = box
    r = run(BUILD, "--clean"); assert r.returncode == 0, r.stderr
    assert "Summary: 6 packages" in r.stdout and r.stdout.strip().endswith("#!/fresh/python")


@pytest.mark.parametrize("rc", [7, 1, 2])
def test_build_failure_status_is_preserved_and_stale_install_not_inspected(box, rc):
    run, log, root = box
    r = run(BUILD, build=rc)
    assert r.returncode == rc, (r.returncode, r.stdout, r.stderr)
    assert "ABORT" in r.stderr and "#!/STALE/python" not in r.stdout, "stale install artefact must not be inspected/printed"
    assert (root / "install/greenhouse_vision/lib/greenhouse_vision/person_detector").read_text() == "#!/STALE/python\n", "stale tree left as found"


def test_colcon_test_success(box):
    run, log, root = box
    r = run(TEST); assert r.returncode == 0, r.stderr
    assert calls(log)[:3] == ["build", "FRESH_SETUP_SOURCED", "test"] or calls(log) == ["build", "FRESH_SETUP_SOURCED", "test", "test-result"], calls(log)
    assert "64 tests, 0 errors, 0 failures, 1 skipped" in r.stdout and "STALE_SETUP_SOURCED" not in log.read_text()


@pytest.mark.parametrize("rc", [7, 1])
def test_colcon_test_build_failure_aborts_before_sourcing_stale_install(box, rc):
    run, log, root = box
    r = run(TEST, build=rc)
    assert r.returncode == rc and "ABORT" in r.stderr, (r.returncode, r.stderr)
    assert calls(log) == ["build"], "no test / test-result may run, and nothing stale may be sourced"
    assert "STALE_SETUP_SOURCED" not in log.read_text()


def test_colcon_test_failure_is_reported_even_though_results_are_summarised(box):
    run, log, root = box
    r = run(TEST, test=7)
    assert r.returncode == 7 and "colcon test exited 7" in r.stderr, (r.returncode, r.stderr)
    assert "test-result" in calls(log), "results are still summarised"


def test_colcon_test_result_failure_is_reported(box):
    run, log, root = box
    r = run(TEST, test_result=7)
    assert r.returncode == 7 and "colcon test-result exited 7" in r.stderr, (r.returncode, r.stderr)


def test_test_failure_takes_precedence_over_result_status(box):
    run, log, root = box
    assert run(TEST, test=3, test_result=7).returncode == 3
