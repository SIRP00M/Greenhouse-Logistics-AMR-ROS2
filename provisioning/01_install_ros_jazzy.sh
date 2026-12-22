#!/usr/bin/env bash
# Phase 0: install ROS 2 Jazzy (ros-base) + dev tools on Ubuntu 24.04 (WSL2). Idempotent.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

sudo apt-get update
sudo apt-get install -y locales curl ca-certificates software-properties-common git
sudo locale-gen en_US en_US.UTF-8
sudo update-locale LC_ALL=en_US.UTF-8 LANG=en_US.UTF-8
sudo add-apt-repository -y universe

if ! dpkg -s ros2-apt-source >/dev/null 2>&1; then
  VER=$(curl -s https://api.github.com/repos/ros-infrastructure/ros-apt-source/releases/latest | grep -F "tag_name" | awk -F'"' '{print $4}')
  curl -L -o /tmp/ros2-apt-source.deb \
    "https://github.com/ros-infrastructure/ros-apt-source/releases/download/${VER}/ros2-apt-source_${VER}.$(. /etc/os-release && echo ${UBUNTU_CODENAME:-${VERSION_CODENAME}})_all.deb"
  sudo dpkg -i /tmp/ros2-apt-source.deb
fi

sudo apt-get update
sudo apt-get install -y ros-jazzy-ros-base ros-dev-tools \
  ros-jazzy-rosbag2 ros-jazzy-rosbag2-storage-mcap \
  python3-venv python3-pip python3-serial python3-opencv python3-numpy \
  can-utils v4l-utils iproute2 iputils-ping

# LiDAR driver used by greenhouse_amr.launch.py (not declared in any package.xml)
sudo apt-get install -y ros-jazzy-sllidar-ros2 || echo "WARN: ros-jazzy-sllidar-ros2 not in apt; built from source by 02_setup_workspace.sh"

grep -q 'ros/jazzy/setup.bash' ~/.bashrc || echo 'source /opt/ros/jazzy/setup.bash' >> ~/.bashrc
echo OK_ROS
