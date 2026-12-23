#!/usr/bin/env bash
# Repeatable testbench runner. Usage: testbench/run_tests.sh [pytest args]
# Writes a SIMULATED run record under $AMR_RESULTS/sim (default: <repo>/results, git-ignored).
# Windows host: powershell testbench\run_tests.ps1
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export AMR_RESULTS="${AMR_RESULTS:-$HERE/../results}"
RUN=$(date -u +%Y%m%dT%H%M%SZ)_testbench_suite
OUT="$AMR_RESULTS/sim/$RUN"; mkdir -p "$OUT"
bash "$HERE/run_env.sh" python - "$OUT" "$@" <<'PY'
import os, sys, subprocess, time, shutil, pathlib
from amr_testbench import runlog
out, args = sys.argv[1], sys.argv[2:]
rec = runlog.RunRecorder("testbench_suite", "sim", {"pytest_args": args}, notes="Software-only testbench run. Not physical evidence.")
shutil.rmtree(rec.dir); rec.dir = pathlib.Path(out); rec.dir.mkdir(parents=True, exist_ok=True)
rec.manifest["run_id"] = rec.dir.name; rec.flush_manifest()
rec.start_resource_sampler([os.getpid()], 1.0)
t = time.time()
r = subprocess.run([sys.executable, "-m", "pytest", "-q", f"--junitxml={out}/junit.xml", *args], cwd=os.getcwd(),
                   stdout=open(f"{out}/pytest.log", "w"), stderr=subprocess.STDOUT)
rec.close("pass" if r.returncode == 0 else "fail", {"pytest_exit": r.returncode, "seconds": round(time.time() - t, 1)})
print(open(f"{out}/pytest.log").read()[-600:]); print("run record:", out); sys.exit(r.returncode)
PY
