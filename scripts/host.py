"""Non-search sanity check for the published host's process counters and tool versions."""

import ctypes
import json
import os
import platform
import subprocess
import time

from build import java_program, compiler
from common import require
from measure import sample, ticks


def capture(*args):
    return subprocess.check_output(args, stderr=subprocess.STDOUT, text=True).strip()


def calibrate():
    pid = os.getpid()
    units = ticks()
    mach = ctypes.CDLL(None).clock_gettime_nsec_np
    mach.restype = ctypes.c_uint64
    seq = [mach(8) for _ in range(4096)]  # Darwin CLOCK_UPTIME_RAW
    require(seq == sorted(seq), "Backward clock")
    a = sample(pid)
    start = time.process_time_ns()
    # Compare rusage ticks with CLOCK_PROCESS_CPUTIME_ID under real CPU load.
    n = 0
    for j in range(2_000_000):
        n += (j * j) % 103
    native = time.process_time_ns() - start
    b = sample(pid)
    mach_ns = ((b["user"] + b["system"]) - (a["user"] + a["system"])) * units[0] / units[1]
    require(0.95 <= mach_ns / native <= 1.05, "Check process time units")
    return dict(
        apple_timebase=units,
        min_observed_increment_ns=min(y - x for x, y in zip(seq, seq[1:]) if y > x),
        mach_to_process_clock=round(mach_ns / native, 5),
        process_ns=native,
        checksum=n,
    )


def host():
    out = dict(
        system=platform.system(),
        architecture=platform.machine(),
        python=platform.python_version(),
        compiler=capture(compiler(), "--version").splitlines()[0],
        rust=capture("rustc", "--version"),
        cargo=capture("cargo", "--version"),
        java=capture(java_program("java"), "-version"),
        javac=capture(java_program("javac"), "-version"),
    )
    if platform.system() == "Darwin":
        out.update(
            calibration=calibrate(),
            macos=capture("sw_vers", "-productVersion"),
            build=capture("sw_vers", "-buildVersion"),
            cpu=capture("sysctl", "-n", "machdep.cpu.brand_string"),
            memory=int(capture("sysctl", "-n", "hw.memsize")),
            performance_cores=int(capture("sysctl", "-n", "hw.perflevel0.physicalcpu")),
            efficiency_cores=int(capture("sysctl", "-n", "hw.perflevel1.physicalcpu")),
        )
    return out


if __name__ == "__main__":
    print(json.dumps(host(), indent=2, sort_keys=True))
