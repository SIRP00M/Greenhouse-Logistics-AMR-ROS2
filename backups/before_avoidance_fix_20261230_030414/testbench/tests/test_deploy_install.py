"""install.sh / install_python_deps.sh / provisioning/02_setup_workspace.sh with a FAKE host (see deploy_helpers.FakeHost).
Proves: validation happens before any mutation, dry-run is side-effect free, apply is idempotent, dpkg status is real,
service is never enabled/started, an incompatible existing venv is refused untouched."""
import os, subprocess, sys
import pytest
from deploy_helpers import REPO, FakeHost, clean_env, make_upstream, tree_state, script

INSTALL = REPO / "deploy/pi5/install.sh"
DEPS = REPO / "scripts/install_python_deps.sh"
PROV02 = REPO / "provisioning/02_setup_workspace.sh"
ALL_APT = {p: "install ok installed" for p in (
    "ros-jazzy-ros-base ros-jazzy-diagnostic-msgs python3-colcon-common-extensions python3-pip python3-venv python3-serial git v4l-utils libgl1").split()}


@pytest.fixture
def host(tmp_path):
    return FakeHost(tmp_path)


@pytest.fixture
def pin(tmp_path):
    return make_upstream(tmp_path)[3]


def paths(host, pin):
    return dict(AMR_VENV=str(host.home / "venv"), AMR_DEPS=str(host.home / "deps"), AMR_SLLIDAR_PIN=str(pin))


def test_default_is_a_plan_with_no_side_effects(host, pin):
    r = host.run(INSTALL, **paths(host, pin))
    assert r.returncode == 0, r.stderr
    assert "[run ]" not in r.stdout and "[plan]" in r.stdout and "mode=--plan" in r.stdout
    assert host.log() == "", "plan must not call sudo/apt/systemctl/venv/pip"
    assert not (host.home / "venv").exists() and not (host.home / "deps").exists()
    assert "usermod" not in r.stdout and "skipped (development/simulation install)" in r.stdout


@pytest.mark.parametrize("args", [["--plan", "--apply"], ["--apply", "--plan"], ["--bogus"], ["--apply", "--bogus"]])
def test_conflicting_or_unknown_arguments_rejected_before_anything(host, pin, args):
    r = host.run(INSTALL, *args, **paths(host, pin))
    assert r.returncode == 2 and host.log() == "" and not (host.home / "venv").exists()


@pytest.mark.parametrize("kw", [dict(arch="x86_64"), dict(arch="armv7l"), dict(os_id="debian"), dict(ver="22.04")], ids=["x86", "armv7", "debian", "jammy"])
def test_unsupported_platform_rejected_before_mutation(tmp_path, pin, kw):
    h = FakeHost(tmp_path, **kw)
    for mode in ("--plan", "--apply"):
        r = h.run(INSTALL, mode, **paths(h, pin))
        assert r.returncode == 3 and "unsupported" in r.stderr, r.stderr
    assert h.log() == "" and not (h.home / "venv").exists() and not (h.home / "deps").exists()


def test_profile_architecture_mismatch_rejected(tmp_path):
    h = FakeHost(tmp_path, arch="aarch64")
    assert h.run(DEPS, "--profile", "dev", "--apply", AMR_VENV=str(h.home / "v")).returncode == 3     # dev profile is x86_64 only
    h2 = FakeHost(tmp_path / "x", arch="x86_64")
    assert h2.run(DEPS, "--profile", "pi5", "--apply", AMR_VENV=str(h2.home / "v")).returncode == 3
    assert h.log() == "" and h2.log() == ""


@pytest.mark.parametrize("args", [[], ["--profile"], ["--profile", "gpu"], ["--profile", "pi5", "--plan", "--apply"]])
def test_deps_script_usage_errors(host, args):
    assert host.run(DEPS, *args).returncode == 2


def test_dpkg_status_is_real_config_files_state_counts_as_missing(tmp_path, pin):
    h = FakeHost(tmp_path, dpkg={**ALL_APT, "python3-venv": "deinstall ok config-files", "git": "install ok half-installed"})
    r = h.run(INSTALL, "--apply", **paths(h, pin))
    assert r.returncode == 0, r.stderr
    line = [l for l in h.log().splitlines() if l.startswith("sudo apt-get install")]
    assert len(line) == 1 and "python3-venv" in line[0] and "git" in line[0] and "python3-pip" not in line[0], line
    assert "v4l-utils" not in line[0], "optional packages only with --with-optional"


