"""Source provenance for experiment manifests: which revision produced this data, and was it modified?

Read-only git queries with short timeouts; every field degrades to None/"unknown" outside a git checkout
(e.g. an installed, non-symlinked package), where AMR_GIT_COMMIT may supply the revision.
"""

import os
import pathlib
import platform
import subprocess


def _git(args, cwd):
    try:
        return subprocess.run(
            ["git", *args], cwd=cwd, capture_output=True, text=True, timeout=5, check=True,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def source_state(path=None):
    """Return a dict describing the git state of the checkout containing `path` (default: this module)."""
    cwd = str(path or os.environ.get("AMR_REPO") or pathlib.Path(__file__).resolve().parent)
    commit = _git(["rev-parse", "HEAD"], cwd)
    state = {
        "git_commit": commit or os.environ.get("AMR_GIT_COMMIT", "unknown"),
        "git_branch": _git(["rev-parse", "--abbrev-ref", "HEAD"], cwd) if commit else None,
        "git_describe": _git(["describe", "--always", "--dirty"], cwd) if commit else None,
        "git_dirty": None,
        "git_dirty_files": None,
    }
    if commit:
        porcelain = _git(["status", "--porcelain", "--untracked-files=normal"], cwd)
        if porcelain is not None:
            files = [line for line in porcelain.splitlines() if line.strip()]
            state["git_dirty"] = bool(files)
            state["git_dirty_files"] = len(files)
    return state


def host_info():
    return {"host": platform.node(), "arch": platform.machine(), "python": platform.python_version()}


def quality_flags(state):
    """Flags that make a run's provenance weaker; analysis code should surface them."""
    flags = []
    if state.get("git_dirty") is True:
        flags.append("dirty_source")
    if state.get("git_dirty") is None:
        flags.append("source_state_unknown")
    return flags
