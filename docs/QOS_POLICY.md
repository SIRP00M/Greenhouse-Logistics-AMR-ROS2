# QoS decisions per topic (Phase 1.5)

No blanket Best Effort. Rule: a topic is Best-Effort only if (a) a lost sample is harmless because the next one replaces it and (b) retransmission latency would hurt more than the loss.

| Topic | Publisher QoS | Subscriber QoS | Reason |
|---|---|---|---|
| `/scan` | sllidar_ros2 (pinned commit): RELIABLE, depth 10 (upstream, unchanged) | `qos_profile_sensor_data` (BEST_EFFORT, small depth) in followers/avoidance (as in legacy) | A best-effort subscriber is compatible with a reliable publisher; stale scans are worthless, so no backlog |
| `/person_detection` | RELIABLE depth **2** (was larger) | RELIABLE depth **1** (fusion), sensor_data (logger) | Only the newest detection matters; bounded latency. Fusion also rejects detections older than `max_detection_latency_ms` |
| `/cmd_vel` | followers: RELIABLE depth 10 (legacy, unchanged) | bridge: RELIABLE depth **1** | A queue of old velocity commands is a safety hazard (replay). Bridge additionally requires command age <= `cmd_timeout` and arrival after the last fault/AUTO entry |
| `/wheel_encoder_ticks` | RELIABLE depth 20 | odometry RELIABLE; logger sensor_data | Odometry integrates deltas: a lost message is a position error (a guard handles resets) |
| `/control_mode`, `/follow_state` | RELIABLE depth 10 | RELIABLE depth 10 | Low rate state, must not be lost |
| `/pico_status`, `/camera_status`, `/follower_status` | RELIABLE depth 1 (1 Hz) | RELIABLE depth 10 | Diagnostics |

Not decided without hardware: DDS middleware choice, shared-memory transport and Pi-specific QoS tuning (PENDING Pi measurements).
