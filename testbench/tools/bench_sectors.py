"""Micro-benchmark: original per-beam scalar loops vs ScanSectors (numpy + cached fixed sectors). x86-64 WSL, NOT Pi 5.
One 'cycle' = what a fusion control tick computes: the fixed avoidance sectors + one person-sector distance."""
import os, math, random, statistics, sys, time
import importlib.util, pathlib
spec = importlib.util.spec_from_file_location("tls", str(pathlib.Path(os.environ.get("AMR_REPO", pathlib.Path(__file__).resolve().parents[2])) / "src/greenhouse_vision/test/test_lidar_sectors.py"))
tls = importlib.util.module_from_spec(spec); spec.loader.exec_module(tls)
from greenhouse_vision.lidar_sectors import ScanSectors
FIXED = tls.FIXED
def pct(v, q): v = sorted(v); return v[min(len(v) - 1, int(q * len(v)))]
for n in (360, 720, 1080):
    scan = tls.make_scan(random.Random(1), n=n); ref = tls.Reference(180.0, scan); new = ScanSectors(math.radians(180.0)); new.update(scan)
    half = math.radians(6.0); res = {}
    for name, fn in (("legacy_loops", lambda b: ([ref.sector_distance(d, h) for d, h in FIXED], ref.person_distance(b, half))),
                     ("ScanSectors", lambda b: ([new.sector_distance(d, h) for d, h in FIXED], new.person_distance(b, half)))):
        for _ in range(20): fn(0.1)
        t = []
        for i in range(400):
            b = math.radians(-30 + (i % 60)); t0 = time.perf_counter(); fn(b); t.append((time.perf_counter() - t0) * 1e3)
        res[name] = (pct(t, .5), pct(t, .95), pct(t, .99))
    print(f"scan {n:4d} beams, {len(FIXED)} fixed sectors + 1 person sector per cycle (ms p50/p95/p99):")
    for k, v in res.items(): print(f"   {k:13s} {v[0]:.3f} / {v[1]:.3f} / {v[2]:.3f}")
    print(f"   speed-up p50 x{res['legacy_loops'][0] / res['ScanSectors'][0]:.1f}")
t = []
for _ in range(200): t0 = time.perf_counter(); new.update(scan); t.append((time.perf_counter() - t0) * 1e3)
print(f"ScanSectors.update() validation per new scan (1080 beams): p50 {pct(t, .5):.3f} ms")
