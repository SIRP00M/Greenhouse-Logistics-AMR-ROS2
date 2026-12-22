# AMR testbench (Phase 1) - how it works and what it can / cannot prove

Location `G:\AMR-Development\testbench` (pure Python, runs inside WSL with the AMR env). Production repo is untouched.

## Run
`powershell G:\AMR-Development\testbench\run_tests.ps1 [pytest args]` (or `bash testbench/run_tests.sh` in WSL).
Each run writes `results/sim/<UTC>_testbench_suite/{manifest.json,pytest.log,junit.xml,resources.csv}`
(config, repo commit, package versions, host info, provenance `SIMULATED`, CPU/RAM samples).
Env isolation: `ROS_LOCALHOST_ONLY=1`, random `ROS_DOMAIN_ID` - no network dependency, no firewall impact.

## Components
| Module | Purpose |
|---|---|
| `protocol.py` | Pico line protocol parse/format (derived from firmware source) |
| `drivetrain.py` | Kinematic mecanum drivetrain: 4 wheels, ticks, wheel/encoder direction, TPR, first-order lag. Parameters tagged `assumption` or `production-default-unverified` |
| `mock_pico.py` | Mock Pico on a PTY (`MOTOR/STOP/PING/ENC?/ENC_RESET`, ENC 20 Hz, MODE 5 Hz, AUTO 500 ms command timeout model). Faults: drop rx/tx, malformed tx, delay, silent (link loss), mode override. Standalone CLI: `python -m amr_testbench.mock_pico` |
| `synthetic.py`, `scenarios.py` | Synthetic LaserScan + PersonDetection fixtures; 6 named repeatable scenarios (`person_drifts_right`, `obstacle_appears_ahead`, `camera_dropout`, `lidar_dropout`, ...) |
| `replay_camera.py`, `detector_harness.py` | Camera replay (image/video/blank, death injection) for the ORIGINAL detector node by swapping `cv2.VideoCapture` at import - no production edit |
| `runlog.py` | Run recorder; refuses filing simulated data as `greenhouse` and refuses `sim`+hardware |
| `backend.py` | `RobotBackend` contract + `SimBackend` (Desktop-app readiness). `RosBackend` intentionally NOT implemented |

## Tests (55 in suite: 54 pass + 1 strict xfail documenting production defect K4)
unit (protocol, drivetrain, runlog, backend) | bridge<->mock Pico (handshake, ENC rate, command mixing/clamping, timeout STOP, non-AUTO silence, malformed/delayed/dropped/silent, shutdown STOP) | bridge+odometry vs virtual truth (fwd/lateral/rotate, encoder-direction mismatch) | fusion follower + obstacle avoidance (sign convention, stale person/LiDAR, emergency, shutdown) | detector with replayed camera (real YOLO11n NCNN on a public sample image, blank frames, camera death) | scenarios repeatability + rosbag2 mcap record/play.

## Simulated vs physical (read before quoting any number)
| Claim | Supported by testbench? |
|---|---|
| Host software chain (bridge, odometry, followers) behaves per spec on given inputs | Yes (SIMULATED) |
| Host-side `cmd_timeout` STOP, shutdown STOP | Yes (host side only) |
| Pico firmware watchdog / FAILSAFE / AUTO timeout on real Pico | **No** - the mock reimplements, it does not run firmware |
| Real wiring, motor/encoder polarity, TPR=1800, wheel radius, slip, torque, speed | **No** |
| Camera/LiDAR driver behaviour (V4L2, RPLIDAR C1 serial) | **No** (sllidar node only compiled; camera replaced by replay) |
| Detection accuracy in greenhouse | **No** - sample image only |
| FPS/latency on Raspberry Pi 5 | **No** - PC CPU numbers (e.g. ~20 ms/inference) are NOT Pi numbers |
| Network loss / Wi-Fi recovery | **No** (only serial-link faults; `tc netem` not set up) |

## Desktop-app readiness (design proposal only)
Desktop app -> `RobotBackend` (connect/disconnect/send_velocity/stop/state). `SimBackend` = in-process mock robot (works on Windows with no WSL/ROS). Future `RosBackend` talks to a gateway on the Pi (transport TBD: WebSocket/gRPC/DDS) - needs Owner approval. `RobotState.source` ("SIMULATED"/"PHYSICAL") forces UI/logging to label data origin.
