"""memcap.py: run one heavy job inside a Windows Job Object with a RAM cap, at BelowNormal priority,
and only when the PC has enough free RAM.

usage:  python -I memcap.py [--cap-gb 6] [--min-free-gb 10] [--wait 600] -- <command> [args ...]

- The job (and every child it starts) is killed by Windows if it goes over --cap-gb, instead of the PC freezing.
- It waits (up to --wait seconds) until free RAM >= --min-free-gb before starting, and at most MEMCAP_SLOTS (default 2) memcap jobs
  run at a time (slots locks\\memcap*.lock beside this file), so jobs queue instead of piling up.
- Small jobs (--cap-gb 2 or less) also have one lane of their own (locks\\memcap.small.lock), so quick checks don't wait behind
  6 GB jobs, and a second one (memcap.small2.lock) that only opens with 14 GB RAM free. Same kill at the cap. All lanes full = 16 GB at most.
- Exit code = the job's exit code; 97 = gave up waiting for RAM / the lock; 98 = killed for going over the cap.
"""
import argparse, ctypes, ctypes.wintypes as W, os, subprocess, sys, time

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
LOCKDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "locks")
SLOTS = int(os.environ.get("MEMCAP_SLOTS", "2"))   # heavy jobs allowed at once (2 x 6 GB on 32 GB)
SMALL_GB = 2.0
SMALL2_FREE_GB = 14.0
LOCK = None


class MEMSTAT(ctypes.Structure):
    _fields_ = [("dwLength", W.DWORD), ("dwMemoryLoad", W.DWORD), ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def free_gb():
    m = MEMSTAT(); m.dwLength = ctypes.sizeof(m)
    k32.GlobalMemoryStatusEx(ctypes.byref(m))
    return m.ullAvailPhys / 2**30


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in ("r", "w", "o", "rb", "wb", "ob")]


class BASIC(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", W.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", W.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", W.DWORD), ("SchedulingClass", W.DWORD)]


class EXT(ctypes.Structure):
    _fields_ = [("Basic", BASIC), ("Io", IO_COUNTERS), ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t)]


JOB_OBJECT_LIMIT_JOB_MEMORY = 0x200
JOB_OBJECT_LIMIT_PRIORITY_CLASS = 0x20
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
BELOW_NORMAL = 0x4000


def _try(path):
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, ("%d %s\n" % (os.getpid(), time.strftime("%H:%M:%S"))).encode()); os.close(fd)
        return True
    except FileExistsError:
        try:   # stale slot: its pid is gone, or older than 2 h
            pid = int(open(path).read().split()[0])
            h = k32.OpenProcess(0x1000, False, pid)
            alive = bool(h)
            if h: k32.CloseHandle(h)
            if not alive or time.time() - os.path.getmtime(path) > 7200:
                os.remove(path); return _try(path)
        except Exception:
            pass
        return False


def take_lock(deadline, cap_gb=6.0):
    global LOCK
    os.makedirs(LOCKDIR, exist_ok=True)
    paths = [os.path.join(LOCKDIR, "memcap.lock" if i == 0 else "memcap.%d.lock" % i) for i in range(SLOTS)]
    small2 = os.path.join(LOCKDIR, "memcap.small2.lock")
    if cap_gb <= SMALL_GB:
        paths.insert(0, os.path.join(LOCKDIR, "memcap.small.lock"))
    while True:
        for path in paths:
            if _try(path):
                LOCK = path; return True
        if cap_gb <= SMALL_GB and free_gb() >= SMALL2_FREE_GB and _try(small2):   # second small lane, only with RAM to spare
            LOCK = small2; return True
        if time.time() > deadline:
            return False
        time.sleep(5)


def main():
    a = sys.argv[1:]
    if "--" not in a:
        print(__doc__); return 2
    i = a.index("--"); opts, cmd = a[:i], a[i + 1:]
    p = argparse.ArgumentParser(); p.add_argument("--cap-gb", type=float, default=6.0)
    p.add_argument("--min-free-gb", type=float, default=10.0); p.add_argument("--wait", type=int, default=600)
    o = p.parse_args(opts)
    deadline = time.time() + o.wait
    if not take_lock(deadline, o.cap_gb):
        print("memcap: all %d slots busy; gave up after %d s" % (SLOTS, o.wait), file=sys.stderr); return 97
    try:
        while free_gb() < o.min_free_gb:
            if time.time() > deadline:
                print("memcap: only %.1f GB free (< %.1f); gave up" % (free_gb(), o.min_free_gb), file=sys.stderr); return 97
            time.sleep(5)
        job = k32.CreateJobObjectW(None, None)
        info = EXT()
        info.Basic.LimitFlags = JOB_OBJECT_LIMIT_JOB_MEMORY | JOB_OBJECT_LIMIT_PRIORITY_CLASS | JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        info.Basic.PriorityClass = BELOW_NORMAL
        info.JobMemoryLimit = int(o.cap_gb * 2**30)
        if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            print("memcap: SetInformationJobObject failed %d" % ctypes.get_last_error(), file=sys.stderr); return 96
        CREATE_SUSPENDED = 0x4
        pr = subprocess.Popen(cmd, creationflags=CREATE_SUSPENDED | BELOW_NORMAL)
        hproc = k32.OpenProcess(0x1F0FFF, False, pr.pid)
        k32.AssignProcessToJobObject(job, hproc)
        # resume the main thread
        ntdll = ctypes.WinDLL("ntdll"); ntdll.NtResumeProcess(hproc)
        rc = pr.wait()
        k32.QueryInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info), None)
        peak = info.PeakJobMemoryUsed / 2**30
        killed = peak >= o.cap_gb * 0.98 and rc != 0
        print("memcap: exit %d, peak %.2f GB of %.1f GB cap%s" % (rc, peak, o.cap_gb, " (KILLED: over cap)" if killed else ""), file=sys.stderr)
        k32.CloseHandle(hproc); k32.CloseHandle(job)
        return 98 if killed else rc
    finally:
        try:
            if LOCK: os.remove(LOCK)
        except OSError: pass


if __name__ == "__main__":
    sys.exit(main())
