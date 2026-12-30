"""Detector benchmark on the replay fixture (SIMULATED camera, x86-64 WSL PC; NOT Pi 5 evidence).
Usage: python tools/bench_detector.py LABEL [seconds] [ros param k:=v ...]   (env AMR_REPLAY_* optional)
Same fixture/params before and after changes => comparable. Pi 5 result must be measured on the Pi (PENDING)."""
import json, os, pathlib, statistics, sys, time
sys.path.insert(0, "tests"); sys.path.insert(0, ".")
import ultralytics
from amr_testbench import runlog
from greenhouse_vision_msgs.msg import PersonDetection
from ros_helpers import Bench, Proc

label, secs, extra = sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 60, sys.argv[3:]
repo = pathlib.Path(os.environ.get("AMR_REPO", pathlib.Path(__file__).resolve().parents[2]))
os.environ.setdefault("AMR_REPLAY_SOURCE", str(pathlib.Path(ultralytics.__file__).parent / "assets" / "bus.jpg"))
module = os.environ.get("AMR_DET_MODULE", "amr_testbench.detector_harness")
rec = runlog.RunRecorder("bench_detector_" + label, "sim", {"extra_params": extra, "seconds": secs, "fixture": "ultralytics bus.jpg replay @30fps 640x480",
                         "platform": "WSL2 x86-64 (NOT Raspberry Pi 5)"}, notes="PC timing only")
b = Bench(); b.record(PersonDetection, "/person_detection")
args = [sys.executable, "-m", module, "--ros-args", "-p", f"model_path:={repo}/yolo11n_ncnn_model", "-p", "warmup_runs:=10"]
for e in extra: args += ["-p", e]
p = Proc(args, f"/tmp/bench_{label}.log")
time.sleep(8); rec.start_resource_sampler([p.p.pid], 0.5)
n0 = len(b.msgs["/person_detection"]); t0 = time.monotonic(); time.sleep(secs)
msgs = [(t, m) for t, m in b.msgs["/person_detection"][n0:] if t >= t0]
rec.close("done")
p.interrupt(); b.close()
def q(v, f): v = sorted(v); return round(v[min(len(v) - 1, int(f * len(v)))], 2)
res = {"samples": len(msgs), "fps_measured": round(len(msgs) / secs, 2)}
for name in ("inference_ms", "end_to_end_ms", "frame_age_ms"):
    v = [getattr(m, name) for _, m in msgs]
    res[name] = {"p50": q(v, .5), "p95": q(v, .95), "p99": q(v, .99), "mean": round(statistics.mean(v), 2)}
iv = [msgs[i + 1][0] - msgs[i][0] for i in range(len(msgs) - 1)]
res["publish_interval_s"] = {"p50": q(iv, .5), "p95": q(iv, .95), "p99": q(iv, .99)}
rows = [l.split(",") for l in (rec.dir / "resources.csv").read_text().splitlines()[1:]]
res["proc_cpu_pct_mean(100=1core)"] = round(statistics.mean(float(r[3]) for r in rows), 1)
res["proc_rss_mb_max"] = round(max(float(r[4]) for r in rows), 1)
res["system_cpu_pct_mean"] = round(statistics.mean(float(r[1]) for r in rows), 1)
(rec.dir / "bench_result.json").write_text(json.dumps(res, indent=2)); print(json.dumps(res, indent=2)); print(rec.dir)
