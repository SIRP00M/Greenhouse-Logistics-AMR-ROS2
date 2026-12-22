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

## Quick start (dev PC / WSL)
```
provisioning/01_install_ros_jazzy.sh      # once, sudo
provisioning/02_setup_workspace.sh        # venv, pinned sllidar_ros2, colcon build
source scripts/amr_env.sh
testbench/run_tests.sh                    # full simulation suite (records under results/, git-ignored)
testbench/tools/colcon_test.sh            # package tests
```
## Raspberry Pi 5
`deploy/pi5/install.sh --plan` (prints the plan), then `--apply`. ARM64 behaviour is **PENDING Pi validation**.
See `docs/WORKFLOW.md` for the PC/Pi development workflow and `docs/KNOWN_ISSUES.md` for open items.

Evidence note: files under `docs/` written before Phase 2B cite the original dev PC paths; they are historical records.
