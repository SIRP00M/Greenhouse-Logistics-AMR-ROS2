# ROS interface inventory (static scan of unmodified repo @ fd5cad3, via testbench/tools/iface_scan.py)

Legend: `sub`/`pub` = topic + msg type, `par` = declared parameter + default.
Contract notes (verified by testbench integration tests, SIMULATED evidence):
- Bridge drives only when Pico reports `MODE AUTO`; no MOTOR/STOP is sent in other modes. STOP is sent after `cmd_timeout` (0.5 s) of no /cmd_vel and on shutdown.
- Bridge has NO Pico-liveness detection: if the Pico goes silent it keeps writing MOTOR/STOP and publishes nothing.
- Wheel order everywhere: FL, FR, RL, RR. `/wheel_encoder_ticks` = Int64MultiArray(4).
- `/cmd_vel` has several possible publishers (obstacle_avoidance, 3 followers); the launch file starts only person_follower_fusion.
- Perception coordinates: robot angle +left, front 0 deg; lidar angle = robot angle + `lidar_angle_offset_deg` (180 in launch). `PersonDetection.horizontal_error` >0 = person right of image centre => bearing = -err * hfov/2.
- Staleness handling: fusion follower stops (`NO_LIDAR`) after `scan_timeout` 0.4 s; treats detections older than `detection_timeout` 0.5 s as no person.

## greenhouse_obstacle_avoidance/greenhouse_obstacle_avoidance/obstacle_avoidance_node.py
  par 'stop_distance' 0.35
  par 'avoid_distance' 0.65
  par 'side_distance' 0.3
  par 'forward_speed' 0.12
  par 'slow_speed' 0.06
  par 'turn_speed' 0.55
  par 'front_half_angle_deg' 20.0
  par 'front_angle_offset_deg' 0.0
  par 'scan_timeout' 0.7
  par 'minimum_valid_points' 10
  sub LaserScan '/scan'
  pub Twist '/cmd_vel'
## greenhouse_vision/greenhouse_vision/person_detector_node.py
  par 'model_path' '/home/poom/Desktop/Greenhouse-Logistics-AMR-ROS2/yolo11n_ncnn_model'
  par 'device' '/dev/video2'
  par 'width' 640
  par 'height' 480
  par 'camera_fps' 30
  par 'imgsz' 320
  par 'confidence' 0.35
  par 'target_fps' 10.0
  par 'warmup_runs' 60
  par 'target_strategy' 'largest'
  par 'log_interval_sec' 2.0
  pub PersonDetection '/person_detection'
## greenhouse_vision/greenhouse_vision/person_follower_fusion_node.py
  par 'target_distance' 1.5
  par 'distance_deadband' 0.2
  par 'camera_hfov_deg' 70.0
  par 'lidar_angle_offset_deg' 180.0
  par 'target_sector_deg' 6.0
  par 'horizontal_deadband' 0.07
  par 'forward_enable_error' 0.28
  par 'kp_angular' 1.5
  par 'max_angular' 0.8
  par 'kp_distance' 0.35
  par 'min_linear' 0.2
  par 'max_linear' 0.3
  par 'avoid_trigger_distance' 0.8
  par 'avoid_release_distance' 1.0
  par 'robot_half_width' 0.2
  par 'side_clearance' 0.15
  par 'emergency_stop_distance' 0.3
  par 'avoid_strafe_speed' 0.2
  par 'avoid_max_angular' 0.35
  par 'search_timeout' 6.0
  par 'search_angular' 0.45
  par 'min_confidence' 0.35
  par 'detection_timeout' 0.5
  par 'scan_timeout' 0.4
  par 'control_rate' 20.0
  sub PersonDetection '/person_detection'
  sub LaserScan '/scan'
  pub Twist '/cmd_vel'
  pub Float32 '/person_distance'
  pub String '/follow_state'
## greenhouse_vision/greenhouse_vision/person_follower_lidar_node.py
  par 'target_distance' 1.5
  par 'distance_deadband' 0.2
  par 'camera_hfov_deg' 70.0
  par 'lidar_angle_offset_deg' 180.0
  par 'target_sector_deg' 6.0
  par 'horizontal_deadband' 0.07
  par 'forward_enable_error' 0.25
  par 'kp_angular' 1.5
  par 'max_angular' 0.8
  par 'kp_distance' 0.35
  par 'min_linear' 0.2
  par 'max_linear' 0.3
  par 'hard_stop_distance' 0.45
  par 'front_safety_deg' 25.0
  par 'min_confidence' 0.35
  par 'detection_timeout' 0.5
  par 'scan_timeout' 0.4
  par 'control_rate' 20.0
  sub PersonDetection '/person_detection'
  sub LaserScan '/scan'
  pub Twist '/cmd_vel'
  pub Float32 '/person_distance'
## greenhouse_vision/greenhouse_vision/person_follower_node.py
  par 'target_area_ratio' 0.12
  par 'area_deadband' 0.015
  par 'horizontal_deadband' 0.07
  par 'forward_enable_error' 0.2
  par 'kp_linear' 4.0
  par 'kp_angular' 1.5
  par 'min_linear' 0.2
  par 'max_linear' 0.25
  par 'max_angular' 0.8
  par 'min_confidence' 0.35
  par 'detection_timeout' 0.4
  par 'control_rate' 20.0
  par 'filter_alpha' 0.35
  sub PersonDetection '/person_detection'
  pub Twist '/cmd_vel'
## pico_motor_bridge/pico_motor_bridge/encoder_velocity.py
  par 'ticks_per_revolution' 7392.0
  sub Int64MultiArray '/wheel_encoder_ticks'
  pub Float32MultiArray '/wheel_rpm'
  pub Float32MultiArray '/wheel_rad_s'
## pico_motor_bridge/pico_motor_bridge/serial_bridge.py
  par 'port' '/dev/ttyACM0'
  par 'baud' 115200
  par 'max_command' 1000
  par 'max_linear_x' 0.5
  par 'max_linear_y' 0.5
  par 'wheel_radius' 0.0498, 'track_width' 0.2855, 'wheel_base' 0.465
  par 'strafe_scale_left' 0.893, 'strafe_scale_right' 0.922
  par 'max_wheel_rad_s' 4.5
  par 'max_angular_z' 1.5
  par 'cmd_timeout' 0.5
  par 'send_rate' 20.0
  sub Twist '/cmd_vel'
  pub Int64MultiArray '/wheel_encoder_ticks'
  pub String '/control_mode'
  pub Int16MultiArray '/rc_channels'
## robot_odometry/robot_odometry/mecanum_odometry_node.py
  par 'ticks_per_rev' 7392.0
  par 'wheel_radius' 0.0498
  par 'track_width' 0.2855
  par 'wheel_base' 0.465
  par 'fl_dir' 1
  par 'fr_dir' 1
  par 'rl_dir' 1
  par 'rr_dir' 1
  par 'ticks_topic' '/wheel_encoder_ticks'
  par 'odom_topic' '/odom'
  par 'odom_frame' 'odom'
  par 'base_frame' 'base_link'
  par 'publish_tf' True
  pub Odometry self.odom_topic
  sub Int64MultiArray self.ticks_topic
