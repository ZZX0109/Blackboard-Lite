#!/usr/bin/env python3
"""Blackboard Lite 2 · durable wakeups for one local project."""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time

import blackboardctl as ctl
import pool
from board_store import (Store, append_audit, atomic_write, authenticate, file_lock,
                         json_compact, now, require, sha256_text)
from scheduler import role_env

HERE = Path(__file__).resolve().parent
DEFAULTS = dict(handlers={}, low_water=1, target=4, hours=8, max_calls=50, max_parallel=2,
                poll_seconds=10, timeout_seconds=600, max_retries=2, retry_seconds=30,
                max_rework=3, plan_rounds=0, idle_seconds=0)
COUNTS = {"low_water", "target", "max_calls", "max_parallel", "max_retries", "max_rework", "plan_rounds"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, value):
    atomic_write(path, json_compact(value) + "\n")


def load_config(root, roles):
    supplied = read(root / "config/automation.json")
    require(isinstance(supplied, dict) and not set(supplied).difference(DEFAULTS), "配置含未知字段")
    cfg = {**DEFAULTS, **supplied}
    for key, n in cfg.items():
        if key == "handlers":
            continue
        require(type(n) in (int, float) and math.isfinite(n) and 0 <= n <= 1_000_000,
                f"无效数值 {key}")
        if key in COUNTS:
            require(type(n) is int, f"{key} 需要整数")
    require(cfg["low_water"] < cfg["target"] <= 100 and cfg["max_parallel"] and cfg["max_calls"],
            "target 须高于 low_water 且不超过 100，并行数和调用数需大于零")
    require(min(cfg[k] for k in ("poll_seconds", "timeout_seconds", "retry_seconds")) >= .05
            and 0 < cfg["hours"] <= 8760, "时长或间隔无效")
    handlers = cfg["handlers"]
    require(isinstance(handlers, dict) and handlers, "请先配置至少一个可信适配器")
    for role, rel in handlers.items():
        require(role in roles and isinstance(rel, str), f"无效角色或脚本 {role}")
        path = (root / rel).resolve()
        require(not Path(rel).is_absolute() and path.is_file() and path.suffix == ".py"
                and root in path.parents and path.relative_to(root).parts[0] == "adapters",
                "脚本须在本项目 adapters/ 目录下")
        if path == root / "adapters/cli.py":
            mapping = read(root / "config/cli.json")
            argv = mapping.get(role) if isinstance(mapping, dict) else None
            require(isinstance(argv, list) and argv and all(type(x) is str for x in argv)
                    and Path(argv[0]).is_absolute() and Path(argv[0]).is_file()
                    and Path(argv[0]).suffix.lower() not in (".cmd", ".bat"),
                    f"请在 config/cli.json 配置 {role} 的有效命令")
    if cfg["plan_rounds"]:
        require("lead" in handlers, "自动规划需要 lead 适配器")
    return cfg


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def summarize(root, runtime):
    s = Store(root)
    with file_lock(root / "state/board.lock"):
        b = s.read(s.load_identity())
    return {"project": b["project"], "board": b["mode"], "version": b["version"],
            "tasks": [{"id": t["id"], "title": t["title"], "state": t["state"], "owner": t["owner"]}
                      for t in b["tasks"]],
            **{k: runtime.get(k) for k in ("cycle", "status", "calls", "limit", "deadline", "pool", "reason",
                                         "retries", "plans", "updated")},
            "roles": {role: {"state": info.get("state", "IDLE"), "failures": info.get("failures", 0),
                             "last": info.get("last_reason", ""), "retry_at": info.get("retry_at", 0)}
                      for role, info in runtime.get("roles", {}).items()}}


