# Phase 1.5 — Production Stabilization & Raspberry Pi 5 Optimization (รายงาน)

> หลักฐานทั้งหมดเป็น **simulation / WSL x86-64** เท่านั้น. ไม่มีการ flash, ไม่มีมอเตอร์หมุนจริง, ไม่มี SSH เข้า Pi, ผล Pi 5 = **PENDING**. ไม่มีการ git commit/push.

## 1. Executive Summary
- แก้ K1–K7, K9–K12 + พบ/แก้เพิ่ม K15 (odometry jump), K16 (SIGINT ซ้ำจาก launch). ดู `KNOWN_ISSUES.md`.
- Regression: testbench **99 passed, 0 xfail** (เดิม 54 + 1 strict xfail), colcon test **61 tests, 0 failures, 1 skipped (copyright)**. K4 xfail ถูกแปลงเป็น regression test ปกติและผ่านทั้ง SIGINT/SIGTERM โดยเห็น zero Twist ที่ได้รับจริง.
- Performance (PC): ตัว detector (YOLO11n NCNN) **ไม่เร็วขึ้น/ช้าลง** อย่างมีนัยสำคัญ (A/B 3 รอบ). ส่วนที่เร็วขึ้นชัดคือ LiDAR sector math (x6.7–x15.4 บน PC). ผลลัพธ์หลักของ phase นี้คือ **ความปลอดภัย/ความทนทาน** ไม่ใช่ความเร็ว.
- Firmware ใหม่ผ่านเฉพาะ static + simulation (32 tests); `MODE_SWITCH_CONFIRMED=False` → โหมด `UNCONFIGURED` มอเตอร์ 0 จนกว่า Owner ยืนยัน CH9.