def test_optional_packages_only_on_request(tmp_path, pin):
    h = FakeHost(tmp_path, dpkg={k: v for k, v in ALL_APT.items() if k not in ("v4l-utils", "libgl1")})
    h.run(INSTALL, "--apply", **paths(h, pin)); assert "apt-get" not in h.log()
    h.run(INSTALL, "--apply", "--with-optional", **paths(h, pin)); assert "apt-get install -y v4l-utils libgl1" in h.log()


def test_apply_then_apply_again_is_idempotent(host, pin):
    p = paths(host, pin)
    r1 = host.run(INSTALL, "--apply", **p); assert r1.returncode == 0, r1.stdout + r1.stderr
    log1 = host.log()
    assert "sudo apt-get install -y" in log1 and any(l.startswith("venv -m venv") for l in log1.splitlines())
    assert "download.pytorch.org/whl/cpu" in log1 and "--no-deps" in log1 and "torch-cpu.txt" in log1
    steps = [l for l in log1.splitlines() if l.startswith("pip ") and "install" in l]
    assert len(steps) == 2 and "--index-url" in steps[0] and "--extra-index-url" not in " ".join(steps)
    assert "--index-url" not in steps[1] and "pi5.txt" in steps[1] and "--only-binary=:all:" in steps[1]
    assert (host.home / "deps/src/sllidar_ros2/a.txt").exists()
    snap = tree_state(host.home / "venv"), tree_state(host.home / "deps")
    host.calls.write_text("")
    r2 = host.run(INSTALL, "--apply", **p); assert r2.returncode == 0, r2.stdout + r2.stderr
    log2 = host.log()
    assert "apt-get" not in log2, "second run must not reinstall present packages"
    assert not any(l.startswith("venv ") for l in log2.splitlines()), "second run must not recreate the venv"
    assert (tree_state(host.home / "venv"), tree_state(host.home / "deps")) == snap
    assert "mandatory packages present" in r2.stdout and "verified" in r2.stdout


def test_service_is_never_enabled_or_started_and_only_on_request(host, pin):
    p = paths(host, pin)
    p["AMR_SYSTEMD_UNIT_DIR"] = str(host.home / "units")                 # never look at the real /etc/systemd
    host.run(INSTALL, "--apply", **p)
    assert not any(w in host.log() for w in ("usermod", "systemctl", "tee"))
    host.calls.write_text("")
    r = host.run(INSTALL, "--apply", "--with-service", **p); assert r.returncode == 0, r.stderr
    log = host.log()
    assert "systemctl daemon-reload" in log and f"tee {host.home}/units/amr.service" in log
    assert [l for l in log.splitlines() if "systemctl" in l] == ["sudo systemctl daemon-reload"], "only daemon-reload; never enable/start/restart"
    assert "NOT enabled/started" in r.stdout


def test_with_service_plan_only_previews(host, pin):
    r = host.run(INSTALL, "--with-service", AMR_SYSTEMD_UNIT_DIR=str(host.home / "units"), **paths(host, pin))
    assert r.returncode == 0 and host.log() == "" and "[Service]" in r.stdout


