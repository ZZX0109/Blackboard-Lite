#!/usr/bin/env python3
"""Optional foreground monitor. Only restart an interrupted, previously authorized cycle."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from board_store import atomic_write, file_lock, require

HERE = Path(__file__).resolve().parent


def run(a):
    root = a.root.resolve()
    state = root / "state"
    runtime = state / "supervisor.json"
    journal = state / "watchdog.json"
    require((state / "identity.json").is_file(), "黑板尚未初始化")
    require("BB_LEASE_KEY" not in os.environ, "适配器不能启动看护进程")
    with file_lock(state / "watchdog.lock", timeout=.1):
        command = a.command
        if command == "resume":
            require(runtime.exists(), "没有授权记录")
            record = json.loads(runtime.read_text(encoding="utf8"))
            if record["status"] != "RUNNING" or (state / "supervisor.stop").exists():
                print("周期未在运行，无需拉起")
                return 0
        else:
            require(not runtime.exists(), "仅用于首次启动；已有周期请使用 resume")
        for attempt in range(a.restarts + 1):
            if (state / "supervisor.stop").exists():
                return 0
            proc = subprocess.Popen([sys.executable, "-X", "utf8", str(HERE / "supervisor.py"),
                                     "--root", str(root), command], cwd=root)
            atomic_write(journal, json.dumps({"pid": proc.pid, "attempt": attempt, "started": time.time()}))
            code = proc.wait()
            if code in (0, 2, 130) or not runtime.exists():
                return code
            record = json.loads(runtime.read_text(encoding="utf8"))
            if (record["status"] != "RUNNING" or (state / "supervisor.stop").exists()
                    or time.time() >= record["deadline"] or attempt >= a.restarts):
                return code
            delay = min(60, a.backoff * 2 ** attempt)
            print(f"调度器中断，{delay:g} 秒后恢复同一周期", flush=True)
            time.sleep(delay)
            command = "resume"


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=["start", "resume"])
    p.add_argument("--root", type=Path, default=HERE.parent)
    p.add_argument("--restarts", type=int, choices=range(11), default=3)
    p.add_argument("--backoff", type=float, default=3)
    args = p.parse_args()
    if not 0.1 <= args.backoff <= 60:
        p.error("退避间隔需在 0.1 至 60 秒之间")
    try:
        sys.exit(run(args))
    except (OSError, ValueError, KeyError) as exc:
        sys.exit(str(exc))
    except KeyboardInterrupt:
        sys.exit(130)
