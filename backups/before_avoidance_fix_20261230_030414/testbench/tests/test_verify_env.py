"""deploy/pi5/verify_env.sh + scripts/amr_envcheck.py must DETECT invalid environments (not just pass a valid one).
Positive control: the venv this test suite runs in. Negative controls: single, deliberately planted defects (extra dist-info dirs or
fake modules ahead on PYTHONPATH, a missing venv, a venv without system-site-packages) - each must produce exactly its own FAIL tag."""
import os, platform, re, subprocess, sys
import pytest
from deploy_helpers import REPO, clean_env

VERIFY = REPO / "deploy/pi5/verify_env.sh"
ENVCHECK = REPO / "scripts/amr_envcheck.py"
ALLOW = REPO / "deploy/pi5/pip_check_known_issues.txt"
PROFILE = {"x86_64": "dev", "aarch64": "pi5"}[platform.machine()]
OTHER = "pi5" if PROFILE == "dev" else "dev"
TAGS = ["profile-arch", "interpreter", "python-version", "system-site-packages", "constraint", "torch-cpu", "no-cuda-wheels",
        "opencv-providers", "cv2-origin", "ultralytics-dist", "import-rclpy", "import-tf2_ros", "import-serial", "import-ncnn",
        "import-ultralytics", "ultralytics-origin", "pip-check"]


def verify(profile=PROFILE, venv=None, plant=None, **env):
    e = clean_env(AMR_VENV=str(venv or sys.prefix), **env)
    if plant: e["PYTHONPATH"] = f"{plant}{os.pathsep}{e.get('PYTHONPATH', '')}"
    r = subprocess.run(["bash", str(VERIFY), "--profile", profile], capture_output=True, text=True, env=e, timeout=180)
    out = r.stdout + r.stderr
    return r.returncode, out, sorted({m.group(1) for m in re.finditer(r"^FAIL (\S+?):", out, re.M)})


def dist(root, name, ver, requires=""):
    d = root / f"{name.replace('-', '_')}-{ver}.dist-info"; d.mkdir(parents=True)
    (d / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {ver}\n{requires}")
    return root


def test_positive_control_valid_environment_passes_every_check():
    rc, out, fails = verify()
    assert rc == 0 and fails == [], out
    for t in TAGS:
        assert f"OK   {t}" in out, (t, out)
    assert "OK   constraint: torch==2.16.0+cpu" in out
    # pip check: either genuinely clean, or exactly the documented apt exception (host dependent) - both are acceptable, nothing else
    assert re.search(r"^OK   pip-check: exit 0, 0 known exception\(s\)", out, re.M) or (
        re.search(r"^OK   pip-check: exit 1, 1 known exception\(s\)", out, re.M) and "KNOWN system-package exception" in out), out


def test_missing_venv_fails_closed(tmp_path):
    rc, out, _ = verify(venv=tmp_path / "nope")
    assert rc == 1 and "FAIL venv" in out


def test_usage_errors_exit_2():
    for args in ([], ["--profile"], ["--profile", "gpu"], ["--profile", "dev", "x"]):
        assert subprocess.run(["bash", str(VERIFY), *args], capture_output=True, env=clean_env()).returncode == 2


def test_venv_without_system_site_packages_is_detected(tmp_path):
    v = tmp_path / "v"; subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(v)], check=True)
    rc, out, fails = verify(venv=v)
    assert rc == 1 and "system-site-packages" in fails and "import-rclpy" in fails, out


def test_wrong_profile_for_this_architecture_is_detected():
    rc, out, fails = verify(profile=OTHER)
    assert rc == 1 and "profile-arch" in fails, out


@pytest.mark.parametrize("plant,tag,exact", [
    ([("opencv-python", "4.11.0")], "opencv-providers", True),                       # GUI wheel next to headless
    ([("opencv-contrib-python-headless", "4.11.0")], "opencv-providers", True),
    ([("ultralytics", "8.4.251")], "ultralytics-dist", True),                        # standard dist next to the headless one
    ([("nvidia-cudnn-cu12", "9.1")], "no-cuda-wheels", True),
    ([("triton", "3.0")], "no-cuda-wheels", True),
    ([("setuptools", "84.2.1")], "constraint", False),                               # colcon-core needs <80 (pip check may add its own FAIL)
    ([("numpy", "9.9.9")], "constraint", False),
    ([("torch", "2.16.0")], "constraint", False),                                    # not the pinned +cpu build
    ([("badpkg", "1.0", "Requires-Dist: no-such-package-xyz\n")], "pip-check", True),   # unexplained `pip check` failure
], ids=["gui-opencv", "contrib-opencv", "std-ultralytics", "nvidia", "triton", "setuptools84", "numpy-pin", "torch-pin", "pip-check"])
def test_planted_defect_is_detected(tmp_path, plant, tag, exact):
    for p in plant:
        dist(tmp_path, *p)
    rc, out, fails = verify(plant=tmp_path)
    assert rc == 1, out
    assert tag in fails and (not exact or fails == [tag]), (fails, out)


def fake_module(root, name, body):
    (root / name).mkdir(); (root / name / "__init__.py").write_text(body)


def test_cuda_torch_is_detected(tmp_path):
    fake_module(tmp_path, "torch", "import types\n__version__='2.16.0+cu121'\nversion=types.SimpleNamespace(cuda='12.1')\n"
                "cuda=types.SimpleNamespace(is_available=lambda: True)\n")
    rc, out, fails = verify(plant=tmp_path)
    assert rc == 1 and "torch-cpu" in fails, out


