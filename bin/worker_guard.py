#!/usr/bin/env python3
"""Supervise one fenced adapter call independently of the supervisor process."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import time

from board_store import atomic_write, file_lock
from scheduler import role_env


if os.name == "nt":
    import ctypes as c
    from ctypes.wintypes import BOOL, DWORD, HANDLE, LPCWSTR

    class BasicLimits(c.Structure):
        _fields_ = [("user_times", c.c_int64 * 2), ("flags", DWORD),
                    ("working_set", c.c_size_t * 2), ("max_processes", DWORD),
                    ("affinity", c.c_size_t), ("priority", DWORD), ("scheduling", DWORD)]

    class ExtendedLimits(c.Structure):
        _fields_ = [("basic", BasicLimits), ("io", c.c_uint64 * 6), ("memory", c.c_size_t * 4)]

    class Accounting(c.Structure):
        _fields_ = [("times", c.c_int64 * 4), ("faults", DWORD), ("total", DWORD),
                    ("active", DWORD), ("terminated", DWORD)]

    kernel = c.WinDLL("kernel32", use_last_error=True)

    def win(name, result, *argtypes):
        func = getattr(kernel, name)
        func.restype, func.argtypes = result, argtypes
        def call(*args):
            value = func(*args)
            if not value:
                raise c.WinError(c.get_last_error())
            return value
        return call

    create = win("CreateJobObjectW", HANDLE, c.c_void_p, LPCWSTR)
    configure = win("SetInformationJobObject", BOOL, HANDLE, c.c_int, c.c_void_p, DWORD)
    assign = win("AssignProcessToJobObject", BOOL, HANDLE, HANDLE)
    terminate = win("TerminateJobObject", BOOL, HANDLE, DWORD)
    query = win("QueryInformationJobObject", BOOL, HANDLE, c.c_int, c.c_void_p, DWORD, c.c_void_p)
    close = win("CloseHandle", BOOL, HANDLE)

    # Unblock the trusted adapter only after its process belongs to the job.
    # If the guard dies before assignment, the read sees EOF and exits.
    GATE = """import os, runpy, sys
if os.read(0, 1) != b'+':
    sys.exit(125)
