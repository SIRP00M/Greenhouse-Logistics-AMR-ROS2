"""Executable bits, shebangs and line endings of every shell script / text file the deployment depends on."""
import os, subprocess, stat
import pytest
from deploy_helpers import REPO, clean_env

SOURCED_ONLY = {"scripts/amr_env.sh", "scripts/amr_platform.sh"}          # sourced, never executed
SH = sorted(str(p.relative_to(REPO)) for d in ("scripts", "deploy", "testbench", "provisioning") for p in (REPO / d).rglob("*.sh"))
TEXT = sorted(str(p.relative_to(REPO)) for d in ("scripts", "deploy", "testbench", "provisioning", "requirements") for ext in ("*.sh", "*.py", "*.txt", "*.in")
              for p in (REPO / d).rglob(ext) if "__pycache__" not in p.parts)


@pytest.mark.parametrize("f", [f for f in SH if f not in SOURCED_ONLY])
def test_executable_script_has_bash_shebang_and_exec_bit(f):
    p = REPO / f
    assert p.read_text().splitlines()[0] == "#!/usr/bin/env bash", f
    assert os.stat(p).st_mode & stat.S_IXUSR, f"{f} is not executable in this checkout (git update-index --chmod=+x)"


@pytest.mark.parametrize("f", sorted(SOURCED_ONLY))
def test_sourced_only_scripts_are_not_executable(f):
    assert not os.stat(REPO / f).st_mode & stat.S_IXUSR


@pytest.mark.parametrize("f", TEXT)
def test_no_crlf(f):
    assert b"\r" not in (REPO / f).read_bytes(), f"{f} has CR characters (breaks shebangs on Linux)"


def test_git_index_mode_matches_when_tracked():
    """Only meaningful once files are committed: a tracked script must be 100755 in the index (Windows checkouts lose the bit)."""
    r = subprocess.run(["git", "ls-files", "-s", "--", *[f for f in SH if f not in SOURCED_ONLY]], cwd=REPO, capture_output=True, text=True, env=clean_env())
    wrong = [l for l in r.stdout.splitlines() if l.startswith("100644")] if r.returncode == 0 else []
    assert not wrong, "tracked but not executable in the git index:\n" + "\n".join(wrong)
