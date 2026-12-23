#!/usr/bin/env python3
"""Environment checks for the AMR Python environment (stdlib only).

  amr_envcheck.py preflight --venv DIR      run by the SYSTEM python before any pip action: is an EXISTING venv safe to reuse?
  amr_envcheck.py verify --profile P        run by the venv python: is the installed environment what the profile promises?
  amr_envcheck.py pipcheck --rc N --allow F stdin = output of `pip check`; fail on anything that is not an accepted known line

Nothing here installs, uninstalls, deletes or modifies anything.  Exit 0 = no FAIL.
"""
import argparse, glob, importlib.metadata as md, os, platform, re, sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PROFILE_ARCH = {"pi5": "aarch64", "dev": "x86_64"}
OPENCV_OK = "opencv-python-headless"
ULTRALYTICS_OK = "ultralytics-opencv-headless"
NVIDIA_ALLOWED = {"nvidia-ml-py"}            # tiny pure-python NVML binding pulled in by ultralytics; no CUDA runtime


def norm(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def is_opencv(n):
    return n.startswith("opencv")


def is_cuda_pkg(n):
    return (n.startswith(("nvidia-", "cuda-")) or n == "triton") and n not in NVIDIA_ALLOWED


def read_meta(path):
    """(name, version) of a *.dist-info / *.egg-info directory or file, or None if unreadable/invalid."""
    for f in ("METADATA", "PKG-INFO"):
        p = Path(path) / f if Path(path).is_dir() else Path(path)
        try:
            text = p.read_text(errors="replace")
        except OSError:
            continue
        name = re.search(r"^Name:\s*(\S+)", text, re.M)
        ver = re.search(r"^Version:\s*(\S+)", text, re.M)
        if name:
            return norm(name.group(1)), (ver.group(1) if ver else "")
    return None


# ------------------------------------------------------------------ preflight
def venv_dists(venv):
    out, seen = [], set()
    for sp in sorted({os.path.realpath(x) for x in glob.glob(str(Path(venv) / "lib*" / "python3*" / "site-packages"))}):   # lib64 -> lib symlink
        for d in sorted(glob.glob(sp + "/*.dist-info") + glob.glob(sp + "/*.egg-info")):
            m = read_meta(d)
            if m and m not in seen:
                seen.add(m); out.append(m)
    return out


def venv_conflicts(dists):
    """Distributions that make a venv incompatible with the pinned CPU-only / single-provider layout."""
    bad = []
    for n, v in dists:
        if is_opencv(n) and n != OPENCV_OK:
            bad.append(f"{n} {v}: second/GUI OpenCV provider (only {OPENCV_OK} is allowed)")
        elif n == "ultralytics":
            bad.append(f"{n} {v}: standard distribution pulls the GUI OpenCV; use {ULTRALYTICS_OK}")
        elif is_cuda_pkg(n):
            bad.append(f"{n} {v}: CUDA/NVIDIA wheel (CPU-only environment required)")
        elif n in ("torch", "torchvision") and not v.endswith("+cpu"):
            bad.append(f"{n} {v}: not a +cpu build")
    return bad


def preflight(venv):
    v = Path(venv)
    if not v.exists():
        print(f"venv {v}: absent (will be created)"); return 0
    if v.is_dir() and not any(v.iterdir()):
        print(f"venv {v}: empty directory (will be used)"); return 0
    problems = []
    cfg = v / "pyvenv.cfg"
    if not cfg.is_file():
        problems.append("not a virtual environment (no pyvenv.cfg) but not empty")
    else:
        kv = dict(re.findall(r"^\s*([\w-]+)\s*=\s*(.*?)\s*$", cfg.read_text(), re.M))
        if kv.get("include-system-site-packages", "false").lower() != "true":
            problems.append("created WITHOUT --system-site-packages: ROS python modules (rclpy, tf2_ros) are not visible")
        vv = re.match(r"(\d+\.\d+)", kv.get("version", kv.get("version_info", "")))
        mine = f"{sys.version_info.major}.{sys.version_info.minor}"
        if vv and vv.group(1) != mine:
            problems.append(f"python {vv.group(1)} differs from system python {mine}")
        if not (v / "bin" / "python").exists():
            problems.append("bin/python missing")
        problems += venv_conflicts(venv_dists(venv))
    if not problems:
        print(f"venv {v}: compatible, will be reused"); return 0
    print(f"ABORT: existing environment {v} is not compatible with the pinned layout:", file=sys.stderr)
    for p in problems:
        print(f"  - {p}", file=sys.stderr)
    print("Nothing was changed. Do NOT fix it in place; create a new one and keep the old one as a fallback:\n"
          f"  AMR_VENV={v}_new bash scripts/install_python_deps.sh --profile <pi5|dev> --apply\n"
          "then point AMR_VENV at it (see docs/DEPENDENCIES.md, 'Migration').", file=sys.stderr)
    return 3


# ------------------------------------------------------------------ verify
class Report:
    def __init__(self):
        self.failed = 0

    def ok(self, tag, msg):
        print(f"OK   {tag}: {msg}")

    def bad(self, tag, msg):
        self.failed += 1; print(f"FAIL {tag}: {msg}")

    def check(self, tag, cond, msg):
        (self.ok if cond else self.bad)(tag, msg)


def under(path, prefix):
    return os.path.realpath(path).startswith(os.path.realpath(prefix) + os.sep)


def constraint_lines(*names):
    for n in names:
        for line in (REPO / "requirements" / n).read_text().splitlines():
            line = line.split("#")[0].strip()
            if line and not line.startswith("-"):
                yield line


def verify(profile, venv, system_version, with_tests=False):
    r = Report()
    arch = platform.machine()
    r.check("profile-arch", PROFILE_ARCH[profile] == arch, f"profile {profile} expects {PROFILE_ARCH[profile]}, machine is {arch}")
    # interpreter / venv identity
    r.check("interpreter", os.path.realpath(sys.prefix) == os.path.realpath(venv) and sys.prefix != sys.base_prefix,
            f"sys.prefix={sys.prefix} (expected venv {venv})")
    r.check("python-version", f"{sys.version_info.major}.{sys.version_info.minor}" == system_version,
            f"python {sys.version.split()[0]} vs system python {system_version}")
    cfg = Path(sys.prefix) / "pyvenv.cfg"
    flag = re.search(r"^include-system-site-packages\s*=\s*(\w+)", cfg.read_text(), re.M) if cfg.is_file() else None
    r.check("system-site-packages", bool(flag and flag.group(1).lower() == "true") and any("dist-packages" in p for p in sys.path),
            "venv sees system site-packages (needed for rclpy/tf2_ros)")
    # installed distributions
    dists = {}
    for d in md.distributions():
        n = d.metadata["Name"]
        if n:
            dists.setdefault(norm(n), d.version)
    # constraint files (single source of truth for pins)
    try:
        from packaging.requirements import Requirement
        for line in constraint_lines("constraints-cpu.txt", f"constraints-{arch}.txt"):
            req = Requirement(line)
            have = dists.get(norm(req.name))
            r.check("constraint", have is not None and req.specifier.contains(have, prereleases=True),
                    f"{req.name}{req.specifier} installed={have}")
    except ImportError:
        r.bad("constraint", "python 'packaging' is not importable (requirements/base.txt installs it)")
    except OSError as e:
        r.bad("constraint", f"cannot read constraint files for {arch}: {e}")
    # CPU-only torch
    try:
        import torch
        r.check("torch-cpu", str(torch.__version__).endswith("+cpu") and not torch.version.cuda and not torch.cuda.is_available()
                and under(torch.__file__, sys.prefix), f"torch {torch.__version__} cuda={torch.version.cuda} from {torch.__file__}")
    except Exception as e:
        r.bad("torch-cpu", f"cannot import torch: {e!r}")
    cuda = sorted(n for n in dists if is_cuda_pkg(n))
    r.check("no-cuda-wheels", not cuda, f"CUDA/NVIDIA distributions: {cuda or 'none'} (nvidia-ml-py tolerated: no CUDA runtime)")
    # exactly one OpenCV provider and one Ultralytics distribution
    cv = sorted(n for n in dists if is_opencv(n))
    r.check("opencv-providers", cv == [OPENCV_OK], f"{cv} (exactly [{OPENCV_OK}])")
    try:
        import cv2
        r.check("cv2-origin", under(cv2.__file__, sys.prefix) and dists.get(OPENCV_OK, "").startswith(cv2.__version__),
                f"cv2 {cv2.__version__} from {cv2.__file__} (dist {dists.get(OPENCV_OK)})")
    except Exception as e:
        r.bad("cv2-origin", f"cannot import cv2: {e!r}")
    ul = sorted(n for n in dists if n in ("ultralytics", ULTRALYTICS_OK))
    r.check("ultralytics-dist", ul == [ULTRALYTICS_OK], f"{ul} (exactly [{ULTRALYTICS_OK}])")
    for mod in ("rclpy", "tf2_ros", "serial", "ncnn", "ultralytics"):
        try:
            m = __import__(mod)
            origin = os.path.realpath(getattr(m, "__file__", "") or "")
            r.check(f"import-{mod}", bool(origin), f"{mod} from {origin}")
            if mod == "ultralytics":
                r.check("ultralytics-origin", under(m.__file__, sys.prefix), f"ultralytics {m.__version__} must come from the venv")
        except Exception as e:
            r.bad(f"import-{mod}", repr(e))
    if with_tests:                                     # what testbench/run_tests.sh needs
        for mod, tag in (("pytest", "test-pytest"), ("psutil", "test-psutil"), ("rosbag2_interfaces.srv", "test-rosbag2")):
            try:
                __import__(mod); r.ok(tag, f"{mod} importable")
            except Exception as e:
                r.bad(tag, f"{mod}: {e!r}")
    return r.failed


# ------------------------------------------------------------------ pip check
def pipcheck(rc, allow_file, text):
    allow = {l.strip() for l in Path(allow_file).read_text().splitlines() if l.strip() and not l.startswith("#")}
    lines = [l.rstrip() for l in text.splitlines() if l.strip()]
    known = [l for l in lines if l in allow]
    other = [l for l in lines if l not in allow and l != "No broken requirements found."]
    for l in known:
        print(f"KNOWN system-package exception (documented in {allow_file}): {l}")
    for l in other:
        print(f"FAIL pip-check: {l}")
    if rc != 0 and not known and not other:
        print(f"FAIL pip-check: pip check exited {rc} without any recognisable output (pip failed?)"); return 1
    if rc not in (0, 1):
        print(f"FAIL pip-check: unexpected exit status {rc}"); return 1
    if other:
        return 1
    if rc == 1 and not known:
        print("FAIL pip-check: exit 1 but nothing accepted explains it"); return 1
    print(f"OK   pip-check: exit {rc}, {len(known)} known exception(s), no unexpected output")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("preflight"); p.add_argument("--venv", required=True)
    p = sub.add_parser("verify"); p.add_argument("--profile", required=True, choices=sorted(PROFILE_ARCH))
    p.add_argument("--venv", required=True); p.add_argument("--system-python-version", required=True); p.add_argument("--with-tests", action="store_true")
    p = sub.add_parser("pipcheck"); p.add_argument("--rc", type=int, required=True); p.add_argument("--allow", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "preflight":
        return preflight(a.venv)
    if a.cmd == "verify":
        return 1 if verify(a.profile, a.venv, a.system_python_version, a.with_tests) else 0
    return pipcheck(a.rc, a.allow, sys.stdin.read())


if __name__ == "__main__":
    sys.exit(main())
