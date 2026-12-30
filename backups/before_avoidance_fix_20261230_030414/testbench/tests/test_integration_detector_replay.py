"""ORIGINAL person_detector node + replayed camera (SIMULATED camera). Uses Ultralytics' bundled public sample image
bus.jpg (NOT a greenhouse image); numbers are PC-CPU timings, never Pi 5 or field performance."""
import os, pathlib, sys, time, pytest
import ultralytics
from greenhouse_vision_msgs.msg import PersonDetection
from ros_helpers import Bench, Proc, wait_for

REPO = pathlib.Path(os.environ.get("AMR_REPO", pathlib.Path(__file__).resolve().parents[2]))
BUS = pathlib.Path(ultralytics.__file__).parent / "assets" / "bus.jpg"
LOGDIR = pathlib.Path("/tmp/amr_testbench_logs"); LOGDIR.mkdir(exist_ok=True)


def start(request, **env):
    e = dict(os.environ, **{k: str(v) for k, v in env.items()})
    os.environ.update({k: str(v) for k, v in env.items()})
    return Proc([sys.executable, "-m", "amr_testbench.detector_harness", "--ros-args", "-p", f"model_path:={REPO}/yolo11n_ncnn_model",
                 "-p", "warmup_runs:=3", "-p", "device:=/dev/video0"], LOGDIR / f"det_{request.node.name}.log")


def test_detects_person_in_replayed_frames_and_reports_metrics(request):
    assert BUS.exists()
    b = Bench(); b.record(PersonDetection, "/person_detection")
    p = start(request, AMR_REPLAY_SOURCE=BUS)
    try:
        assert wait_for(lambda: len(b.msgs["/person_detection"]) >= 10, 60), "no detections published"
        m = b.last("/person_detection")
        assert m.detected and m.person_count >= 1 and 0.35 <= m.confidence <= 1.0
        assert -1.0 <= m.horizontal_error <= 1.0 and 0 < m.area_ratio < 1 and m.frame_width == 640 and m.frame_height == 480
        assert m.detector_fps > 1 and m.inference_ms > 0 and m.end_to_end_ms >= m.inference_ms
    finally:
        os.environ.pop("AMR_REPLAY_SOURCE", None); p.interrupt(); b.close()


def test_blank_frames_report_no_person(request):
    b = Bench(); b.record(PersonDetection, "/person_detection")
    p = start(request, AMR_REPLAY_SOURCE="blank")
    try:
        assert wait_for(lambda: len(b.msgs["/person_detection"]) >= 5, 60)
        assert all(not m.detected for _, m in b.msgs["/person_detection"])
    finally:
        os.environ.pop("AMR_REPLAY_SOURCE", None); p.interrupt(); b.close()


def _status(b):
    m = b.last("/camera_status")
    return {k.key: k.value for k in m.values} if m else {}


def test_camera_glitch_is_recovered_and_reported(request):
    """K6: the camera 'dies' 5 s after each (re)open. The node must report RECOVERING via /camera_status, re-open
    the device with bounded back-off, resume detections, and keep running (no busy loop, no crash)."""
    from diagnostic_msgs.msg import DiagnosticStatus
    b = Bench(); b.record(PersonDetection, "/person_detection"); b.record(DiagnosticStatus, "/camera_status")
    p = start(request, AMR_REPLAY_SOURCE=BUS, AMR_REPLAY_FAIL_AFTER_S=5)
    try:
        assert wait_for(lambda: len(b.msgs["/person_detection"]) >= 3, 60)
        assert wait_for(lambda: int(_status(b).get("reconnect_count", 0)) >= 1, 40), f"no recovery reported: {_status(b)}"
        n = len(b.msgs["/person_detection"])
        assert wait_for(lambda: len(b.msgs["/person_detection"]) > n + 5, 30), "detections did not resume after recovery"
        assert p.alive()
    finally:
        os.environ.pop("AMR_REPLAY_SOURCE", None); os.environ.pop("AMR_REPLAY_FAIL_AFTER_S", None); p.interrupt(); b.close()


def test_camera_unplugged_stops_detections_and_reports_failure(request):
    """K6: device gone for good. Detections stop (followers time out and stop), status goes non-OK, the node does not
    spin (CPU bounded) and keeps retrying with back-off; it stays alive for supervision unless exit_on_camera_failure."""
    from diagnostic_msgs.msg import DiagnosticStatus
    b = Bench(); b.record(PersonDetection, "/person_detection"); b.record(DiagnosticStatus, "/camera_status")
    p = start(request, AMR_REPLAY_SOURCE=BUS, AMR_REPLAY_DEAD_AFTER_S=12)
    try:
        assert wait_for(lambda: len(b.msgs["/person_detection"]) >= 3, 60)
        assert wait_for(lambda: _status(b).get("state") in ("RECOVERING", "FAILED"), 40), f"status stayed {_status(b)}"
        assert wait_for(lambda: time.monotonic() - b.msgs["/person_detection"][-1][0] > 3.0, 20), "detections must stop"
        assert p.alive()
        import psutil
        proc = psutil.Process(p.p.pid); proc.cpu_percent(None); time.sleep(3)
        assert proc.cpu_percent(None) < 60, "retry loop is busy-spinning"
    finally:
        os.environ.pop("AMR_REPLAY_SOURCE", None); os.environ.pop("AMR_REPLAY_DEAD_AFTER_S", None); p.interrupt(); b.close()


def test_camera_failure_exits_when_configured(request):
    """exit_on_camera_failure lets a supervisor (systemd) restart the node: exit code 2 after the recovery budget."""
    e = dict(AMR_REPLAY_SOURCE=BUS, AMR_REPLAY_DEAD_AFTER_S=10)
    os.environ.update({k: str(v) for k, v in e.items()})
    p = Proc([sys.executable, "-m", "amr_testbench.detector_harness", "--ros-args", "-p", f"model_path:={REPO}/yolo11n_ncnn_model",
              "-p", "warmup_runs:=3", "-p", "device:=/dev/video0", "-p", "exit_on_camera_failure:=true", "-p", "camera_max_recovery_attempts:=2",
              "-p", "camera_retry_initial_s:=0.3", "-p", "camera_retry_max_s:=0.5"], LOGDIR / f"det_{request.node.name}.log")
    try:
        assert wait_for(lambda: not p.alive(), 90), "node did not exit after exhausting its recovery attempts"
        assert p.p.returncode == 2
    finally:
        os.environ.pop("AMR_REPLAY_SOURCE", None); os.environ.pop("AMR_REPLAY_DEAD_AFTER_S", None); p.kill()
