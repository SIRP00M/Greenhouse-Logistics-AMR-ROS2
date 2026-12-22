# Rollback: what it does and does not do

`deploy/pi5/rollback.sh [--apply] [<ref>]` moves the checkout to a known-good git revision (default tag `runtime-known-good`).

**Does**
* refuses on a dirty working tree or unknown ref (nothing changes);
* without `--apply` only prints the plan;
* with `--apply`: stops `amr.service` using `sudo -n` (never prompts) and **aborts before touching the checkout** if the active service cannot be stopped; then `git checkout --detach <ref>`.

**Does not**
* rebuild: `build/` and `install/` still belong to the newer revision until you run `python -m colcon build --symlink-install --base-paths src` (with `--symlink-install` old and new files can mix until then);
* restart the service, or touch processes started by hand;
* delete untracked or ignored files (they stay and may shadow the old revision);
* roll back the Python venv, the pinned sllidar_ros2 checkout, systemd unit, calibration files, or the firmware already flashed on the Pico;
* exist as an automatic safety net: the tag `runtime-known-good` is created by the Owner; before it exists use an explicit commit (pre-Phase-1.5 code is `fd5cad3`).

Validated on the PC with mocked `sudo`/`systemctl` in throw-away repositories (`testbench/tests/test_deploy_scripts.py`). Never executed on a Raspberry Pi.
