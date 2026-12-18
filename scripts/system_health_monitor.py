#!/usr/bin/env python3
"""
System Health Monitoring Script  (Problem Statement 2, objective 1)

Checks four things on a Linux machine and reports them in a table:

  1. CPU usage           - percent of CPU time busy, sampled over an interval
  2. Memory usage        - percent of RAM in use
  3. Disk usage          - percent of a filesystem in use
  4. Running processes   - how many processes currently exist

Every metric has a threshold. A metric above its threshold is marked ALERT and
written to the console, and to a log file too if you pass --log-file.

Run it like this:
  python3 scripts/system_health_monitor.py
  python3 scripts/system_health_monitor.py --cpu 70 --mem 85 --disk 90 --procs 400
  python3 scripts/system_health_monitor.py --log-file /tmp/system-health.log

Exit codes (useful for cron or CI):
  0 = all metrics within their thresholds
  1 = at least one alert
  2 = the script could not run (not Linux, bad arguments)

Linux only: it reads /proc/stat, /proc/meminfo and /proc/<pid>.
Standard library only, no pip installs needed.
"""

import argparse
import os
import shutil
import socket
import sys
import time
from datetime import datetime

PROC_STAT = "/proc/stat"
PROC_MEMINFO = "/proc/meminfo"


# ---------------------------------------------------------------------------
# Collecting the numbers
# ---------------------------------------------------------------------------

def read_cpu_times():
    """Return (idle_ticks, total_ticks) from the first line of /proc/stat.

    The line looks like:  cpu  user nice system idle iowait irq softirq steal ...
    "idle" also counts iowait, which is time the CPU spent waiting on disk.
    """
    with open(PROC_STAT, "r", encoding="utf-8") as handle:
        fields = handle.readline().split()[1:]
    ticks = [int(value) for value in fields]
    idle = ticks[3] + (ticks[4] if len(ticks) > 4 else 0)
    total = sum(ticks)
    return idle, total


def cpu_percent(sample_seconds):
    """CPU usage percent, measured by comparing two readings a moment apart.

    A single reading of /proc/stat only holds totals since boot, so the only
    way to get "current" usage is to subtract two samples.
    """
    idle_before, total_before = read_cpu_times()
    time.sleep(sample_seconds)
    idle_after, total_after = read_cpu_times()

    total_delta = total_after - total_before
    idle_delta = idle_after - idle_before
    if total_delta <= 0:
        return 0.0
    return (total_delta - idle_delta) / total_delta * 100.0


def memory_percent():
    """Memory usage percent from /proc/meminfo.

    MemAvailable is the kernel's own estimate of how much RAM a new program
    could use without swapping, so used = MemTotal - MemAvailable is a more
    honest number than counting MemFree alone.
    """
    info = {}
    with open(PROC_MEMINFO, "r", encoding="utf-8") as handle:
        for line in handle:
            key, _, rest = line.partition(":")
            if rest:
                info[key.strip()] = int(rest.split()[0])  # values are in kB
    total = info.get("MemTotal", 0)
    available = info.get("MemAvailable", info.get("MemFree", 0))
    if total <= 0:
        return 0.0
    return (total - available) / total * 100.0


def disk_percent(path):
    """Disk usage percent for the filesystem that holds `path`."""
    usage = shutil.disk_usage(path)
    if usage.total <= 0:
        return 0.0
    return usage.used / usage.total * 100.0


def process_count():
    """How many processes are running.

    Every running process has a directory named after its pid in /proc, so
    counting the numeric entries is a cheap way to count processes.
    """
    return sum(1 for entry in os.listdir("/proc") if entry.isdigit())


# ---------------------------------------------------------------------------
# Checking the numbers against the thresholds
# ---------------------------------------------------------------------------

def build_checks(args):
    """Return a list of (label, value, threshold, unit) for this run."""
    checks = []
    checks.append(("CPU usage", cpu_percent(args.interval), args.cpu, "%"))
    checks.append(("Memory usage", memory_percent(), args.mem, "%"))
    checks.append(("Disk usage (%s)" % args.path, disk_percent(args.path), args.disk, "%"))
    checks.append(("Running processes", process_count(), args.procs, ""))
    return checks


def format_report(checks, hostname, now):
    """Turn the check results into the lines we print and log."""
    lines = []
    lines.append("System health check - %s - %s" % (hostname, now.strftime("%Y-%m-%d %H:%M:%S")))
    lines.append("-" * 62)
    lines.append("%-24s %-12s %-12s %s" % ("Metric", "Value", "Threshold", "Status"))

    alerts = []
    for label, value, threshold, unit in checks:
        if unit == "%":
            value_text = "%.1f%%" % value
            threshold_text = "%.1f%%" % threshold
        else:
            value_text = "%d" % value
            threshold_text = "%d" % threshold

        breached = value > threshold
        status = "ALERT" if breached else "OK"
        lines.append("%-24s %-12s %-12s %s" % (label, value_text, threshold_text, status))
        if breached:
            alerts.append(
                "[ALERT] %s is %s, above the threshold of %s" % (label, value_text, threshold_text)
            )

    lines.append("-" * 62)
    if alerts:
        lines.append("Result: %d of %d checks breached their threshold." % (len(alerts), len(checks)))
        lines.extend(alerts)
    else:
        lines.append("Result: all %d checks passed." % len(checks))
    return lines, alerts


def append_to_log(log_file, lines):
    """Append this run's report to the log file, creating it if needed."""
    with open(log_file, "a", encoding="utf-8") as handle:
        handle.write("\n".join(lines))
        handle.write("\n\n")


def parse_args(argv):
    parser = argparse.ArgumentParser(
        description="Check CPU, memory, disk and process count against thresholds.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--cpu", type=float, default=80.0,
                        help="CPU usage alert threshold, in percent")
    parser.add_argument("--mem", type=float, default=80.0,
                        help="memory usage alert threshold, in percent")
    parser.add_argument("--disk", type=float, default=80.0,
                        help="disk usage alert threshold, in percent")
    parser.add_argument("--procs", type=int, default=300,
                        help="running process count alert threshold")
    parser.add_argument("--path", default="/",
                        help="filesystem to check for disk usage")
    parser.add_argument("--interval", type=float, default=1.0,
                        help="seconds to sample CPU usage over")
    parser.add_argument("--log-file", default=None,
                        help="also append the report to this file (alerts included)")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)

    if not os.path.exists(PROC_STAT):
        print("This script only works on Linux: %s does not exist." % PROC_STAT, file=sys.stderr)
        return 2
    if not os.path.isdir(args.path):
        print("Disk path does not exist: %s" % args.path, file=sys.stderr)
        return 2
    if args.interval < 0:
        print("--interval cannot be negative.", file=sys.stderr)
        return 2

    checks = build_checks(args)
    lines, alerts = format_report(checks, socket.gethostname(), datetime.now())

    print("\n".join(lines))

    if args.log_file:
        append_to_log(args.log_file, lines)
        print("\nReport appended to %s" % args.log_file)

    # A non-zero exit code lets cron, systemd or a CI job notice the alert.
    return 1 if alerts else 0


if __name__ == "__main__":
    sys.exit(main())