def test_cv2_imported_from_outside_the_venv_is_detected(tmp_path):
    fake_module(tmp_path, "cv2", "__version__='5.1.0'\n")
    rc, out, fails = verify(plant=tmp_path)
    assert rc == 1 and "cv2-origin" in fails, out


def run_envcheck(*a):
    return subprocess.run([sys.executable, str(ENVCHECK), *a], capture_output=True, text=True, env=clean_env())


def test_interpreter_must_be_the_intended_venv_and_python_must_match_system():
    sysver = f"{sys.version_info.major}.{sys.version_info.minor}"
    r = run_envcheck("verify", "--profile", PROFILE, "--venv", "/somewhere/else", "--system-python-version", sysver)
    assert r.returncode == 1 and "FAIL interpreter" in r.stdout
    r = run_envcheck("verify", "--profile", PROFILE, "--venv", sys.prefix, "--system-python-version", "3.9")
    assert r.returncode == 1 and "FAIL python-version" in r.stdout
    r = run_envcheck("verify", "--profile", PROFILE, "--venv", sys.prefix, "--system-python-version", sysver)
    assert r.returncode == 0, r.stdout


KNOWN = "pynacl 1.5.0 requires cffi, which is not installed."


@pytest.mark.parametrize("rc,text,ok", [
    (0, "No broken requirements found.\n", True),
    (1, KNOWN + "\n", True),                                              # the one documented apt exception
    (1, "", False),                                                       # silent nonzero exit
    (2, "", False),
    (127, "python: no module named pip\n", False),                        # pip itself missing
    (0, "", True),
    (0, "WARNING: invalid metadata entry 'name'\n", False),               # warnings are never ignored
    (0, "WARNING: Ignoring invalid distribution ~foo\n", False),
    (1, "foo 1.0 requires bar, which is not installed.\n", False),        # a real conflict
    (1, KNOWN + "\nfoo 1.0 requires bar, which is not installed.\n", False),   # known + unknown
    (1, "No broken requirements found.\n", False),                        # exit 1 nothing explains
    (3, KNOWN + "\n", False),                                             # unexpected exit status
])
def test_pip_check_parser_is_strict(rc, text, ok):
    r = subprocess.run([sys.executable, str(ENVCHECK), "pipcheck", "--rc", str(rc), "--allow", str(ALLOW)], input=text, capture_output=True, text=True)
    assert (r.returncode == 0) == ok, (rc, text, r.stdout)
    if text.strip() == KNOWN: assert (not ok) or "KNOWN system-package exception" in r.stdout, "accepted exception must be reported"


def test_known_exception_list_is_narrow_and_documented():
    entries = [l for l in ALLOW.read_text().splitlines() if l.strip() and not l.startswith("#")]
    assert entries == [KNOWN]
    assert "apt" in ALLOW.read_text().lower() and "Review before adding" in ALLOW.read_text()


def test_preflight_is_read_only_and_reports(tmp_path):
    r = run_envcheck("preflight", "--venv", str(tmp_path / "absent")); assert r.returncode == 0 and "absent" in r.stdout
    e = tmp_path / "empty"; e.mkdir(); r = run_envcheck("preflight", "--venv", str(e)); assert r.returncode == 0
    f = tmp_path / "file.txt"; f.write_text("x"); r = run_envcheck("preflight", "--venv", str(f)); assert r.returncode == 3
    r = run_envcheck("preflight", "--venv", sys.prefix); assert r.returncode == 0 and "compatible" in r.stdout, r.stderr


def test_with_tests_checks_testbench_dependencies():
    rc, out, fails = verify_args("--with-tests")
    assert rc == 0 and fails == [] and all(f"OK   {t}" in out for t in ("test-pytest", "test-psutil", "test-rosbag2")), out


def test_with_tests_detects_a_missing_test_dependency(tmp_path):
    fake = tmp_path / "psutil"; fake.mkdir(); (fake / "__init__.py").write_text("raise ImportError('planted: psutil missing')\n")
    rc, out, fails = verify_args("--with-tests", plant=tmp_path)
    assert rc == 1 and fails == ["test-psutil"], out


def test_clean_pip_check_environment_is_accepted_end_to_end(tmp_path):
    """A host without the apt pynacl issue: pip check says 'No broken requirements found.' -> OK, zero known exceptions."""
    r = subprocess.run([sys.executable, str(ENVCHECK), "pipcheck", "--rc", "0", "--allow", str(ALLOW)], input="No broken requirements found.\n", capture_output=True, text=True)
    assert r.returncode == 0 and "OK   pip-check: exit 0, 0 known exception(s)" in r.stdout


def verify_args(*extra, plant=None):
    e = clean_env(AMR_VENV=sys.prefix)
    if plant: e["PYTHONPATH"] = f"{plant}{os.pathsep}{e.get('PYTHONPATH', '')}"
    r = subprocess.run(["bash", str(VERIFY), "--profile", PROFILE, *extra], capture_output=True, text=True, env=e, timeout=180)
    out = r.stdout + r.stderr
    return r.returncode, out, sorted({m.group(1) for m in re.finditer(r"^FAIL (\S+?):", out, re.M)})
