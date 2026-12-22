"""System metrics readers (Linux /proc and /sys; Raspberry Pi specifics are optional).

Every reader returns None (or "NA") when the data source does not exist, so the same code runs on
WSL, a laptop and a Raspberry Pi 5. Nothing here blocks for long: the only subprocess call
(`vcgencmd`) has a short timeout and is meant to be called from the writer thread, not from a
ROS callback.
"""

import os
import subprocess

PROC_STAT = "/proc/stat"
PROC_MEMINFO = "/proc/meminfo"
PROC_VMSTAT = "/proc/vmstat"
THERMAL_ZONE = "/sys/class/thermal/thermal_zone0/temp"
CPU_FREQ = "/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq"

# vcgencmd get_throttled bit meanings (Raspberry Pi firmware documentation)
THROTTLE_BITS = {
    0: "undervoltage_now",
    1: "freq_capped_now",
    2: "throttled_now",
    3: "soft_temp_limit_now",
    16: "undervoltage_occurred",
    17: "freq_capped_occurred",
    18: "throttled_occurred",
    19: "soft_temp_limit_occurred",
}


def _read(path):
    try:
        with open(path) as handle:
            return handle.read()
    except OSError:
        return None


def read_cpu_times(path=PROC_STAT):
    """Return (total_jiffies, idle_jiffies) of the aggregate CPU line, or None."""
    text = _read(path)
    if not text:
        return None
    fields = [int(value) for value in text.splitlines()[0].split()[1:]]
    return sum(fields), fields[3] + (fields[4] if len(fields) > 4 else 0)


def cpu_percent(previous, current):
    """CPU utilisation (0-100) between two read_cpu_times() samples."""
    if previous is None or current is None:
        return None
    total = current[0] - previous[0]
    idle = current[1] - previous[1]
    if total <= 0:
        return 0.0
    return 100.0 * (1.0 - idle / total)


def read_meminfo(path=PROC_MEMINFO):
    """Return dict(mem_used_mb, swap_used_mb) or None."""
    text = _read(path)
    if not text:
        return None
    values = {}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        values[key] = int(rest.split()[0])  # kB
    if "MemTotal" not in values or "MemAvailable" not in values:
        return None
    return {
        "mem_used_mb": (values["MemTotal"] - values["MemAvailable"]) / 1024.0,
        "swap_used_mb": (values.get("SwapTotal", 0) - values.get("SwapFree", 0)) / 1024.0,
    }


def read_swap_counters(path=PROC_VMSTAT):
    """Return cumulative (pages swapped in, pages swapped out) or None."""
    text = _read(path)
    if not text:
        return None
    counters = dict(line.split() for line in text.splitlines() if line)
    return int(counters.get("pswpin", 0)), int(counters.get("pswpout", 0))


def read_cpu_temp_c(path=THERMAL_ZONE):
    text = _read(path)
    if not text:
        return None
    try:
        return int(text.strip()) / 1000.0
    except ValueError:
        return None


def read_cpu_freq_mhz(path=CPU_FREQ):
    text = _read(path)
    if not text:
        return None
    try:
        return int(text.strip()) / 1000.0
    except ValueError:
        return None


def decode_throttled(value):
    """Decode a `get_throttled` bit mask into a dict of flags."""
    return {name: bool(value & (1 << bit)) for bit, name in THROTTLE_BITS.items()}


def read_throttled(timeout=0.5):
    """Run `vcgencmd get_throttled` (Raspberry Pi only). Returns int mask or None."""
    try:
        output = subprocess.run(
            ["vcgencmd", "get_throttled"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        ).stdout
        return int(output.strip().split("=")[1], 16)
    except (OSError, subprocess.TimeoutExpired, IndexError, ValueError):
        return None


def process_stats(pid):
    """Return (cpu_jiffies, rss_mb) for a process, or (0, 0.0) if it is gone."""
    try:
        stat = _read(f"/proc/{pid}/stat").rsplit(")", 1)[1].split()
        rss_pages = int(_read(f"/proc/{pid}/statm").split()[1])
        return int(stat[11]) + int(stat[12]), rss_pages * os.sysconf("SC_PAGE_SIZE") / 2**20
    except (AttributeError, IndexError, ValueError, OSError):
        return 0, 0.0
