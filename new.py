#!/usr/bin/env python3
"""Create a clean project instance. Never clone runtime data or credentials."""
import argparse
import os
from pathlib import Path
import shutil
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE / "bin"))
import blackboardctl as ctl


def create():
    p = argparse.ArgumentParser(description="在新目录创建独立黑板，已有目录不会被覆盖。")
    p.add_argument("directory", type=Path, help="要新建的目录，例如 ../my-project/agent_ops")
    p.add_argument("--project", type=ctl.label, required=True, help="项目名称")
    p.add_argument("--goal", type=ctl.label, required=True, help="共同目标")
    p.add_argument("--workers", nargs="+", default=["worker", "reviewer"], help="执行角色列表，另有内置 lead")
    p.add_argument("--local", action="store_true", help="仅供可信本机使用，免令牌")
    a = p.parse_args()
    dest = a.directory.absolute()
    if dest.exists() or dest.is_symlink():
        p.error("目标已存在，请指定新的目录")
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".bb-init-") as tmp:
            a.root = Path(tmp) / "instance"
            a.root.mkdir()
            a.command = "init"
            for name in ("bin/blackboardctl.py", "bin/board_store.py", "bin/scheduler.py",
                         "bin/watchdog.py", "bin/supervisor.py", "bin/worker_guard.py", "bin/pool.py",
                         "config/automation.example.json", "AUTOMATION.md", "adapters/cli.py",
                         "AGENT_PROTOCOL.md", "RUNBOOK.md", "TASK_TEMPLATE.md",
                         "templates/PROMPTS.md", ".gitignore"):
                out = a.root / name
                out.parent.mkdir(exist_ok=True)
                shutil.copyfile(HERE / name, out)
            (a.root / "config/backlog.json").write_text("[]\n", encoding="utf8")
            ctl.run(a)
            if dest.exists() or dest.is_symlink():
                raise FileExistsError("目录已存在")
            os.rename(a.root, dest)
    except (OSError, ValueError) as exc:
        p.error(str(exc))
    print(f"已创建 {dest / 'blackboard.md'}")
    print("角色  lead  " + "  ".join(a.workers))
    print("可信本机模式，角色通过名称区分。" if a.local else "已启用角色令牌，分发时只注入各自的令牌。")
    print("下一步请看项目内的 RUNBOOK.md 和 templates/PROMPTS.md。")


if __name__ == "__main__":
    create()