## 2. Legacy Snapshot
`G:\AMR-Development\backups\legacy_fd5cad3\` (81 ไฟล์, ตรวจกับ git object แล้ว 0 mismatch, read-only, มี SHA256SUMS + RESTORE.md).

## 3. Root Cause Analysis (สรุป)
| ปัญหา | Root cause |
|---|---|
| K4 | rclpy signal handler ปิด context ก่อน `finally` → publish สุดท้าย raise RCLError. แค่ `rclpy.ok()` guard ไม่พอ (ไม่มีคำสั่งหยุดถูกส่ง) → ใช้ `safe_run.run_node` (handler แค่ตั้ง flag, ส่ง stop ×3 ขณะ context ยัง valid) |
| K5 | bridge ไม่มี liveness/reconnect/ไม่ล้างคำสั่งเก่า |
| K6 | capture thread ตายเงียบ ไม่มีสถานะ/retry |
| K7 | launch เรียก RViz; ส่ง param ผิดชื่อ (`serial_port`, `conf`) ซึ่งถูกเมินเงียบๆ → bridge ใช้ port default ตลอด |
| K16 | `ros2 launch` + Ctrl-C/systemd ส่ง SIGINT ซ้ำถึง node ลูก → KeyboardInterrupt ใน `destroy_node` |

## 4. Production Changes
ดู §Changed Files. หลักๆ: `safe_run` (lifecycle), `ScanSectors` (LiDAR cache/vectorize, ผลเท่าของเดิมแบบ bit-exact ตาม test), camera state machine + `/camera_status`, bridge link supervisor + `/pico_status`, fusion `/follower_status` + latency guard, odometry jump guard, headless/viz/sim launches, profiles, `amr_diagnostics` (research logger).

Bridge host-side: PING เมื่อเงียบ >0.3 s → `LINK_FAULT` เมื่อเงียบ >1.0 s (ส่ง STOP, ทิ้งคำสั่งเก่า, ไม่ส่ง MOTOR) → reopen + back-off → ต้องมี MODE AUTO + hold-off 0.5 s + `/cmd_vel` ใหม่ จึงขับได้. **Firmware-side** (AUTO timeout 500 ms, FAILSAFE, stop_all) แยกกัน และยังไม่ได้ทดสอบบนฮาร์ดแวร์.

## 5. Firmware Changes
ดู `FIRMWARE_CHANGES.md`. Pin ตามตาราง Owner; ไม่แตะ ticks/rev, polarity, geometry. ไม่ได้ flash.

## 6. Optimization Results (WSL x86-64, ไม่ใช่ Pi 5) — ไฟล์: `docs/logs/bench_before_after.md`, `bench_sectors.txt`
**Detector A/B** (legacy source เทียบ Phase 1.5, fixture เดียวกัน bus.jpg replay 30 fps, target_fps 10, 60 s × 3 รอบ, สลับกัน):
| | inference p50 | e2e p50 (range ของ 3 รอบ) | frame_age p50 | CPU | RSS |
|---|---|---|---|---|---|
| legacy | 20.6–21.4 ms | 42–52 ms | 21–32 ms | ~22–23% | ~366 MB |
| ใหม่ | 21.0–22.2 ms | 29–43 ms | 8–21 ms | ~23–24% | ~367 MB |
ข้อสรุป: inference เท่ากันภายใน noise. e2e/frame_age แปรผันตาม phase ระหว่าง timer กับ camera 30 fps (รันเดียวกันก็ต่างได้ 8–32 ms) — **อย่าเทียบรอบเดียว** (baseline Phase 1 รอบเดียวได้ 5.4 ms เป็น phase ที่บังเอิญดี).
**Threads (t30)**: 1 thread infer p50 19.5 ms (CPU 61%), 2: 23.6 (77%), 4: 25.8 (89%), default(8): 20.3 (62%). บน PC นี้ threads มากขึ้นไม่ช่วย (แย่งกับ harness) — **ห้ามเอาไปใช้กับ Pi**; ค่า `inference_threads: 3` ใน `pi5_standalone` เป็น provisional `[tune]` ต้องวัดบน Pi.
**Resolution** (t10): imgsz 416 infer p50 23.1 / p95 31.5 ms vs 320: 22.0 / 28.8 ms. วัดแค่เวลา; **ไม่ได้ทดสอบคุณภาพการตรวจจับ** จึงไม่สรุปว่า 320 ไม่เสียคุณภาพ (ต้องใช้ภาพเรือนกระจกจริง).
**LiDAR sector math** (5 fixed + 1 person sector ต่อ cycle, p50): 360 beams 0.351→0.052 ms (x6.7), 720: 0.689→0.061 (x11.3), 1080: 1.031→0.067 (x15.4). ค่าสัมบูรณ์เล็กบน PC; บน Pi ช้ากว่า (ไม่ได้วัด).
ยังไม่ได้ทำ: serial response timing ละเอียด, long-run memory soak > 60 s, loop-timing ของ fusion เทียบ before/after ใน ROS (มี `LoopTimer` + `/follower_status` พร้อมวัดบน Pi).

## 7. Regression Test Results
- testbench: 99 passed (`results/sim/20261221T223832Z_testbench_suite`). เพิ่ม: bridge K5 ×5, headless launch ×2, odometry jump, avoidance/fusion shutdown ×4 (SIGINT+SIGTERM), camera recovery/unplug/exit ×3, firmware static/sim ×32 (จาก subagent).
- colcon test: 61 tests (lidar_sectors 37, sector_equivalence 16, amr_diagnostics 5, bridge lint 2 + 1 skipped).
- แก้ test ของ Phase 1 ที่ถูกต้องตามพฤติกรรมเดิมแต่ขัดกับการออกแบบใหม่ (ไม่ได้ซ่อนข้อบกพร่อง): `test_cmd_vel_timeout_sends_stop` (ต้องรอ hold-off 0.5 s หลังเข้า AUTO), `test_pico_silent_observed_behaviour` (เปลี่ยนเป็น K5 regression — เดิมยืนยันว่า "ไม่มี liveness"), `test_camera_death_*` (เปลี่ยนเป็น 3 tests ตามสัญญา recovery ใหม่; เดิมจะผ่านด้วยจังหวะเท่านั้น).
- ข้อจำกัด: sensor driver (sllidar, กล้องจริง, USB serial) **ไม่ได้ตรวจบนฮาร์ดแวร์**; headless test ใช้ mock Pico + synthetic scan/detection.

## 8. Raspberry Pi 5 Readiness
เตรียมแล้ว (ยังไม่ได้รันบน Pi): `deploy/pi5/{install.sh (--plan เป็น default),amr.service,health_check.sh,rollback.sh}`, `requirements/{pi5,dev,gpu-server}.txt`, profile `pi5_standalone`. ความเสี่ยงที่รู้: ultralytics ต้อง import torch (aarch64 CPU wheel ใหญ่, เวลา import/RAM ยังไม่วัด); ncnn/opencv aarch64 wheel ยังไม่ยืนยัน; กล้อง/USB power/undervoltage ยังไม่วัด. Logger เก็บ CPU temp/freq/throttled/swap เมื่อมีบน Pi ("NA" นอกนั้น).

## 9. Remaining Known Issues / Hardware Validation Pending
- Firmware: mapping CH9 (AUTO/MANUAL), pin จริง, WDT, ticks/rev, polarity ล้อ/encoder, ค่า deadband/timeouts — ทั้งหมด PENDING บนฮาร์ดแวร์; ห้ามเรียกว่า calibrated.
- Pi 5: FPS/latency/CPU/RAM/thermal/undervoltage/threads/resolution/QoS tuning — PENDING. ค่า `[tune]` ใน profile เป็นเพียงข้อเสนอเริ่มต้น.
- คุณภาพการตรวจจับที่ 320 vs 416 บนภาพเรือนกระจก; hfov/bearing, `lidar_angle_offset_deg=180` ที่สืบทอดมา; ความแม่นยำ odometry.
- `person_detector.launch.py` (legacy, pin CPU 1-3 ผ่าน GOMP_CPU_AFFINITY) ยังอยู่ ไม่ได้แตะ — ไม่ถูกใช้โดย launch ใหม่; ไม่มีการตั้ง affinity/RT โดยไม่มี benchmark.
- ยังไม่มี: remote_gpu (extension point เท่านั้น), `gpu-server.txt` ว่างโดยตั้งใจ.

## 10. Changed Files (เหตุผล)
Production (repo `Greenhouse-Logistics-AMR-ROS2`, 20 modified + new; `git diff --stat`: +1387/−2054):
- `firmware/pico/main_manual_auto.py` — canonical firmware (K1–K3) [ไม่ได้ flash]
- `greenhouse_vision/{safe_run,timing,lidar_sectors}.py` (new), `person_follower_fusion_node.py`, `person_follower_node.py`, `person_follower_lidar_node.py` — K4, LiDAR cache, status, latency guard
- `greenhouse_vision/camera_stream.py`, `person_detector_node.py`, `config/person_detector.yaml` — K6, K10, model path resolution, inference_threads, frame age
- `greenhouse_vision/launch/{greenhouse_amr,visualization,simulation}.launch.py`, `config/base.yaml`, `config/profiles/*` — K7, profiles
- `greenhouse_obstacle_avoidance/*` (node, safe_run, tests, setup/package) — K4, cached angles
- `pico_motor_bridge/{serial_bridge,encoder_velocity,safe_run}.py` + setup/package — K5, lifecycle, lint (K11)
- `robot_odometry/{mecanum_odometry_node,safe_run}.py` + setup/package — K15, lifecycle
- `amr_diagnostics/` (new package) — bounded research logger + Pi metrics; result classes sim/bench/greenhouse (greenhouse ต้อง `hardware_confirmed:=true`)
- `deploy/pi5/*`, `requirements/*` (new) — §9 deployment prep
- ทุก `setup.py`/`package.xml` — K9, K12
Testbench (`G:\AMR-Development\testbench`): `tests/test_headless_launch.py`, `test_integration_serial_bridge.py`, `test_integration_perception.py`, `test_integration_detector_replay.py`, `test_integration_odometry.py`, `ros_helpers.py` (sig param), `amr_testbench/replay_camera.py` (DEAD_AFTER mode), `tools/{bench_sectors,colcon_test,lint,rebuild2}.*`. Docs: `KNOWN_ISSUES.md`, `QOS_POLICY.md`, `FIRMWARE_CHANGES.md`, `logs/bench_*`.

## 11. Rollback
1. Workspace: `deploy/pi5/rollback.sh <backups/legacy_fd5cad3/source>` (ย้ายต้นฉบับ Phase 1.5 ไปเป็น `<repo>.phase1_5.<UTC>` ไม่ลบ) หรือดู `backups/legacy_fd5cad3/RESTORE.md`.
2. ราย component: `git diff`/`git checkout -- <file>` ใน repo (ยังไม่มี commit; ทำเมื่อ Owner อนุญาต).
3. Firmware: ไม่ได้ flash จึงไม่มีอะไรต้อง rollback บน Pico.

## 12. Next Phase Recommendation
รอ Independent Review. ถ้าผ่าน: (1) Owner ยืนยัน CH9 mapping + ตรวจสาย (2) bench test ล้อลอยพร้อม e-stop กับ firmware ใหม่ (3) รัน `install.sh --plan` แล้วติดตั้งบน Pi, วัด baseline เดียวกัน (bench_detector + health_check) (4) เก็บภาพเรือนกระจกจริงเพื่อเปรียบเทียบ imgsz 320/416 และ threads (5) จึงเก็บข้อมูลจริงด้วย `result_class:=greenhouse`.