def _bad_venv(tmp_path, plant):
    v = tmp_path / "oldvenv"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", "--system-site-packages", str(v)], check=True)
    sp = next(v.glob("lib*/python3*/site-packages"))
    for name, ver in plant:
        d = sp / f"{name.replace('-', '_')}-{ver}.dist-info"; d.mkdir(); (d / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {ver}\n")
    return v


@pytest.mark.parametrize("plant,why", [([("opencv-python", "4.11")], "GUI OpenCV"), ([("opencv-python", "4.11"), ("opencv-python-headless", "4.11")], "second/GUI"),
                                       ([("ultralytics", "8.4")], "ultralytics-opencv-headless"), ([("nvidia-cudnn-cu12", "9")], "CUDA"),
                                       ([("torch", "2.16.0")], "+cpu")], ids=["gui", "duplicate", "ultralytics", "cuda", "torch-nonCPU"])
def test_incompatible_existing_venv_is_refused_untouched(host, pin, tmp_path, plant, why):
    v = _bad_venv(tmp_path, plant); before = tree_state(v)
    for cmd in ([INSTALL, "--apply"], [INSTALL], [DEPS, "--profile", "pi5", "--apply"]):
        r = host.run(*cmd, **{**paths(host, pin), "AMR_VENV": str(v)})
        assert r.returncode == 3 and "not compatible" in r.stderr and why in r.stderr, (cmd, r.stderr)
        assert "Do NOT fix it in place" in r.stderr
    assert host.log() == "", "no sudo/apt/pip may run before the venv verdict"
    assert tree_state(v) == before and not (host.home / "deps").exists()


def test_venv_without_system_site_packages_or_not_a_venv_is_refused(host, pin, tmp_path):
    v = tmp_path / "nosite"; subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(v)], check=True)
    r = host.run(DEPS, "--profile", "pi5", "--apply", AMR_VENV=str(v)); assert r.returncode == 3 and "system-site-packages" in r.stderr
    d = tmp_path / "plain"; d.mkdir(); (d / "x").write_text("1")
    r = host.run(DEPS, "--profile", "pi5", "--apply", AMR_VENV=str(d)); assert r.returncode == 3 and "pyvenv.cfg" in r.stderr
    assert host.log() == ""


def test_compatible_existing_venv_is_reused(host, pin, tmp_path):
    v = _bad_venv(tmp_path, [("opencv-python-headless", "4.11")])
    r = host.run(DEPS, "--profile", "pi5", "--preflight-only", AMR_VENV=str(v)); assert r.returncode == 0 and "compatible" in r.stdout


def test_existing_sllidar_problem_stops_install_before_apt(host, pin, tmp_path):
    dst = host.home / "deps/src/sllidar_ros2"; dst.mkdir(parents=True); (dst / "mine").write_text("x")
    r = host.run(INSTALL, "--apply", **paths(host, pin))
    assert r.returncode == 1 and "unexpected content" in r.stderr and host.log() == "" and (dst / "mine").read_text() == "x"


def test_provisioning_02_defaults_to_plan_and_refuses_bad_venv(tmp_path, pin):
    h = FakeHost(tmp_path, arch="x86_64")
    r = h.run(PROV02, **paths(h, pin)); assert r.returncode == 0 and "[plan]" in r.stdout and h.log() == ""
    assert not (h.home / "venv").exists() and not (h.home / "deps").exists()
    assert h.run(PROV02, "--plan", "--apply", **paths(h, pin)).returncode == 2
    v = _bad_venv(tmp_path, [("opencv-python", "4.11")])
    for mode in ([], ["--apply"]):
        r = h.run(PROV02, *mode, **{**paths(h, pin), "AMR_VENV": str(v)}); assert r.returncode == 3 and "not compatible" in r.stderr
    assert h.log() == ""


def test_with_tests_adds_testbench_dependencies_only_on_request(tmp_path, pin):
    h = FakeHost(tmp_path, dpkg=ALL_APT)
    h.run(INSTALL, "--apply", **paths(h, pin))
    assert "apt-get" not in h.log() and "test.txt" not in h.log() and "rosbag2" not in h.log()
    h.calls.write_text("")
    r = h.run(INSTALL, "--apply", "--with-tests", **paths(h, pin)); assert r.returncode == 0, r.stdout + r.stderr
    log = h.log()
    assert "apt-get install -y ros-dev-tools ros-jazzy-rosbag2 ros-jazzy-rosbag2-storage-mcap" in log
    pips = [l for l in log.splitlines() if l.startswith("pip ") and "install" in l]
    assert len(pips) == 3 and "test.txt" in pips[2] and "constraints-aarch64.txt" in pips[2] and "--index-url" not in pips[2]
    assert any("verify" in l or "check" in l for l in log.splitlines() if l.startswith("pip "))


def test_plan_with_tests_has_no_side_effects(host, pin):
    r = host.run(INSTALL, "--with-tests", **paths(host, pin))
    assert r.returncode == 0 and host.log() == "" and "test.txt" in r.stdout and "--with-tests" in r.stdout
