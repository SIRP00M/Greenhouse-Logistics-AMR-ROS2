"""Run manifests: package versions come from the RUNNING interpreter and accept GUI or headless distribution names."""
import importlib.metadata as md, platform, sys
import pytest
from amr_testbench import runlog

OLD_KEYS = {"repo_commit", "repo_dirty", "python", "ros_distro", "kernel", "numpy", "opencv-python", "ultralytics", "ncnn", "torch", "sllidar_ros2"}


def fake(monkeypatch, installed):
    def version(name):
        if name in installed: return installed[name]
        raise md.PackageNotFoundError(name)
    monkeypatch.setattr(runlog.importlib.metadata, "version", version)


@pytest.mark.parametrize("installed,cv,ul", [
    ({"opencv-python": "4.9", "ultralytics": "8.4"}, ["opencv-python==4.9"], ["ultralytics==8.4"]),
    ({"opencv-python-headless": "5.1", "ultralytics-opencv-headless": "8.4.251"}, ["opencv-python-headless==5.1"], ["ultralytics-opencv-headless==8.4.251"]),
    ({"opencv-python": "4.9", "opencv-python-headless": "4.9", "ultralytics": "8.4", "ultralytics-opencv-headless": "8.4"},
     ["opencv-python==4.9", "opencv-python-headless==4.9"], ["ultralytics==8.4", "ultralytics-opencv-headless==8.4"]),
    ({}, [], [])], ids=["gui", "headless", "duplicate-visible", "absent"])
def test_manifest_keys_for_every_distribution_layout(monkeypatch, installed, cv, ul):
    fake(monkeypatch, installed); v = runlog.software_versions()
    assert OLD_KEYS <= set(v), "existing manifest keys must be preserved"
    assert v["opencv-python_distributions"] == cv and v["ultralytics_distributions"] == ul
    assert v["opencv-python"] == (installed.get("opencv-python") or installed.get("opencv-python-headless"))
    assert v["ultralytics"] == (installed.get("ultralytics") or installed.get("ultralytics-opencv-headless"))


def test_arch_profile_and_interpreter_are_recorded(monkeypatch):
    monkeypatch.setenv("AMR_ENV_PROFILE", "pi5")
    v = runlog.software_versions()
    assert v["arch"] == platform.machine() and v["env_profile"] == "pi5"
    assert v["python_executable"] == sys.executable and v["python_prefix"] == sys.prefix
    monkeypatch.delenv("AMR_ENV_PROFILE"); assert runlog.software_versions()["env_profile"] == "unspecified"


def test_versions_come_from_the_running_interpreter():
    import numpy, torch
    v = runlog.software_versions()
    assert v["numpy"] == numpy.__version__ and v["torch"] == torch.__version__ and v["opencv-python"] and v["ultralytics"]
    assert v["opencv-python_distributions"] and len(v["opencv-python_distributions"]) == 1, v["opencv-python_distributions"]


def test_simulated_class_cannot_claim_hardware_provenance():
    with pytest.raises(ValueError):
        runlog.RunRecorder("x", "sim", hardware=True)
    with pytest.raises(ValueError):
        runlog.RunRecorder("x", "greenhouse", hardware=False)
