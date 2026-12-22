import csv, threading, time
from amr_diagnostics import system_metrics as sm
from amr_diagnostics.bounded_writer import BoundedCsvWriter


def test_submit_never_blocks_and_drops_when_full(tmp_path):
    w = BoundedCsvWriter(str(tmp_path), max_rows=10)
    w.declare("s", ["a"])
    gate = threading.Event()
    real = w._writers["s"]

    class Slow:
        def writerow(self, row):
            gate.wait(5)
            real.writerow(row)
    w._writers["s"] = Slow()
    t0 = time.monotonic()
    results = [w.submit("s", [i]) for i in range(1000)]
    assert time.monotonic() - t0 < 0.5           # caller never waited for the stalled writer
    assert w.dropped >= 1000 - 12 and results.count(True) <= 12
    assert w.depth() <= 10                       # memory bounded
    gate.set(); w.close()
    rows = list(csv.reader(open(tmp_path / "s.csv")))
    assert len(rows) - 1 == w.written


def test_all_rows_written_when_not_overloaded(tmp_path):
    w = BoundedCsvWriter(str(tmp_path), max_rows=100)
    w.declare("s", ["a"])
    for i in range(50):
        w.submit("s", [i]); time.sleep(0.001)
    w.close()
    assert w.dropped == 0 and len(list(csv.reader(open(tmp_path / "s.csv")))) == 51


def test_cpu_percent_and_throttle_decode():
    assert sm.cpu_percent((100, 50), (200, 100)) == 50.0
    assert sm.cpu_percent(None, (1, 1)) is None
    flags = sm.decode_throttled(0x50005)
    assert flags["undervoltage_now"] and flags["throttled_now"] and flags["undervoltage_occurred"]
    assert not flags["freq_capped_now"]


def test_readers_degrade_gracefully(tmp_path):
    assert sm.read_cpu_temp_c(str(tmp_path / "missing")) is None
    assert sm.read_cpu_freq_mhz(str(tmp_path / "missing")) is None
    assert sm.read_meminfo(str(tmp_path / "missing")) is None
    assert sm.read_cpu_times(str(tmp_path / "missing")) is None
    assert sm.read_throttled() is None or isinstance(sm.read_throttled(), int)


def test_live_proc_readers_on_linux():
    mem = sm.read_meminfo()
    assert mem and mem["mem_used_mb"] > 0
    assert sm.read_cpu_times() is not None