def dashboard(root, runtime):
    info = summarize(root, runtime)
    def esc(value):
        return html.escape(str(value))
    def table(headers, rows):
        head = "".join(f"<th>{esc(x)}</th>" for x in headers)
        body = "".join("<tr>" + "".join(f"<td>{esc(x)}</td>" for x in row) + "</tr>" for row in rows)
        return "<table><thead><tr>" + head + "</tr></thead><tbody>" + body + "</tbody></table>"
    agents = table(["角色", "调度", "连续失败", "上次结果"],
                   [(role, r["state"], r["failures"], r["last"]) for role, r in info["roles"].items()])
    tasks = table(["任务", "标题", "负责人", "进展"],
                  [(t["id"], t["title"], t["owner"], t["state"]) for t in info["tasks"]])
    atomic_write(root / "status.html", f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="refresh" content="10">
<title>Blackboard Lite · {esc(info['project'])}</title>
<style>body{{max-width:950px;margin:4% auto;padding:0 20px;background:#102522;color:#f2f6ef;font:16px/1.6 system-ui}}
b,th{{color:#99e59a}}table{{width:100%;border-collapse:collapse;text-align:left}}td,th{{padding:9px;border-bottom:1px solid #40514f}}
small{{color:#aebfba}}p{{padding:16px;background:#1a3631}}h2{{margin-top:30px}}</style>
<b>BLACKBOARD LITE　/　2.0</b><h1>{esc(info['project'])}</h1>
<p><b>{esc(info['status'])}</b>　{esc(info['reason'])}　·　唤醒 {info['calls']} / {info['limit']}　·　重试 {info['retries']}</p>
<small>黑板 {esc(info['board'])} v{info['version']}　·　快照时间 {esc(now())}　·　页面每 10 秒重新读取</small>
<h2>角色</h2>{agents}<h2>任务</h2>{tasks}</html>""")


class Supervisor:
    def __init__(self, root):
        self.root, self.store = root, Store(root)
        self.state = root / "state"
        self.path = self.state / "supervisor.json"
        self.stop = self.state / "supervisor.stop"
        self.auth = self.store.load_identity()
        self.children = {}
        self.jobs = self.state / "jobs"
        self.leases = self.state / "leases"
        self.config = load_config(root, self.auth["roles"])
        for actor in {"lead", *self.config["handlers"]}:
            authenticate(self.auth, actor)
        self.items = pool.load(root, self.auth["roles"])
        self.files = {name: digest(root / name) for name in
                      ["config/backlog.json", "config/automation.json", "config/cli.json",
                       *self.config["handlers"].values()]}
        self.signature = sha256_text(json_compact(self.files))

    def persist(self):
        self.r["updated"] = now()
        save(self.path, self.r)

    def event(self, action, **data):
        row = dict(at=now(), cycle=self.r["cycle"], event=action, **data)
        append_audit(self.root / "logs/supervisor.jsonl", row)
        visible = [str(v) for k, v in data.items() if k not in ("key", "cycle_id")]
        print(f"  {action:<8} " + " · ".join(visible), flush=True)

    def board(self):
        with file_lock(self.state / "board.lock"):
            return self.store.read(self.auth)

    def begin(self, args):
        old = read(self.path) if self.path.exists() else None
        if args.command == "resume":
            require(old and old["status"] not in {"DONE", "STOPPED", "LIMIT", "EXPIRED"},
                    "无可恢复周期。新一轮需明确 start --new-cycle")
            require(old["signature"] == self.signature and old["board_id"] == self.auth["board_id"],
                    "授权配置、适配器或身份已变化，请先核对并创建新周期")
            self.r = old
            require(not self.stop.exists(), "已收到结束信号。先用 stop 收尾后开启新周期")
            if args.retry_failed:
                for info in self.r["roles"].values():
                    if info["state"] in {"HELD", "NO_PROGRESS"}:
                        info.update(state="IDLE", failures=0, retry_at=0, seen=None)
        else:
            if old:
                require(args.new_cycle and old["status"] != "RUNNING" and
                        not any(x.get("active") for x in old["roles"].values()),
                        "已有周期。请用 resume 续跑，或安全结束后明确 start --new-cycle")
                save(self.state / "cycles" / (old["cycle"] + ".json"), old)
            require(self.board()["mode"] == "ACTIVE", "请先核对并恢复黑板")
            hours = self.config["hours"] if args.hours is None else args.hours
            require(0 < hours <= self.config["hours"], "--hours 只能缩短授权时长")
            self.stop.unlink(missing_ok=True)
            self.r = dict(cycle=secrets.token_hex(8), board_id=self.auth["board_id"], signature=self.signature,
                          calls=0, retries=0, plans=0, pool={}, limit=self.config["max_calls"],
                          deadline=time.time() + hours * 3600,
                          roles={role: dict(state="IDLE", failures=0, retry_at=0)
                                 for role in self.config["handlers"]})
        self.r.update(status="RUNNING", reason="调度中")
        self.persist()
        self.event(args.command, cycle_id=self.r["cycle"], used=f"已用 {self.r['calls']} / {self.r['limit']}")

    def launch(self, role, info, box, fingerprint, planning):
        key = secrets.token_hex(16)
        end = min(self.r["deadline"], time.time() + self.config["timeout_seconds"])
        job = dict(key=key, actor=role, inbox=box, handler=self.config["handlers"][role], deadline=end)
        save(self.jobs / (key + ".json"), job)
        info.update(active=dict(key=key, deadline=end, fingerprint=fingerprint, start=time.time(),
                                planning=planning), state="RUNNING")
        self.r["calls"] += 1
        if info["failures"]:
            self.r["retries"] += 1
        # Reserve before spawning. Losing a reservation is safer than resetting a paid budget.
        self.persist()
        with file_lock(self.state / "board.lock"):
            save(self.leases / (role + ".json"), dict(key=key, deadline=end, planning=planning,
                                                       max_rework=self.config["max_rework"],
                                                       max_add=self.config["target"] - self.r["pool"]["ready"]))
        self.event("wake", actor=role, key=key, number=self.r["calls"])
        try:
            proc = subprocess.Popen([sys.executable, "-X", "utf8", str(HERE / "worker_guard.py"),
                                     "--root", str(self.root), "--actor", role, "--key", key],
                                    cwd=self.root, env=role_env(self.root, role),
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL,
                                    creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
                                    start_new_session=os.name != "nt")
            self.children[key] = proc
            info["active"]["pid"] = proc.pid
            self.persist()
        except OSError:
            save(self.jobs / (key + ".result.json"), dict(key=key, code=1, reason="launch_error"))

    def collect(self):
        for key, p in list(self.children.items()):
            if p.poll() is not None:
                self.children.pop(key)
        for role, info in self.r["roles"].items():
            job = info.get("active")
            if not job:
                continue
            key = job["key"]
            result = self.jobs / (key + ".result.json")
            pulse = self.jobs / (key + ".heartbeat.json")
            if result.exists():
                reply = read(result)
                require(reply["key"] == key, "结果标识不匹配")
                code, reason = reply["code"], reply["reason"]
            else:
                # A live guard can finish while the supervisor restarts.
                stamp = read(pulse)["at"] if pulse.exists() else job["start"]
                limit = min(job["deadline"] + 5, stamp + 10)
                if self.stop.exists():
                    limit = min(limit, self.stop.stat().st_mtime + 6)
                if time.time() < limit:
                    continue
                code, reason = 1, "lost_guard"
            with file_lock(self.state / "board.lock"):
                (self.leases / (role + ".json")).unlink(missing_ok=True)
            if job["planning"]:
                board = self.board()
                if board.get("closed_plan") == key:
                    self.r["plan_closed"] = True
                    code, reason = 0, "ok"
                elif any(t.get("planned_by") == key for t in board["tasks"]):
                    self.r["plans"] += 1
                    code, reason = 0, "ok"
                elif code == 0:
                    code, reason = 1, "empty_plan"
            info.pop("active")
            info.update(last_reason=reason, retry_at=0)
            if code == 0 and reason == "ok":
                info.update(state="IDLE", failures=0, seen=job["fingerprint"])
            else:
                info["failures"] += 1
                # Unknown surviving processes must be checked before duplicate work.
                uncertain = reason == "lost_guard" and os.name != "nt" and pulse.exists()
                if reason == "cancelled" or uncertain or info["failures"] > self.config["max_retries"]:
                    info.update(state="HELD")
                else:
                    delay = self.config["retry_seconds"] * 2 ** min(info["failures"] - 1, 6)
                    info.update(state="BACKOFF", retry_at=time.time() + delay)
            self.persist()
            self.event("result", actor=role, key=key, reason=reason, state=info["state"])


    def needs_plan(self):
        return not self.r.get("plan_closed") and self.r["plans"] < self.config["plan_rounds"]

    def dispatch(self, board):
        r, cfg = self.r, self.config
        total = r["pool"]
        agents = r["roles"]
        count = sum("active" in a for a in agents.values())
        pending = False
        # Sorted by previous turn to prevent a long chain from starving a peer.
        for role in sorted(agents, key=lambda x: agents[x].get("turn", 0)):
            info = agents[role]
            if count >= cfg["max_parallel"] or r["calls"] >= r["limit"]:
                break
            if time.time() >= r["deadline"] or self.stop.exists():
                return True
            if info["state"] in ("RUNNING", "HELD"):
                continue
            if time.time() < info.get("retry_at", 0):
                pending = True
                continue
            box = ctl.inbox(board, role)
            planning = (role == "lead" and not box["actions"] and not total["remaining"]
                        and total["ready"] <= cfg["low_water"] and self.needs_plan())
            if planning:
                box["actions"].append(dict(action="plan", id="POOL", ready=total["ready"],
                                           target=cfg["target"], round=r["plans"] + 1))
            if not box["actions"]:
                info.update(state="IDLE", seen=None, failures=0)
                continue
            signature = sha256_text(json_compact([box["goal"], box["actions"]]))
            if signature == info.get("seen"):
                if info["state"] != "NO_PROGRESS":
                    pending = True
                info["state"] = "NO_PROGRESS"
                continue
            info["turn"] = r["calls"] + 1
            self.launch(role, info, box, signature, planning)
            count += 1
        return bool(count or pending)

    def finish(self, status, reason):
        self.r.update(status=status, reason=reason)
        self.persist()
        self.event(status, reason=reason)
        dashboard(self.root, self.r)
        return 0 if status in ("DONE", "STOPPED", "PAUSED") else 2

    def loop(self):
        r, cfg = self.r, self.config
        idle_since = last_report = 0
        view = None
        while True:
            self.collect()
            b = self.board()
            active = any("active" in a for a in r["roles"].values())
            if self.stop.exists() or b["mode"] == "STOPPED":
                if not active:
                    return self.finish("STOPPED", "收到停止信号")
                if not self.stop.exists():
                    atomic_write(self.stop, now())
            elif time.time() >= r["deadline"]:
                if not active:
                    return self.finish("EXPIRED", "已达授权截止时间")
            elif b["mode"] == "PAUSED":
                if not active:
                    return self.finish("PAUSED", "黑板已暂停")
            elif self.files != {name: digest(self.root / name) for name in self.files}:
                if not active:
                    return self.finish("CHANGED", "配置或脚本改变，已停止新派发，请核对")
            else:
                if not active and r["calls"] >= r["limit"]:
                    finished = (not self.needs_plan() and not r["pool"].get("remaining", len(self.items)) and not b["messages"]
                                and all(t["state"] in ("ACCEPTED", "CANCELLED") for t in b["tasks"]))
                    return self.finish("DONE", "已收尾") if finished else self.finish("LIMIT", "已达唤醒次数上限")
                if r["calls"] < r["limit"]:
                    eligible = {k for k, rec in r["roles"].items() if rec["state"] not in ("HELD", "NO_PROGRESS")}
                    r["pool"] = pool.refill(self.root, self.items, cfg["low_water"], cfg["target"],
                                            eligible=eligible,
                                            allowed=lambda: time.time() < r["deadline"] and not self.stop.exists())
                    if r["pool"]["added"]:
                        self.event("refill", ids=",".join(r["pool"]["added"]))
                    b = self.board()
                    if b["mode"] != "ACTIVE":
                        continue
                if self.dispatch(b):
                    idle_since = 0
                else:
                    idle_since = idle_since or time.time()
                    if time.time() - idle_since >= cfg["idle_seconds"]:
                        if self.stop.exists() or time.time() >= r["deadline"] or self.board()["version"] != b["version"]:
                            continue
                        if (not self.needs_plan() and not r["pool"]["remaining"] and not b["messages"] and
                                all(t["state"] in ("ACCEPTED", "CANCELLED") for t in b["tasks"])):
                            return self.finish("DONE", "待办已清空，取消项请另查黑板")
                        return self.finish("WAITING", "没有可自动推进的任务，请检查适配器、依赖或失败记录")
            marker = (b["version"], r["calls"], tuple(x["state"] for x in r["roles"].values()))
            if view != marker or time.time() - last_report >= 60:
                self.persist()
                dashboard(self.root, r)
                last_report, view = time.time(), marker
            # Check cheap file metadata during long polling intervals. Never call a model here.
            delay = min(cfg["poll_seconds"], 1 if active else 60)
            if idle_since:
                delay = min(delay, max(.05, idle_since + cfg["idle_seconds"] - time.time()))
            for rec in r["roles"].values():
                if rec.get("retry_at", 0) > time.time():
                    delay = min(delay, max(.05, rec["retry_at"] - time.time()))
            until = time.monotonic() + delay
            stamp = self.store.board.stat().st_mtime_ns
            while time.monotonic() < until:
                time.sleep(min(.25, max(0, until - time.monotonic())))
                if self.stop.exists() or time.time() >= r["deadline"] or self.store.board.stat().st_mtime_ns != stamp:
                    break


def stop(root, path):
    auth = Store(root).load_identity()
    authenticate(auth, "lead")
    atomic_write(root / "state/supervisor.stop", now())
    print("停止信号已写入。将中止本轮适配器，不改变黑板的项目模式。")
    # If the parent already crashed, settle its outstanding reservations once guards exit.
    try:
        with file_lock(root / "state/supervisor.lock", timeout=2):
            runtime = read(path)
            for role, info in runtime["roles"].items():
                if info.get("active"):
                    with file_lock(root / f"state/scheduler.{role}.lock", timeout=3):
                        (root / f"state/leases/{role}.json").unlink(missing_ok=True)
                        info.pop("active")
                        info.update(state="HELD", last_reason="cancelled")
            runtime.update(status="STOPPED", reason="人工停止", updated=now())
            save(path, runtime)
            dashboard(root, runtime)
    except TimeoutError:
        print("请用 status 核对停止结果。")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=HERE.parent)
    sub = p.add_subparsers(dest="command", required=True)
    start = sub.add_parser("start", help="启动受限前台调度")
    start.add_argument("--new-cycle", action="store_true", help="明确授权开启新周期，重新计算预算")
    start.add_argument("--hours", type=float, help="缩短配置中的时长")
    resume = sub.add_parser("resume", help="复用原截止时间与调用次数，包括异常退出后")
    resume.add_argument("--retry-failed", action="store_true", help="人工核对后重开已熔断角色")
    sub.add_parser("status", help="查询当前周期与黑板")
    sub.add_parser("stop", help="终止当前周期")
    sub.add_parser("check", help="只校验配置、角色和任务池")
    a = p.parse_args()
    root = a.root.resolve()
    path = root / "state/supervisor.json"
    try:
        require("BB_LEASE_KEY" not in os.environ, "适配器不能启动或控制总调度器")
        require((root / "state/identity.json").is_file(), "请在初始化的项目实例中运行")
        if a.command == "status":
            print(json.dumps(summarize(root, read(path) if path.exists() else {}), indent=2, ensure_ascii=False))
            return 0
        if a.command == "stop":
            require(path.exists(), "没有运行记录")
            stop(root, path)
            return 0
        with file_lock(root / "state/supervisor.lock", timeout=.1):
            engine = Supervisor(root)
            if a.command == "check":
                print(f"配置有效，{len(engine.items)} 个候选，{len(engine.config['handlers'])} 个角色")
                return 0
            engine.begin(a)
            return engine.loop()
    except KeyboardInterrupt:
        print("前台调度中断。已派出的任务仍受原截止时间限制，请用 resume 或 stop。", file=sys.stderr)
        return 130
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        print(f"未能继续调度 · {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
