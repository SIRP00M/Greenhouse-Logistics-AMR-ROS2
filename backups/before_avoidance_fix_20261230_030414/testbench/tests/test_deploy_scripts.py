"""Deploy script checks with SAFE MOCKS: throw-away git repos in tmp_path and fake `sudo`/`systemctl` first on PATH.
Nothing here touches the real repository, systemd or sudo. Evidence class: SIMULATED (no Pi, no real service)."""
import os, pathlib, shutil, stat, subprocess
import pytest

REPO = pathlib.Path(os.environ.get("AMR_REPO", pathlib.Path(__file__).resolve().parents[2]))
SCRIPTS = REPO / "deploy/pi5"
GIT_ENV = dict(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.invalid", GIT_CONFIG_GLOBAL=os.devnull)


def clean_env(**extra):
    """Environment WITHOUT any AMR_* variable (scripts/amr_env.sh exports AMR_REPO; leaking it would point the script at the real repo)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("AMR_")}
    env.update(extra)
    return env


def git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True, env=clean_env(**GIT_ENV)).stdout.strip()


@pytest.fixture
def sandbox(tmp_path):
    repo = tmp_path / "repo"; (repo / "deploy/pi5").mkdir(parents=True)
    shutil.copy(SCRIPTS / "rollback.sh", repo / "deploy/pi5/rollback.sh")
    git(repo, "init", "-q"); (repo / "f.txt").write_text("v1"); git(repo, "add", "."); git(repo, "commit", "-q", "-m", "v1")
    git(repo, "tag", "runtime-known-good"); (repo / "f.txt").write_text("v2"); git(repo, "commit", "-qam", "v2")
    bindir = tmp_path / "bin"; bindir.mkdir()
    return repo, bindir


def mock(bindir, name, body):
    p = bindir / name; p.write_text("#!/usr/bin/env bash\n" + body + "\n"); p.chmod(p.stat().st_mode | stat.S_IEXEC)


def run(repo, bindir, *args):
    env = clean_env(PATH=f"{bindir}:{os.environ['PATH']}", AMR_REPO=str(repo))
    return subprocess.run(["bash", str(repo / "deploy/pi5/rollback.sh"), *args], capture_output=True, text=True, env=env, timeout=30)


def head(repo):
    return git(repo, "rev-parse", "HEAD")


def systemctl_mock(bindir, active_after_stop=False):
    # state file: 1 = active. `stop` (via the fake sudo) clears it unless the scenario says otherwise.
    mock(bindir, "systemctl", f'''
case "$1" in
  cat) exit 0;;
  is-active) [ "$(cat "{bindir}/state" 2>/dev/null || echo 0)" = 1 ];;
  stop) {":" if active_after_stop else f'echo 0 > "{bindir}/state"'}; exit 0;;
esac''')
    (bindir / "state").write_text("1")


def test_plan_does_not_change_anything(sandbox):
    repo, bindir = sandbox; before = head(repo)
    r = run(repo, bindir)
    assert r.returncode == 0 and "[plan]" in r.stdout and head(repo) == before


def test_refuses_dirty_tree_and_unknown_ref(sandbox):
    repo, bindir = sandbox; before = head(repo)
    assert "unknown ref" in run(repo, bindir, "--apply", "nope").stdout
    (repo / "f.txt").write_text("dirty")
    r = run(repo, bindir, "--apply")
    assert r.returncode != 0 and "dirty" in r.stdout and head(repo) == before


def test_sudo_failure_aborts_before_checkout(sandbox):
    repo, bindir = sandbox; before = head(repo)
    systemctl_mock(bindir); mock(bindir, "sudo", "exit 1")           # sudo -n cannot authenticate
    r = run(repo, bindir, "--apply")
    assert r.returncode != 0 and "ABORT" in r.stdout and head(repo) == before


def test_service_still_active_after_stop_aborts(sandbox):
    repo, bindir = sandbox; before = head(repo)
    systemctl_mock(bindir, active_after_stop=True); mock(bindir, "sudo", 'shift; exec "$@"')   # drops -n, runs fake systemctl
    r = run(repo, bindir, "--apply")
    assert r.returncode != 0 and "still active" in r.stdout and head(repo) == before


def test_sudo_is_called_non_interactively(sandbox):
    repo, bindir = sandbox
    systemctl_mock(bindir); mock(bindir, "sudo", f'printf "%s\\n" "$*" >> "{bindir}/sudo.log"; [ "$1" = "-n" ] || exit 9; shift; exec "$@"')
    r = run(repo, bindir, "--apply")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (bindir / "sudo.log").read_text().startswith("-n systemctl stop")
    assert head(repo) == git(repo, "rev-parse", "runtime-known-good^{commit}")


def test_inactive_or_missing_service_still_rolls_back(sandbox):
    repo, bindir = sandbox
    mock(bindir, "systemctl", "exit 1")                               # unit not installed
    mock(bindir, "sudo", "exit 99")                                   # must never be called
    r = run(repo, bindir, "--apply")
    assert r.returncode == 0 and "nothing to stop" in r.stdout
    assert head(repo) == git(repo, "rev-parse", "runtime-known-good^{commit}")


def test_rendered_service_has_no_fixed_user_or_parent_dir():
    env = clean_env(AMR_USER="someuser", AMR_REPO="/srv/x/Greenhouse-Logistics-AMR-ROS2")
    out = subprocess.run(["bash", str(SCRIPTS / "render_service.sh")], capture_output=True, text=True, env=env, check=True).stdout
    assert "User=someuser" in out and "AMR_REPO=/srv/x/Greenhouse-Logistics-AMR-ROS2" in out
    assert "Environment=HOME=/home/someuser" in out and "AMR_VENV=/home/someuser/amr_venv" in out
    assert "@AMR_" not in out and "amr_ws" not in out


def test_restart_limit_is_in_the_unit_section():
    """systemd ignores StartLimitIntervalSec in [Service]; the robot would then restart-loop forever."""
    unit, service = (SCRIPTS / "amr.service.in").read_text().split("[Service]")
    assert "\nStartLimitIntervalSec=120\n" in unit and "\nStartLimitBurst=3\n" in unit
    assert "\nStartLimit" not in service


def test_install_plan_is_side_effect_free_and_portable(tmp_path):
    from deploy_helpers import FakeHost                         # fake aarch64 Ubuntu 24.04 host: the installer refuses every other platform
    h = FakeHost(tmp_path)
    r = h.run(SCRIPTS / "install.sh", "--plan")
    assert r.returncode == 0 and "[run ]" not in r.stdout, r.stderr
    assert "amr_ws" not in r.stdout.replace(str(REPO), "")          # no fixed parent dir apart from this checkout's own path
    assert h.log() == ""
    assert h.run(SCRIPTS / "install.sh", "--bogus").returncode == 2


@pytest.mark.parametrize("script", sorted(str(p.relative_to(REPO)) for d in ("scripts", "deploy", "testbench", "provisioning")
                                          for p in (REPO / d).rglob("*.sh")))
def test_shell_syntax(script):
    assert subprocess.run(["bash", "-n", str(REPO / script)], capture_output=True).returncode == 0
