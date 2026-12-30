# Known issues and findings (updated at the end of Phase 1.5)

Legend: FIXED = changed in production code and covered by a test (simulation evidence only unless stated). HW = needs hardware validation. OPEN = not fixed.

| # | Finding | Status after Phase 1.5 | Evidence |
|---|---|---|---|
| K1 | Firmware pin maps conflicted with the Owner-confirmed wiring | FIXED in `firmware/pico/main_manual_auto.py` (pins per Owner table). **HW**: not flashed, wiring never exercised | tests/test_firmware_static.py (pin table), docs/FIRMWARE_CHANGES.md |
| K2 | `main_manual_auto.py` SyntaxError | FIXED (file rewritten from the syntactically valid `auto_and_manual_control.py`) | py_compile + test_firmware_static |
| K3 | Two firmwares with inverted CH9 AUTO/MANUAL meaning | FIXED by design: `MODE_SWITCH_CONFIRMED=False` => mode `UNCONFIGURED`, motors 0 in every CH9 position until the Owner confirms the mapping. **HW/Owner decision pending** | test_firmware_sim.py |
| K4 | Fusion follower: no zero Twist on SIGINT (RCLError) | FIXED: `safe_run.run_node` publishes the stop command x3 + flush while the context is valid. Applies to fusion, both legacy followers, obstacle avoidance, bridge, odometry, logger | tests: `test_shutdown_publishes_zero_command[SIGINT/SIGTERM]`, `test_avoidance_shutdown_publishes_zero_command[...]` (the former strict xfail now passes as a normal test) |
| K5 | Bridge had no Pico-liveness detection | FIXED: PING after 0.3 s silence, LINK_FAULT after 1.0 s (STOP, command dropped, no MOTOR), reconnect with back-off, no stale replay, `/pico_status`. Firmware-side watchdog is separate and **HW unverified** | test_pico_silent_enters_fault..., test_recovery_never_replays_stale_command, test_serial_port_disappears..., test_unconfigured_mode_never_drives |
| K6 | Detector silent after camera death | FIXED: CameraState machine, bounded exponential back-off, `/camera_status`, optional `exit_on_camera_failure`, stale-frame skip. Real V4L2 failure modes **HW unverified** | test_integration_detector_replay.py (camera death/recovery) |
| K7 | Launch required RViz (GUI) | FIXED: headless `greenhouse_amr.launch.py` uses `sllidar_c1_launch.py`; RViz only in `visualization.launch.py`; `simulation.launch.py` for tests. Also fixed silently-ignored params (`serial_port`->`port`, `conf`->`confidence`, float `camera_fps`) | tests/test_headless_launch.py (sensor drivers NOT hardware-verified) |
| K8 | Entry-point shebang `/usr/bin/python3` | Provisioning fix (`python -m colcon build`); documented in deploy/pi5/install.sh | - |
| K9 | `colcon test` collected 0 tests | FIXED: `extras_require={'test': ['pytest']}` in all packages (`tests_require` is rejected by the pinned setuptools) + in-package tests; colcon now runs 5 test files | `colcon test-result`: 61 tests, 0 failures |
| K10 | Hardcoded `/home/poom/...` model path | FIXED: `resolve_model_path()` (param -> `$AMR_MODEL_PATH` -> repo -> cwd -> `~/amr_models` -> `/opt/amr/models`) | person_detector_node.py |
| K11 | flake8/pep257 failures in pico_motor_bridge | FIXED for the bridge package (quote style waived with a file-level noqa, tabs removed). Other packages not re-linted | colcon test |
| K12 | Undeclared dependencies | PARTLY FIXED: package.xml exec/test deps added; `requirements/{pi5,dev,gpu-server}.txt` | package.xml, requirements/ |
| K13 | All-`inf` scan => avoidance stops | Unchanged (fails safe), documented | test_avoidance_all_no_return... |
| K14 | Real camera path untested | OPEN (HW) | - |
| K15 | Odometry integrated a phantom jump after Pico reboot / ENC_RESET | FIXED: `max_delta_ticks` guard (4000, also in `encoder_velocity`) re-baselines with a warning. Value is a plausibility bound, not a calibration | test_encoder_counter_jump_does_not_teleport_pose, test_pico_reset |
| K17 | Wheel values in ROS/firmware were guesses (1800 ticks, right motors not reversed) | FIXED from the 2026-12-26 measurements. **HW**: merged firmware never flashed | test_firmware_*, test_pico_pio |
| K16 | `ros2 launch` + Ctrl-C delivers SIGINT twice to children; nodes died with KeyboardInterrupt inside `destroy_node` | FIXED by `run_node` (signals only set a flag) | test_headless_launch |

## Remaining open (see report §Remaining Known Issues)
* Pi 5 performance, thermal, undervoltage, camera/LiDAR/USB behaviour: PENDING, never measured.
* Firmware: CH9 mapping and WDT unverified. Ticks/rev and polarity were measured with the calibration scripts, not yet with the merged firmware.
* `hfov` / camera bearing and `lidar_angle_offset_deg=180` are inherited, not re-verified.
* Odometry yaw/scale accuracy unvalidated (simulation only).
