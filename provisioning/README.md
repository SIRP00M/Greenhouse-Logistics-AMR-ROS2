# provisioning (dev PC / WSL)
Phase 0/1 scripts, de-hardcoded: paths come from the checkout location, `HOME`, `AMR_VENV`, `AMR_DEPS`.
* `01_install_ros_jazzy.sh` — ROS 2 Jazzy ros-base + tools (needs sudo, Ubuntu 24.04).
* `02_setup_workspace.sh` — venv + pinned sllidar_ros2 + colcon build of this checkout.
* `03_validate.sh`, `04_runtime_baseline.sh` — read-mostly validation / evidence collection (output under `$AMR_RESULTS/provisioning`).
* `apt.versions.x86_64-wsl.txt`, `../requirements/pins-x86_64-wsl.lock.txt` — **x86-64 WSL snapshot only**, evidence not a Pi lock.
Not included (machine-specific, kept outside git): the legacy-snapshot script (`05_legacy_snapshot.sh`) — git history (commit `fd5cad3`) is the legacy snapshot.
