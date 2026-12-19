"""Linux counters read by the supervisor at the two existing parked-process barriers."""
import ctypes
import os
import time
from pathlib import Path

lib = ctypes.CDLL(None)
lib.clock_getcpuclockid.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_int)]
lib.clock_getcpuclockid.restype = ctypes.c_int


def process_clock(pid):
    clock = ctypes.c_int()
    err = lib.clock_getcpuclockid(pid, ctypes.byref(clock))
    if err:
        raise OSError(err, os.strerror(err))
    return time.clock_gettime_ns(clock.value)


def memory(path, names):
    return {key: int(val.split()[0])*1024 for row in path.read_text().splitlines()
            for key, _, val in [row.partition(':')] if key in names}


def sample(pid, label):
    assert label in ('start', 'end')
    info = {}
    def clocks():
        info['monotonic_ns'] = time.monotonic_ns()
        info['process_cpu_ns'] = process_clock(pid)
    if label == 'end':
        clocks()
    proc = Path('/proc')/str(pid)
    status = memory(proc/'status', {'VmRSS','VmHWM','VmSwap','RssAnon','RssFile'})
    mem = memory(proc/'smaps_rollup', {'Rss','Pss','Private_Clean','Private_Dirty','Swap','Pss_Anon','Pss_File'})
    # Linux /proc/PID/stat tail starts at field 3, after the last parenthesis.
    stat = (proc/'stat').read_text().rsplit(')',1)[1].split()
    system = [int(n) for n in Path('/proc/stat').read_text().splitlines()[0].split()[1:9]]
    ps = {n:Path('/proc/pressure/'+n).read_text().strip() for n in ('cpu','memory','io')
          if Path('/proc/pressure/'+n).exists()}
    cg = Path('/sys/fs/cgroup')/(proc/'cgroup').read_text().split('::',1)[1].strip().lstrip('/')
    cpus = {k:int(v) for k,v in (l.split() for l in (cg/'cpu.stat').read_text().splitlines())}
    info.update(resident=mem['Rss'], peak_rss=status['VmHWM'], pss=mem['Pss'],
                private=mem['Private_Dirty']+mem['Private_Clean'], status_bytes=status,
                smaps_bytes=mem, pageins=int(stat[9]), minor_faults=int(stat[7]),
                user_ticks=int(stat[11]), system_ticks=int(stat[12]), threads=int(stat[17]),
                system_cpu_ticks=system, hz=os.sysconf('SC_CLK_TCK'), pressure=ps,
                cpu_max=(cg/'cpu.max').read_text().strip(), cgroup_cpu=cpus,
                utc_ns=time.time_ns())
    if label == 'start':
        clocks()
    return info


def calibration():
    pid=os.getpid()
    t=time.process_time_ns()
    a=process_clock(pid)
    chk=sum((i*i)%103 for i in range(2_000_000))
    delta=process_clock(pid)-a
    native=time.process_time_ns()-t
    assert 0.99 < delta/native < 1.01
    seq=[time.clock_gettime_ns(time.CLOCK_MONOTONIC) for _ in range(4096)]
    assert seq==sorted(seq) and len(set(seq))>1
    return dict(cpu_clockid_to_self=delta/native, cpu_ns=delta, self_cpu_ns=native, checksum=chk,
                minimum_monotonic_increment_ns=min(y-x for x,y in zip(seq,seq[1:]) if y>x),
                resolution=time.clock_getres(time.CLOCK_MONOTONIC), sample=sample(pid,'start'))

if __name__=='__main__':
    import json
    print(json.dumps(calibration(), indent=2, sort_keys=True))
