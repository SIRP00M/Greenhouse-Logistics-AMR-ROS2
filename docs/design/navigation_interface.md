# Navigation page: what a Nav2 backend has to provide

Status: UI only. No backend exists, the page sends nothing to the robot. Changing this needs approval
(new endpoints, ROS nodes and motion commands).

| Page element | Data / command needed | ROS 2 source |
|---|---|---|
| Set initial pose | x, y, yaw on the loaded map | `/initialpose` |
| Localization status | pose + covariance | `/amcl_pose` or slam_toolbox localization |
| Navigate | x, y, yaw, sent only after a preview and a second confirmation | `NavigateToPose` action |
| Cancel | current goal | action cancel |
| State, remaining distance, ETA, elapsed, recoveries | action feedback and result | `NavigateToPose` feedback |
| Planned path, local path | list of poses | `/plan`, `/local_plan` |
| Costmap layer | grid, same encoding as `/api/map` | `/global_costmap/costmap` |
| Waypoints and routes | named poses stored per map, on the PC | none |

Before motion is enabled: the follower and Nav2 both publish `/cmd_vel`, so only one may run at a time,
and there has to be a stop that does not depend on this program or on Wi-Fi.
