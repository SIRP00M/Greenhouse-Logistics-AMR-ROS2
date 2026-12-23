# Python environment and dependency policy

Status: PC (x86_64) validated in Phase 2D.2 (simulation only). **Pi 5 (aarch64) implementation validation is PENDING**; the underlying wheel
set was validated on the Pi in Phase 2C.2/2C.3 (simulation only). No result here is physical-hardware evidence.

## Profiles

| Profile | Host | Requirements | Constraints |
|---|---|---|---|
| `pi5` | Raspberry Pi 5, aarch64, Ubuntu 24.04 | `requirements/pi5.txt` | `constraints-cpu.txt` + `constraints-aarch64.txt` (numpy<2 keeps ROS numpy 1.26.4) |
| `dev` | development PC, x86_64, Ubuntu 24.04 / WSL2 | `requirements/dev.txt` | `constraints-cpu.txt` + `constraints-x86_64.txt` |

Other platform/profile combinations are rejected (exit 3) before anything is changed.

## Rules the layout enforces
* **CPU-only torch**: `torch==2.16.0+cpu`, `torchvision==0.29.2+cpu` are installed first, only from `https://download.pytorch.org/whl/cpu`
  (`requirements/torch-cpu.txt`). Everything else comes from PyPI under the constraint files, which pin the same `+cpu` versions; PyPI cannot
  satisfy a `+cpu` pin, so a CUDA wheel can never be selected. There is no `--extra-index-url` anywhere. `pip --isolated` ignores `pip.conf`/`PIP_*`.
* **One OpenCV, one Ultralytics**: only `opencv-python-headless` and `ultralytics-opencv-headless` (same `ultralytics` module). `opencv-python`,
  `opencv-contrib*`, `ultralytics`, `nvidia-*`, `triton` and a non-`+cpu` torch are rejected by the pre-flight and flagged by the verifier.
* **ROS/colcon**: `setuptools<80` (colcon-core), `--system-site-packages` venv (rclpy, tf2_ros, pyserial from apt), `python -m colcon` so entry points use the venv.
* Install ONLY through `scripts/install_python_deps.sh` (used by `deploy/pi5/install.sh` and `provisioning/02_setup_workspace.sh`). Installing a
  profile file directly with pip fails closed (the `+cpu` pins cannot be resolved from PyPI).

```
scripts/install_python_deps.sh --profile dev            # plan (default, read-only)
scripts/install_python_deps.sh --profile dev --apply    # create/extend the venv, then run the verifier
scripts/install_python_deps.sh --profile pi5 --apply --with-test   # + pytest/psutil (requirements/test.txt) for the testbench
deploy/pi5/verify_env.sh --profile dev [--with-tests]   # read-only check of $AMR_VENV (exit 0 = no FAIL)
```
The `dev` profile already includes `test.txt`. On the Pi the runtime profile stays free of dev tools; `deploy/pi5/install.sh --with-tests` adds `test.txt`
plus the apt packages `ros-dev-tools ros-jazzy-rosbag2 ros-jazzy-rosbag2-storage-mcap` (mirrors `provisioning/01`; **not yet verified on the Pi**).
Build scripts return colcon's own exit status; a failed build aborts before any stale `install/` is sourced or inspected.

## Verifier (`deploy/pi5/verify_env.sh --profile pi5|dev`)
Uses `$AMR_VENV/bin/python` (never whatever `python` is first on PATH). Checks: profile matches the CPU, `sys.prefix` is the intended venv and
differs from the base prefix, python matches the system python, system-site-packages visible, every constraint satisfied by the installed
version, torch `+cpu` with no CUDA, no CUDA/NVIDIA wheels (`nvidia-ml-py`, a pure-python NVML binding without a CUDA runtime, is tolerated), exactly one
OpenCV distribution and `cv2` imported from the venv, exactly the headless Ultralytics distribution imported from the venv, rclpy/tf2_ros/serial/ncnn import.
`pip check` is run directly and its exit status evaluated: **any** unexpected line (including invalid-metadata warnings) or an unexplained nonzero
exit is a FAIL. The only accepted exception is listed in `deploy/pi5/pip_check_known_issues.txt`
(`pynacl 1.5.0 requires cffi` from the apt `python3-nacl`); the verifier prints it every time it is used. Review before adding any line.

## Migration (never in place)
The old PC venv (`~/amr_venv`: GUI `opencv-python` + standard `ultralytics`) is refused by the pre-flight and is left untouched as the fallback.
```
AMR_VENV=$HOME/amr_venv_p2d2 bash scripts/install_python_deps.sh --profile dev --apply
AMR_VENV=$HOME/amr_venv_p2d2 bash testbench/run_tests.sh        # amr_env.sh activates $AMR_VENV
```
To go back, simply stop exporting `AMR_VENV`. Rebuild the workspace with the new venv (`python -m colcon ...`) so entry-point shebangs point to it;
`AMR_BUILD_ROOT=<empty dir>` keeps `build/ install/ log/` out of the checkout for a stale-artefact-free validation run
(`testbench/tools/build.sh`, `testbench/tools/colcon_test.sh`, `scripts/amr_env.sh` honour it).

## sllidar_ros2
`deploy/deps/fetch_sllidar.sh` acquires the pinned commit into a temp dir and moves it into place only after HEAD == pin. An existing
directory is verified (own git toplevel, origin == pin URL, HEAD == pin, clean tree incl. untracked files); anything else aborts with recovery
instructions and is never reset, overwritten or deleted. A non-empty directory that is not a git checkout is rejected.

## Installer behaviour (`deploy/pi5/install.sh`)
Default `--plan`; `--plan`+`--apply` is rejected (exit 2). Order: platform (Ubuntu 24.04 + aarch64), existing venv, existing sllidar checkout —
all before the first `sudo`. Packages are judged by `dpkg-query` status `install ok installed` (a removed package with leftover config counts as missing).
Device groups and the systemd unit only with `--with-service`; the unit is installed, never enabled/started, and an existing different unit is not overwritten.

## Script executable bits (Git on Windows does not keep them)
`git update-index --chmod=+x` for every `*.sh` except `scripts/amr_env.sh` and `scripts/amr_platform.sh` (sourced). The list is in the Phase 2D.2 handoff
(`exec_bit_files.txt`). `testbench/tests/test_script_hygiene.py` fails on a checkout where a script lost its bit, or where a tracked script is 100644 in the index.
