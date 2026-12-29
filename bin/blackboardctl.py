#!/usr/bin/env python3
"""Blackboard Lite · 单机多角色共享任务板。用 子命令 --help 查看参数。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
import re
import secrets
import sys
from pathlib import Path

from board_store import (Store, atomic_write, authenticate, file_lock, json_compact,
                         make_identity, now, require, sha256_text)

# Keep execution and acceptance separate. Each row defines source states and the result.
FLOW = {
    "claim":      ({"TODO", "REWORK"}, "IN_PROGRESS"),
    "checkpoint": ({"IN_PROGRESS"}, "IN_PROGRESS"),
    "block":      ({"IN_PROGRESS"}, "BLOCKED"),
    "submit":     ({"IN_PROGRESS"}, "REVIEW_PENDING"),
    "rework":     ({"REVIEW_PENDING"}, "REWORK"),
    "accept":     ({"REVIEW_PENDING"}, "ACCEPTED"),
    "assign":     ({"BLOCKED", "TODO", "IN_PROGRESS", "REWORK"}, "TODO"),
    "cancel":     ({"TODO", "IN_PROGRESS", "BLOCKED", "REWORK", "REVIEW_PENDING"}, "CANCELLED"),
}
MANAGEMENT = {"plan-done", "add", "assign", "accept", "cancel", "rework", "pause", "resume", "stop", "recover", "plan"}
CONTROL = {"pause": ({"ACTIVE"}, "PAUSED"), "resume": ({"PAUSED"}, "ACTIVE"),
           "stop": ({"ACTIVE", "PAUSED"}, "STOPPED")}


def label(s):
    s = s.strip()
    if not 1 <= len(s) <= 800 or any(ord(c) < 32 for c in s):
        raise argparse.ArgumentTypeError("请输入 1 到 800 字的单行内容")
    return s


def identifier(s):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", s):
        raise argparse.ArgumentTypeError("ID 需以英文字母或数字开头，最多 64 位，可含 . _ -")
    return s


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1], help="指定黑板目录")
    subs = p.add_subparsers(dest="command", required=True)
    init = subs.add_parser("init", help="创建空白黑板，默认使用环境令牌")
    init.add_argument("--project", type=label, required=True)
    init.add_argument("--goal", type=label, required=True)
    init.add_argument("--workers", type=label, nargs="+", default=["worker", "reviewer"])
    init.add_argument("--local", action="store_true", help="可信本机协作，写入只校验角色名")
    subs.add_parser("status", help="全局概况与任务清单")
    subs.add_parser("show", help="一张任务卡").add_argument("id", type=identifier)
    subs.add_parser("inbox", help="给单个角色的待办").add_argument("--actor", required=True)
    subs.add_parser("snapshots", help="列出可恢复版本")
    commands = {
        "plan-done": "本周期无须继续补单", "plan": "调整总目标", "add": "派发任务", "claim": "领取", "checkpoint": "保存进度及下一步",
        "submit": "提交证据", "accept": "验收", "rework": "退回", "block": "报告阻塞",
        "assign": "重新派发", "cancel": "取消", "send": "投递任务消息", "close": "收件人关闭消息",
        "pause": "暂停", "resume": "继续", "stop": "结束", "recover": "恢复到指定快照并暂停",
    }
    for cmd, help_text in commands.items():
        c = subs.add_parser(cmd, help=help_text)
        c.add_argument("--actor", required=True, help="执行角色")
        c.add_argument("--op", type=identifier, help="可选的幂等操作 ID")
        c.add_argument("--expect", type=int, help="要求全局黑板版本匹配")
        if cmd in FLOW or cmd in {"add", "send", "close"}:
            c.add_argument("id", type=identifier, help="任务 ID 或待关闭的消息 ID")
        if cmd in FLOW or cmd == "send":
            c.add_argument("--rev", type=int, required=True, help="所读任务的 rev")
        if cmd not in ("claim", "add"):
            c.add_argument("--note", type=label, required=True, help="进度、说明、理由或新的目标")
        if cmd in ("assign", "add"):
            c.add_argument("--owner", required=True)
        if cmd == "add":
            for key in ("title", "scope", "accept"):
                c.add_argument("--" + key, type=label, required=True)
            c.add_argument("--after", nargs="+", type=identifier, default=[])
            c.add_argument("--resource", type=identifier)
        if cmd == "submit":
            c.add_argument("--evidence", type=label, required=True, help="相对黑板根的 evidence/ 文件")
        if cmd == "send":
            c.add_argument("--to", required=True)
        if cmd == "recover":
            c.add_argument("snapshot", type=identifier, help="快照文件名")
    return p


def init(s, a):
    roles = ["lead", *a.workers]
    require(len(set(roles)) == len(roles) and all(
        re.fullmatch(r"[a-z][a-z0-9_]{0,31}", role) for role in roles),
        "角色需唯一，使用小写字母开头的字母数字下划线，最多 32 位，lead 为保留角色")
    if s.board.exists():
        b = s.read(s.load_identity())
        require([b["project"], b["roles"], b["auth"], b["goal"]] ==
                [a.project, roles, "LOCAL" if a.local else "TOKEN", a.goal],
                "已有其他配置的黑板，不会覆盖")
        return {"result": "EXISTS", "version": b["version"]}
    require(not s.identity.exists() and not s.log.exists() and not s.backups(),
            "已有身份或历史记录，拒绝重新初始化，请检查备份")
    auth = make_identity(roles, a.local)
    b = dict(project=a.project, goal=a.goal, board_id=auth["board_id"], roles=roles, version=0,
             auth="LOCAL" if a.local else "TOKEN", mode="ACTIVE", tasks=[], messages=[])
    (s.root / "evidence").mkdir(exist_ok=True)
    atomic_write(s.identity, json.dumps(auth, indent=2) + "\n")
    s.commit(b, dict(command="init", actor="lead", op="init"))
    return {"result": "CREATED", "version": b["version"], "root": str(s.root), "auth": b["auth"]}


def task(b, key):
    for t in b["tasks"]:
        if t["id"] == key:
            return t
    raise ValueError("找不到任务 " + key)


def waiting(b, t):
    for key in t["after"]:
        state = task(b, key)["state"]
        if state != "ACCEPTED":
            return f"等待 {key} ({state})"
    for other in b["tasks"]:
        if (other["state"] in {"IN_PROGRESS", "REVIEW_PENDING"} and t["resource"]
                and other["resource"] == t["resource"]):
            return "资源占用中 " + other["id"]
    return ""


def inbox(b, actor):
    require(actor in b["roles"], "角色未注册")
    actions = []
    for m in b["messages"]:
        if m["to"] == actor:
            actions.append(dict(m, action="reply"))
    for t in b["tasks"]:
        if actor == "lead":
            action = {"REVIEW_PENDING": "review", "BLOCKED": "unblock"}.get(t["state"])
        elif t["owner"] == actor:
            action = {"IN_PROGRESS": "continue", "TODO": "claim", "REWORK": "claim"}.get(t["state"])
            if action == "claim" and waiting(b, t):
                continue
        else:
            continue
        if action:
            actions.append(dict(t, action=action))
    return dict(version=b["version"], project=b["project"], goal=b["goal"], actor=actor, mode=b["mode"],
                actions=actions if b["mode"] == "ACTIVE" else [])


def proof(root, raw):
    subdir = (root / "evidence").resolve()
    path = (root / raw).resolve()
    require(not Path(raw).is_absolute() and subdir.parent == root and subdir.name == "evidence"
            and subdir in path.parents and path.is_file(), "证据必须是 evidence/ 内的相对文件路径")
    h = hashlib.sha256()
    with path.open("rb") as f:
        first = f.read(65536)
        require(first, "证据不能为空")
        h.update(first)
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return {"path": path.relative_to(root).as_posix(), "sha256": h.hexdigest()}


def change(b, a):
    cmd = a.command
    if cmd in CONTROL:
        allowed, target = CONTROL[cmd]
        require(b["mode"] in allowed, "当前模式不允许此操作")
        b.update(mode=target, control=a.note)
        return
    require(b["mode"] == "ACTIVE" or (b["mode"] == "PAUSED" and cmd == "checkpoint"),
            "当前模式禁止此操作")
    if cmd == "plan-done":
        b["closed_plan"] = os.environ["BB_LEASE_KEY"]
        return
    if cmd == "plan":
        b["goal"] = a.note
        return
    if cmd in {"assign", "add"}:
        require(a.owner in b["roles"][1:], "负责人必须是已注册的执行角色")
    if cmd == "add":
        require(all(t["id"] != a.id for t in b["tasks"]), "任务 ID 已存在")
        for key in a.after:
            require(task(b, key)["state"] != "CANCELLED", "不能依赖已取消任务")
        b["tasks"].append(dict(id=a.id, rev=1, title=a.title, scope=a.scope, accept=a.accept,
                               owner=a.owner, state="TODO", resource=a.resource, after=a.after,
                               note="", progress="", updated=now()))
        return
    if cmd == "close":
        m = next((m for m in b["messages"] if m["id"] == a.id), None)
        require(m and m["to"] == a.actor, "消息不存在或你不是收件人")
        b["messages"].remove(m)
        return
    t = task(b, a.id)
    require(t["rev"] == a.rev, f"任务已更新，请重读 {a.id}，当前 rev={t['rev']}")
    if cmd == "send":
        require(a.to in b["roles"] and a.to != a.actor, "收件人须为其他已注册角色")
        b["messages"].append(dict(id=f"M{b['version']+1}", task=a.id, rev=a.rev,
                                  sender=a.actor, to=a.to, text=a.note))
        return
    if cmd not in MANAGEMENT:
        require(t["owner"] == a.actor, "只有任务负责人可以执行此操作")
    allowed, target = FLOW[cmd]
    require(t["state"] in allowed, f"{t['state']} 不能执行 {cmd}")
    if cmd == "claim":
        reason = waiting(b, t)
        require(not reason, reason)
    if cmd == "cancel":
        children = [x["id"] for x in b["tasks"] if t["id"] in x["after"]
                    and x["state"] not in {"ACCEPTED", "CANCELLED"}]
        require(not children, "请先处理依赖此任务的下游 " + ", ".join(children))
    if cmd == "assign":
        t["owner"] = a.owner
    if cmd == "rework":
        t["returns"] = t.get("returns", 0) + 1
    if cmd in {"assign", "rework"}:
        t.pop("evidence", None)
    if cmd == "submit":
        t["evidence"] = proof(a.root, a.evidence)
    if cmd == "accept":
        require(proof(a.root, t["evidence"]["path"]) == t["evidence"], "证据已改变，请退回重新提交")
    if cmd in {"checkpoint", "submit"}:
        t["progress"] = a.note
    if cmd != "claim":
        t["note"] = a.note
    t.update(state=target, rev=t["rev"] + 1, updated=now())


def verify_lease(a):
    """Fence late writes from cooperative handlers, including their CLI children."""
    key = os.environ.get("BB_LEASE_KEY")
    if key is None:
        require(a.command != "plan-done", "仅限本轮自动规划")
        return {}
    require(a.actor == os.environ.get("BB_ACTOR") and str(a.root) == os.environ.get("BB_ROOT"),
            "适配器与角色或目录不匹配")
    state = a.root / "state"
    path = state / "leases" / (a.actor + ".json")
    lease = json.loads(path.read_text(encoding="utf8"))
    require(lease.get("key") == key and time.time() < lease["deadline"]
            and not (state / "supervisor.stop").exists(), "本次执行授权已过期或撤销")
    require(a.command not in {"recover", "resume", "plan"}, "此操作仅限人工协调")
    if a.command in {"add", "plan-done"}:
        require(lease.get("planning"), "补单未获授权")
    return lease


def run(a):
    a.root = a.root.resolve()
    s = Store(a.root)
    require(a.command == "init" or s.identity.is_file(), "请先初始化黑板，或检查 --root 目录")
    with file_lock(s.root / "state" / "board.lock"):
        if a.command == "init":
            require("BB_LEASE_KEY" not in os.environ, "适配器不允许初始化项目")
            return init(s, a)
        identity = s.load_identity()
        if a.command == "snapshots":
            return {"snapshots": [p.name for p in s.backups()]}
        if a.command != "recover":
            b = s.read(identity)
            if a.command == "inbox":
                return inbox(b, a.actor)
            if a.command == "show":
                return task(b, a.id)
            if a.command == "status":
                summary = {key: b[key] for key in ("project", "goal", "roles", "auth", "mode", "version", "updated")}
                return dict(summary, tasks=[dict(id=t["id"], title=t["title"], owner=t["owner"],
                            state=t["state"], rev=t["rev"], waiting=waiting(b, t)
                            if t["state"] in {"TODO", "REWORK"} else "") for t in b["tasks"]],
                            open_messages=len(b["messages"]))
        lease = verify_lease(a)
        authenticate(identity, a.actor)
        if a.command in MANAGEMENT:
            require(a.actor == "lead", "此操作仅限 lead")
        s.repair_tail()
        if a.command != "recover":
            s.sync(b)
        params = {k: v for k, v in vars(a).items() if k != "root"}
        request = sha256_text(json_compact(params))
        if a.op:
            previous = None
            epoch = 0
            for event in s.history():
                if event["command"] == "recover":
                    epoch = event["version"]
                if event["op"] == a.op:
                    previous = event
            if previous:
                require(previous["version"] >= epoch, "此 ID 早于最近一次恢复，请核对状态后使用新 ID")
                require(previous.get("request") == request, "操作 ID 已用于不同请求")
                return {"result": "REPLAY", "op": a.op, "original_version": previous["version"]}
        if a.command == "recover":
            if a.expect is not None:
                require(s.read(identity)["version"] == a.expect, "黑板版本冲突")
            b = s.recover(identity, a.snapshot)
            b["control"] = a.note
        else:
            require(a.expect is None or a.expect == b["version"], "黑板版本冲突，请重读")
            if lease and a.command == "rework":
                require(task(b, a.id).get("returns", 0) < lease["max_rework"], "超过返工上限，需人工审查")
            if lease and a.command == "add":
                planned = sum(t.get("planned_by") == lease["key"] for t in b["tasks"])
                require(planned < lease["max_add"] and b.get("closed_plan") != lease["key"], "本轮补单已结束")
            change(b, a)
            if lease and a.command == "add":
                b["tasks"][-1]["planned_by"] = lease["key"]
        event = {k: v for k, v in params.items() if k in
                 ("actor", "command", "id", "note", "to", "owner", "snapshot", "rev")}
        event.update(op=a.op or secrets.token_hex(12), request=request)
        if a.command == "send":
            event["message"] = b["messages"][-1]["id"]
        if a.command in FLOW or a.command == "add":
            current = task(b, a.id)
            event.update(state=current["state"], new_rev=current["rev"])
            if a.command in {"submit", "accept"}:
                event["evidence"] = current["evidence"]
        verify_lease(a)
        s.commit(b, event)
        return dict(event, result="APPLIED", version=b["version"], mode=b["mode"])


def main():
    args = parser().parse_args()
    try:
        result = run(args)
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