sys.argv.pop(0)
sys.path.insert(0, os.path.dirname(sys.argv[0]))
runpy.run_path(sys.argv[0], run_name='__main__')
"""

    class ProcessTree:
        def __init__(self):
            self.job = create(None, None)
            limits = ExtendedLimits()
            limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            configure(self.job, 9, c.byref(limits), c.sizeof(limits))

        def launch(self, handler, **kwargs):
            proc = subprocess.Popen([sys.executable, "-X", "utf8", "-c", GATE, str(handler)],
                                    creationflags=subprocess.CREATE_NEW_PROCESS_GROUP, **kwargs)
            try:
                assign(self.job, int(proc._handle))
            except BaseException:
                proc.kill()
                proc.wait()
                proc.stdin.close()
                close(self.job)
                raise
            return proc

        def finish(self, proc):
            try:
                terminate(self.job, 125)
                proc.wait()
                stats = Accounting()
                while True:
                    query(self.job, 1, c.byref(stats), c.sizeof(stats), None)
                    if not stats.active:
                        return
                    time.sleep(0.02)
            finally:
                close(self.job)

else:
    class ProcessTree:
        def launch(self, handler, **kwargs):
            return subprocess.Popen([sys.executable, "-X", "utf8", str(handler)],
                                    start_new_session=True, **kwargs)

        def finish(self, proc):
            # The adapter owns a new process group. Never target the supervisor group.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()


def send_input(stream, payload):
    # A handler may never read stdin. Do not stall the heartbeat on a full pipe.
    try:
        with stream:
            if os.name == "nt":
                stream.write(b"+")
            stream.write(payload)
    except OSError:
        pass


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, **data):
    atomic_write(path, json.dumps(dict(data, at=time.time())) + "\n")


def monitor(root, actor, key, base, log):
    job = read(base.with_suffix(".json"))
    if (job["key"] != key or job["actor"] != actor or not isinstance(job["inbox"], dict)
            or job["inbox"].get("actor", actor) != actor):
        raise ValueError("job identity mismatch")
    handler = (root / job["handler"]).resolve()
    if (Path(job["handler"]).is_absolute() or root not in handler.parents
            or handler.suffix.lower() != ".py" or not handler.is_file()):
        raise ValueError("expected a Python adapter inside the project")
    deadline = float(job["deadline"])
    if not math.isfinite(deadline):
        raise ValueError("invalid deadline")
    until = time.monotonic() + deadline - time.time()

    def cancelled():
        if time.time() >= deadline or time.monotonic() >= until:
            return 124, "timeout"
        if not (root / "state/supervisor.stop").exists():
            try:
                lease = read(root / "state/leases" / f"{actor}.json")
                if lease["key"] == key and lease["deadline"] == deadline:
                    return None
            except (OSError, ValueError, TypeError, KeyError):
                pass
        return 125, "cancelled"

    payload = (json.dumps(job["inbox"], ensure_ascii=False) + "\n").encode("utf-8")
    env = role_env(root, actor)
    env["BB_LEASE_KEY"] = key
    skip = cancelled()
    if skip:
        return skip
    # Mark the attempted start before spawn so a missing POSIX guard cannot
    # be mistaken for a never-launched job during crash recovery.
    if os.name != "nt":
        write(base.with_suffix(".heartbeat.json"), pid=os.getpid(), child=None)
    tree = ProcessTree()
    proc = tree.launch(handler, cwd=root, env=env, stdin=subprocess.PIPE,
                       stdout=log, stderr=subprocess.STDOUT, shell=False)
    writer = threading.Thread(target=send_input, args=(proc.stdin, payload), daemon=True)
    try:
        writer.start()
        heartbeat = 0
        while True:
            if time.monotonic() >= heartbeat:
                write(base.with_suffix(".heartbeat.json"), pid=os.getpid(), child=proc.pid)
                heartbeat = time.monotonic() + 1
            abort = cancelled()
            if abort:
                return abort
            interval = max(0, min(0.2, until - time.monotonic()))
            if os.name == "posix" and hasattr(os, "waitid") and hasattr(os, "WNOWAIT"):
                # Pin the group leader's PID until killpg to prevent PID reuse.
                state = os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
                if not state:
                    time.sleep(interval)
                    continue
                code = state.si_status if state.si_code == os.CLD_EXITED else -state.si_status
            else:
                try:
                    code = proc.wait(timeout=interval)
                except subprocess.TimeoutExpired:
                    continue
            return code, "exit" if code else "ok"
    finally:
        try:
            tree.finish(proc)
        except OSError as exc:
            # Leave no result marker. The supervisor must treat this as a lost
            # guard rather than assuming it is safe to launch the next task.
            raise SystemExit(f"Process cleanup uncertain: {exc}") from exc
        if writer.ident is not None:
            writer.join(timeout=1)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--actor", required=True)
    p.add_argument("--key", required=True)
    args = p.parse_args()
    root, actor, key = args.root.resolve(), args.actor, args.key
    if not re.fullmatch("[a-z][a-z0-9_]{0,31}", actor) or not re.fullmatch("[a-f0-9]{32}", key):
        p.error("invalid actor or key")
    base = root / "state/jobs" / key
    result = base.with_suffix(".result.json")
    logs = root / "logs/jobs"
    logs.mkdir(parents=True, exist_ok=True)
    if result.exists():
        return 0
    with (logs / f"{key}.log").open("ab") as log:
        try:
            with file_lock(root / "state" / f"scheduler.{actor}.lock", timeout=0.1):
                code, reason = monitor(root, actor, key, base, log)
        except TimeoutError:
            code, reason = 75, "busy"
        except Exception as exc:
            print(f"Adapter guard error: {exc}", file=sys.stderr)
            log.write(f"Adapter guard error: {exc}\n".encode("utf-8", errors="replace"))
            code, reason = 1, "error"
    write(result, key=key, code=code, reason=reason)
    return 0


if __name__ == "__main__":
    sys.exit(main())
