"""Research run logging: manifest + CSV metrics, with provenance and strict class separation.
Result classes: sim | bench | greenhouse. The testbench itself may only write sim (or bench when physical hardware is attached)."""
import csv, datetime, importlib.metadata, json, os, pathlib, platform, subprocess, sys, threading, time

REPO = pathlib.Path(os.environ.get("AMR_REPO", pathlib.Path(__file__).resolve().parents[2]))
RESULTS = pathlib.Path(os.environ.get("AMR_RESULTS", REPO / "results"))   # git-ignored
CLASSES = ("sim", "bench", "greenhouse")


def _sh(cmd, cwd=None):
    try:
        return subprocess.check_output(cmd, cwd=cwd, text=True, stderr=subprocess.DEVNULL, timeout=10).strip()
    except Exception:
        return None


def _dist_version(*names):
    """(distribution name, version) of the first of `names` installed in the RUNNING interpreter, else (None, None)."""
    for n in names:
        try:
            return n, importlib.metadata.version(n)
        except importlib.metadata.PackageNotFoundError:
            continue
    return None, None


# manifest key -> distribution names that can provide it (GUI/standard first, then the headless builds used on the Pi/PC profiles)
_DIST_ALIASES = {"opencv-python": ("opencv-python", "opencv-python-headless"),
                 "ultralytics": ("ultralytics", "ultralytics-opencv-headless")}


def software_versions():
    v = {"repo_commit": _sh(["git", "rev-parse", "HEAD"], REPO), "repo_dirty": bool(_sh(["git", "status", "--porcelain"], REPO)),
         "python": platform.python_version(), "ros_distro": os.environ.get("ROS_DISTRO"), "kernel": platform.release(),
         "arch": platform.machine(), "env_profile": os.environ.get("AMR_ENV_PROFILE", "unspecified"),
         "python_executable": sys.executable, "python_prefix": sys.prefix}
    for pkg in ("numpy", "ncnn", "torch"):
        v[pkg] = _dist_version(pkg)[1]
    for key, names in _DIST_ALIASES.items():              # same manifest keys as before, whichever distribution provides them
        found = [(n, ver) for n, ver in (_dist_version(n) for n in names) if n]
        v[key] = found[0][1] if found else None
        v[key + "_distributions"] = [f"{n}=={ver}" for n, ver in found]     # more than one entry = duplicate providers (a defect)
    v["sllidar_ros2"] = _sh(["git", "rev-parse", "HEAD"], pathlib.Path(os.environ.get("AMR_DEPS", pathlib.Path.home() / "amr_deps")) / "src/sllidar_ros2")
    return v


class RunRecorder:
    def __init__(self, name, result_class="sim", config=None, hardware=False, notes=""):
        if result_class not in CLASSES:
            raise ValueError(result_class)
        if result_class == "greenhouse" and not hardware:
            raise ValueError("greenhouse results require hardware=True; simulated data can never be filed as field data")
        if result_class == "sim" and hardware:
            raise ValueError("sim results cannot claim physical hardware")
        self.t0 = time.time()
        self.run_id = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + name
        self.dir = RESULTS / result_class / self.run_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.manifest = {"run_id": self.run_id, "name": name, "result_class": result_class, "started_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                         "data_provenance": "SIMULATED" if result_class == "sim" else ("PHYSICAL_BENCH" if result_class == "bench" else "PHYSICAL_FIELD"),
                         "physical_hardware": hardware, "config": config or {}, "software": software_versions(),
                         "host": {"machine": platform.node(), "cpus": os.cpu_count()}, "notes": notes}
        self._files = {}; self._sampler = None; self._stop = threading.Event()
        self.flush_manifest()

    def flush_manifest(self):
        (self.dir / "manifest.json").write_text(json.dumps(self.manifest, indent=2))

    def csv(self, name, header):
        f = open(self.dir / f"{name}.csv", "w", newline=""); w = csv.writer(f); w.writerow(header); self._files[name] = (f, w); return w

    def event(self, kind, detail=""):
        if "events" not in self._files:
            self.csv("events", ["t_unix", "kind", "detail"])
        self._files["events"][1].writerow([f"{time.time():.6f}", kind, detail])

    def start_resource_sampler(self, pids=(), period=0.5):
        w = self.csv("resources", ["t_unix", "cpu_total_pct", "mem_used_mb", "proc_cpu_pct", "proc_rss_mb"])
        def cpu():
            a = list(map(int, open("/proc/stat").readline().split()[1:])); return sum(a), a[3] + a[4]
        def proc(pid):
            try:
                s = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()
                rss = int(open(f"/proc/{pid}/statm").read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 2**20
                return int(s[11]) + int(s[12]), rss
            except Exception:
                return 0, 0.0
        def loop():
            pt, pi = cpu(); pp = sum(proc(p)[0] for p in pids); tick = os.sysconf("SC_CLK_TCK")
            while not self._stop.wait(period):
                t, i = cpu(); mem = {l.split(":")[0]: int(l.split()[1]) for l in open("/proc/meminfo")}
                cp = sum(proc(p)[0] for p in pids); rss = sum(proc(p)[1] for p in pids)
                w.writerow([f"{time.time():.3f}", f"{100 * (1 - (i - pi) / max(t - pt, 1)):.1f}", f"{(mem['MemTotal'] - mem['MemAvailable']) / 1024:.0f}",
                            f"{100 * (cp - pp) / tick / period:.1f}", f"{rss:.1f}"])
                pt, pi, pp = t, i, cp
        self._sampler = threading.Thread(target=loop, daemon=True); self._sampler.start()

    def close(self, outcome, summary=None):
        self._stop.set()
        if self._sampler: self._sampler.join(2)
        for f, _ in self._files.values(): f.close()
        self.manifest.update({"ended_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "duration_s": round(time.time() - self.t0, 3),
                              "outcome": outcome, "summary": summary or {}})
        self.flush_manifest()
