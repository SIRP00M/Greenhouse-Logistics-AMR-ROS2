import json, pytest
from amr_testbench import runlog


@pytest.fixture(autouse=True)
def tmp_results(tmp_path, monkeypatch):
    monkeypatch.setattr(runlog, "RESULTS", tmp_path)


def test_sim_run_manifest_has_provenance_and_versions():
    r = runlog.RunRecorder("unit", "sim", {"k": 1}); r.event("x", "y"); r.close("pass", {"n": 1})
    m = json.loads((r.dir / "manifest.json").read_text())
    assert m["data_provenance"] == "SIMULATED" and m["physical_hardware"] is False and m["outcome"] == "pass"
    assert m["software"]["repo_commit"] and m["config"] == {"k": 1} and "/sim/" in str(r.dir).replace("\\", "/")


def test_simulated_data_cannot_be_filed_as_greenhouse_or_claim_hardware():
    with pytest.raises(ValueError):
        runlog.RunRecorder("x", "greenhouse", hardware=False)
    with pytest.raises(ValueError):
        runlog.RunRecorder("x", "sim", hardware=True)
    with pytest.raises(ValueError):
        runlog.RunRecorder("x", "whatever")


def test_resource_sampler_writes_rows():
    import os, time
    r = runlog.RunRecorder("res", "sim"); r.start_resource_sampler([os.getpid()], 0.1); time.sleep(0.5); r.close("pass")
    rows = (r.dir / "resources.csv").read_text().strip().splitlines()
    assert len(rows) >= 3 and rows[0].startswith("t_unix")
