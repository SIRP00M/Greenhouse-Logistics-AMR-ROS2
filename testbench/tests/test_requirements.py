"""Static checks of the requirements layout and of every consumer of it (no network)."""
import pathlib, re
import pytest
from deploy_helpers import REPO

REQ = REPO / "requirements"
PROFILES = {"pi5": "aarch64", "dev": "x86_64"}


def lines(p):
    return [l.split("#")[0].strip() for l in (REQ / p).read_text().splitlines() if l.split("#")[0].strip()]


def test_torch_pins_are_identical_cpu_builds_in_both_files():
    pins = {l for l in lines("torch-cpu.txt")}
    assert pins == {"torch==2.16.0+cpu", "torchvision==0.29.2+cpu"}
    assert pins <= set(lines("constraints-cpu.txt")), "constraints must pin exactly what the CPU-index step installs"
    assert all(re.fullmatch(r"torch(vision)?==[\d.]+\+cpu", l) for l in pins)


@pytest.mark.parametrize("profile,arch", PROFILES.items())
def test_profile_files_use_both_constraint_files_and_no_second_index(profile, arch):
    ls = lines(f"{profile}.txt")
    assert "-c constraints-cpu.txt" in ls and f"-c constraints-{arch}.txt" in ls and "-r base.txt" in ls
    assert (REQ / f"constraints-{arch}.txt").is_file()
    for f in REQ.glob("*.txt"):
        assert not re.search(r"extra-index-url", re.sub(r"#.*", "", f.read_text())), f"{f.name}: extra-index-url makes torch resolution depend on index priority"
    assert not any(l.startswith("--") for l in ls), "index options belong only to scripts/install_python_deps.sh step 1"


@pytest.mark.parametrize("f", ["base.txt", "pi5.txt", "dev.txt"])
def test_no_gui_opencv_standard_ultralytics_or_bare_torch_requirement(f):
    for l in lines(f):
        name = "" if l.startswith("-") else re.split(r"[<>=!~\s\[]", l)[0].lower()
        assert name not in ("opencv-python", "opencv-contrib-python", "ultralytics", "torch", "torchvision"), (f, l)


def test_headless_distribution_is_pinned_identically_in_both_profiles():
    assert "ultralytics-opencv-headless==8.4.251" in lines("pi5.txt") and "ultralytics-opencv-headless==8.4.251" in lines("dev.txt")
    assert "opencv-python-headless" in lines("pi5.txt") and "opencv-python-headless" in lines("dev.txt")


def test_architecture_constraints_keep_ros_numpy_on_pi_and_pin_pc_set():
    a, x = lines("constraints-aarch64.txt"), lines("constraints-x86_64.txt")
    assert "numpy<2" in a and any(l.startswith("opencv-python-headless==4.") for l in a) and any(l.startswith("ultralytics-platform==") for l in a)
    assert any(l.startswith("numpy==2") for l in x) and any(l.startswith("opencv-python-headless==5.") for l in x)
    assert "setuptools<80" in lines("constraints-cpu.txt"), "colcon-core needs setuptools<80"


def test_test_dependencies_are_declared_for_both_profiles():
    assert {l for l in lines("test.txt")} == {"pytest>=8", "psutil"}
    assert "-r test.txt" in lines("dev.txt"), "dev profile must carry the testbench dependencies"
    assert "-r test.txt" not in lines("pi5.txt"), "the runtime profile stays free of dev tools; Pi uses --with-test/--with-tests"


def test_packaging_is_a_base_requirement_because_the_verifier_needs_it():
    assert "packaging" in [re.split(r"[<>=]", l)[0] for l in lines("base.txt")]


def test_every_pip_install_goes_through_the_two_approved_places():
    allowed = {"scripts/install_python_deps.sh"}
    for p in list(REPO.glob("scripts/*.sh")) + list(REPO.glob("deploy/**/*.sh")) + list(REPO.glob("provisioning/*.sh")) + list(REPO.glob("testbench/**/*.sh")):
        rel = str(p.relative_to(REPO))
        for n, l in enumerate(p.read_text().splitlines(), 1):
            if re.search(r"\bpip3?\b.*\binstall\b", l) and not l.lstrip().startswith(("#", "echo", "note")) and rel not in allowed:
                pytest.fail(f"{rel}:{n} installs python packages outside scripts/install_python_deps.sh: {l.strip()}")


def test_nothing_requests_gui_opencv_or_standard_ultralytics():
    for p in list(REPO.glob("scripts/*.sh")) + list(REPO.glob("deploy/**/*.sh")) + list(REPO.glob("provisioning/*.sh")):
        t = re.sub(r"#.*", "", p.read_text())
        assert not re.search(r"pip\S*\s+(un)?install[^\n]*\b(opencv-python(?!-headless)|ultralytics(?!-))", t), p
