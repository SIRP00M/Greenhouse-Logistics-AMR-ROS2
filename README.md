# Greenhouse-Logistics-AMR-ROS2
Autonomous Mobile Robot for Lightweight Logistics in Enclosed Greenhouses using ROS 2 (Jazzy).

Mecanum AMR: camera person detection (YOLO11n NCNN), RPLIDAR C1, Raspberry Pi Pico motor/encoder firmware.

## Layout
| Path | Purpose |
|---|---|
| `src/` | ROS 2 packages (vision, obstacle avoidance, serial bridge, odometry, diagnostics, msgs) |
| `firmware/pico/` | Canonical Pico firmware (not flashed/validated on hardware; `UNCONFIGURED` until CH9 mapping is confirmed) |
| `scripts/amr_env.sh` | Single source of the shell environment (venv + ROS + deps + this workspace). `source scripts/amr_env.sh` |
| `testbench/` | Simulation testbench (mock Pico, virtual drivetrain, replay, regression + safety tests) |
| `deploy/` | Raspberry Pi 5 install / systemd template / health check / rollback; pinned `sllidar_ros2` |
| `provisioning/` | Dev-PC (WSL) setup scripts |
| `requirements/` | Python deps: `base.txt` (shared), `pi5.txt`, `dev.txt`, x86-64 evidence lock |
| `docs/` | Reports, known issues, QoS, workflow, model licence review |
| `calibration/` | Reviewed calibration profiles with provenance (created when real measurements exist) |

The checkout can live anywhere (e.g. `~/Greenhouse-Logistics-AMR-ROS2` on the Pi); no `amr_ws` parent is required.

## Quick start (dev PC: Ubuntu 24.04 x86_64 / WSL)
Every installer defaults to `--plan` (read-only); nothing changes without `--apply`. An existing venv that is incompatible
(GUI OpenCV, standard `ultralytics`, CUDA, ...) is **refused and left untouched**: use a fresh `AMR_VENV` path (default `~/amr_venv`).
```
provisioning/01_install_ros_jazzy.sh                                   # once, sudo
AMR_VENV=$HOME/amr_venv_new provisioning/02_setup_workspace.sh         # PLAN: shows what would happen, changes nothing
AMR_VENV=$HOME/amr_venv_new provisioning/02_setup_workspace.sh --apply # fresh venv + pinned sllidar_ros2 + colcon build
export AMR_VENV=$HOME/amr_venv_new AMR_BUILD_ROOT=$HOME/amr_build_new  # fresh venv; build/install/log kept OUTSIDE the checkout
testbench/tools/colcon_test.sh                                         # build + package tests (exit status = colcon's)
testbench/run_tests.sh                                                 # full simulation suite (records under results/, git-ignored)
deploy/pi5/verify_env.sh --profile dev --with-tests                    # read-only environment check
```
`AMR_BUILD_ROOT` is optional (default: the checkout). Use an empty directory for a validation run without stale artefacts.

## Raspberry Pi 5 (aarch64, Ubuntu 24.04) - do NOT run `provisioning/` there (x86 PC only)
```
deploy/pi5/install.sh                                  # PLAN (default)
deploy/pi5/install.sh --apply --with-tests             # apt + CPU-only venv + pinned sllidar_ros2; --with-tests adds pytest/psutil/rosbag2 for the testbench
   (follow the printed sllidar_ros2 build command once)
deploy/pi5/verify_env.sh --profile pi5 --with-tests    # read-only check of $AMR_VENV
export AMR_BUILD_ROOT=$HOME/amr_build_pi5
testbench/tools/colcon_test.sh && testbench/run_tests.sh
```
If `~/amr_venv` already exists and is refused, install into a new path: `AMR_VENV=$HOME/amr_venv_pi5 deploy/pi5/install.sh --apply --with-tests` and `export` it afterwards.
The service is only touched with `--with-service` (installed, never enabled/started). The 2D.2 hardening is validated on the PC only; **Pi validation is PENDING**.
The camera and the LiDAR are found automatically on any USB port (`camera_device` / `lidar_port` = `auto`); pass a path to override. The Pico is still `pico_port:=/dev/ttyACM0`.
Python environment policy, profiles and migration: `docs/DEPENDENCIES.md`.
See `docs/WORKFLOW.md` for the PC/Pi development workflow and `docs/KNOWN_ISSUES.md` for open items.

Evidence note: files under `docs/` written before Phase 2B cite the original dev PC paths; they are historical records.
