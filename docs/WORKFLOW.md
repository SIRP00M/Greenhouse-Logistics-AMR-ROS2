# Dual-host workflow (PC + Raspberry Pi)

GitHub is the shared source of truth. Both hosts develop; neither keeps a permanent private branch.

1. **Branches:** `main` is always known-good. Work on short-lived branches (`feat/<topic>` on the PC, `field/<YYYYMMDD>-<topic>` on the Pi). One writer per branch. Merge to `main` through a pull request after tests pass; delete the branch afterwards.
2. **Known-good runtime:** an annotated tag `runtime-known-good` (moved deliberately) plus dated tags `runtime-YYYYMMDD`. The robot service runs a tag or a clean `main`. Roll back with `deploy/pi5/rollback.sh [--apply] [<ref>]` (refuses on a dirty tree).
3. **Sync rules:** `git pull --ff-only` only; commit or stash before switching host; never edit the same branch on both hosts; do not run on a dirty tree for results that will be kept.
4. **PC -> Pi:** merge to `main`, run `testbench/run_tests.sh` and `testbench/tools/colcon_test.sh`, tag, then on the Pi `git fetch && git checkout <tag>` and rebuild (`python -m colcon build --symlink-install --base-paths src`).
5. **Pi -> PC (field edits):** commit on `field/*`, push, open a PR; the PC runs the suite before merging. Calibration values go to `calibration/*.yaml` with date, measurer, git revision and hardware notes.
6. **Experiment provenance:** every research-logger run writes `manifest.json` with `git_commit`, `git_branch`, `git_describe`, `git_dirty`, `git_dirty_files`, `data_quality_flags` (e.g. `dirty_source`), `host`, `arch`, `profile`, `result_class`. Treat runs flagged `dirty_source` as exploratory.
7. **Raw data stays out of git.** Pull from the Pi to the PC with rsync (never `--delete`):
   `rsync -a --partial <pi-user>@<pi-host>:~/amr_logs/ ~/amr_data/pi/`
8. **Graphify** output is local to each host and git-ignored. Rebuild it only from a clean checkout of the revision you are working on and record the revision next to it (`git rev-parse HEAD > graphify-out/COMMIT`).
9. **Claude Code** is a development tool only. Automatic commit/PR attribution is disabled in `.claude/settings.json` (and must be set in each host's user settings).
