import os
import subprocess

from amr_diagnostics import provenance


def _git(repo, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid", GIT_CONFIG_GLOBAL=os.devnull)
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, env=env)


def test_clean_then_dirty_checkout(tmp_path):
    _git(tmp_path, "init", "-q")
    (tmp_path / "a.txt").write_text("1")
    _git(tmp_path, "add", "a.txt")
    _git(tmp_path, "commit", "-q", "-m", "init")

    clean = provenance.source_state(tmp_path)
    assert len(clean["git_commit"]) == 40 and clean["git_dirty"] is False and clean["git_dirty_files"] == 0
    assert provenance.quality_flags(clean) == []

    (tmp_path / "a.txt").write_text("2")
    (tmp_path / "new.txt").write_text("x")
    dirty = provenance.source_state(tmp_path)
    assert dirty["git_dirty"] is True and dirty["git_dirty_files"] == 2
    assert dirty["git_describe"].endswith("-dirty")
    assert provenance.quality_flags(dirty) == ["dirty_source"]


def test_not_a_git_checkout_degrades(tmp_path, monkeypatch):
    monkeypatch.delenv("AMR_GIT_COMMIT", raising=False)
    state = provenance.source_state(tmp_path)
    assert state["git_commit"] == "unknown" and state["git_dirty"] is None
    assert provenance.quality_flags(state) == ["source_state_unknown"]
    monkeypatch.setenv("AMR_GIT_COMMIT", "abc123")
    assert provenance.source_state(tmp_path)["git_commit"] == "abc123"


def test_manifest_keeps_legacy_key():
    # research_logger manifests must keep `git_commit` (older analysis scripts read it)
    assert "git_commit" in provenance.source_state()
