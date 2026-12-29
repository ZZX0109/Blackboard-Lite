#!/usr/bin/env python3
"""前台检查角色待办。没有指定本地 Python 适配器时，只展示一次收件箱。"""
import argparse
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from board_store import file_lock


CTL = Path(__file__).resolve().with_name("blackboardctl.py")
PYTHON = [sys.executable, "-X", "utf8"]


def role_env(root, actor):
    allowed = "BB_TOKEN_" + actor.upper()
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith("BB_TOKEN_") or k.upper() == allowed}
    env.update(BB_ROOT=str(root), BB_ACTOR=actor, BB_CTL=str(CTL))
    return env


def inbox(root, actor, timeout):
    result = subprocess.run(
        [*PYTHON, str(CTL), "--root", str(root), "inbox", "--actor", actor],
        env=role_env(root, actor), stdout=subprocess.PIPE, check=True,
        encoding="utf-8", timeout=timeout, shell=False,
    )
    data = json.loads(result.stdout)
    if (not isinstance(data, dict) or data.get("mode") not in ("ACTIVE", "PAUSED", "STOPPED")
            or not isinstance(data.get("actions"), list)):
        raise ValueError("收件箱格式异常，已停止")
    return data


def run(args):
    deadline = time.monotonic() + args.minutes * 60
    last_actions = None
    calls = 0
    while (left := deadline - time.monotonic()) > 0:
        data = inbox(args.root, args.actor, min(30, left))
        if data["mode"] != "ACTIVE":
            print(f"{data['mode']}，退出唤醒器")
            return
        actions = data["actions"]
        pending = (data.get("goal"), actions)
        if not actions:
            last_actions = None
        elif pending != last_actions:
            left = deadline - time.monotonic()
            if left <= 0:
                break
            calls += 1
            print(f"{args.actor} · 唤醒 {calls}/{args.max_calls} · 待办 {len(actions)}", flush=True)
            # 仅使用用户传入的脚本路径。黑板中的文本始终是数据。
            subprocess.run(
                [*PYTHON, str(args.handler)], cwd=args.root, env=role_env(args.root, args.actor),
                input=json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8",
                timeout=min(args.timeout, left), check=True, shell=False,
            )
            last_actions = pending
            if calls >= args.max_calls:
                print("达到本轮调用上限")
                return
        if time.monotonic() + args.interval >= deadline:
            break
        time.sleep(args.interval)
    print(f"本轮检查结束，唤醒 {calls} 次")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=CTL.parent.parent, help="黑板目录")
    parser.add_argument("--actor", required=True, help="角色 ID")
    parser.add_argument("--handler", type=Path, help="可信的本地 .py 脚本，标准输入为 UTF-8 JSON")
    parser.add_argument("--interval", type=float, default=60, help="轮询间隔秒数，默认 60")
    parser.add_argument("--minutes", type=float, default=30, help="本轮分钟数，默认 30")
    parser.add_argument("--max-calls", type=int, default=5, help="本轮最多唤醒次数，默认 5")
    parser.add_argument("--timeout", type=float, default=120, help="单次脚本超时秒数，默认 120")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[a-z0-9_]+", args.actor):
        parser.error("角色 ID 只允许小写英文字母、数字和下划线")
    if args.max_calls < 1 or not all(math.isfinite(n) and n > 0
                                     for n in (args.interval, args.minutes, args.timeout)):
        parser.error("时间和次数必须为正数")
    args.root = args.root.resolve()
    if not args.root.is_dir():
        parser.error("找不到黑板目录")
    try:
        if args.handler is None:
            print(json.dumps(inbox(args.root, args.actor, 30), ensure_ascii=False, indent=2))
        else:
            args.handler = args.handler.resolve()
            if args.handler.suffix.lower() != ".py" or not args.handler.is_file():
                parser.error("请指定存在的 Python 脚本")
            with file_lock(args.root / "state" / f"scheduler.{args.actor}.lock", timeout=0.1):
                run(args)
    except subprocess.TimeoutExpired:
        print("读取待办或执行脚本超时，本轮已停止，请检查执行进度", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as exc:
        print(f"读取待办或执行脚本失败，退出码 {exc.returncode}，不自动重试", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"唤醒器已停止，{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("本轮已中断")
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
