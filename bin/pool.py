"""Admit approved backlog items only when prerequisites and capacity allow."""

import argparse
from graphlib import CycleError, TopologicalSorter
import json
from pathlib import Path

import blackboardctl as ctl
from board_store import Store, file_lock, require


def _unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "backlog.json 中存在重复字段")
    return obj


def load(root, roles):
    """Validate the entire candidate list before any task can be admitted."""
    path = Path(root) / "config" / "backlog.json"
    if not path.exists():
        return []
    rows = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)
    require(isinstance(rows, list), "backlog.json 须为任务数组")
    workers = set(roles) - {"lead"}
    required = {"id", "owner", "title", "scope", "accept"}
    by_id = {}
    for index, row in enumerate(rows, 1):
        prefix = f"backlog.json 第 {index} 项"
        require(isinstance(row, dict) and required <= row.keys() <= required | {"after", "resource"},
                prefix + " 须包含 id、owner、title、scope、accept，可选 after 和 resource")
        require(all(isinstance(row[k], str) for k in required) and row["owner"] in workers,
                prefix + " 字段类型或执行角色有误")
        deps = row.setdefault("after", [])
        resource = row.setdefault("resource", None)
        require(isinstance(deps, list) and all(isinstance(d, str) for d in deps)
                and len(deps) == len(set(deps)), prefix + " 的 after 须为无重复的 ID 数组")
        require(resource is None or isinstance(resource, str), prefix + " 的 resource 须为资源名")
        try:
            key = ctl.identifier(row["id"])
            for name in ("title", "scope", "accept"):
                row[name] = ctl.label(row[name])
                row[name].encode("utf8")
            for dep in deps:
                ctl.identifier(dep)
            if resource is not None:
                ctl.identifier(resource)
        except (argparse.ArgumentTypeError, UnicodeError) as exc:
            raise ValueError(f"{prefix} · {exc}") from exc
        require(key not in by_id, f"重复的候选任务 ID {key}")
        by_id[key] = row

    # External prerequisites are checked against the live board on every tick.
    graph = {key: [dep for dep in row["after"] if dep in by_id] for key, row in by_id.items()}
    try:
        return [by_id[key] for key in TopologicalSorter(graph).static_order()]
    except CycleError as exc:
        raise ValueError("候选任务循环依赖 " + " → ".join(exc.args[1])) from exc


def _snapshot(store, items, eligible):
    with file_lock(store.root / "state" / "board.lock"):
        board = store.read(store.load_identity())
        tasks = {t["id"]: t for t in board["tasks"]}
        # Reassignment is legal. A reused ID with a different specification is not.
        original = None
        for row in items:
            key = row["id"]
            if key not in tasks:
                continue
            t = tasks[key]
            require(all(t[k] == row[k] for k in ("title", "scope", "accept", "resource", "after")),
                    f"候选任务 {key} 与黑板同名任务的规格不符")
            if t["owner"] != row["owner"]:
                if original is None:
                    original = {e["id"]: e["owner"] for e in store.history() if e["command"] == "add"}
                require(original.get(key) == row["owner"], f"候选任务 {key} 的原负责人不符")

    accepted = {k for k, t in tasks.items() if t["state"] == "ACCEPTED"}
    busy = {t["resource"] for t in tasks.values()
            if t["resource"] and t["state"] in {"IN_PROGRESS", "REVIEW_PENDING"}}

    def eligible_owner(row):
        return eligible is None or row["owner"] in eligible

    def available(row):
        return row["resource"] not in busy and accepted.issuperset(row["after"])

    active = board["mode"] == "ACTIVE"
    ready = sum(active and t["state"] in {"TODO", "REWORK"} and eligible_owner(t)
                and available(t) for t in tasks.values())
    pending = [row for row in items if row["id"] not in tasks]
    # Completed submissions no longer need their worker. Propagate missing,
    # cancelled and unschedulable upstreams through the remaining chain.
    possible = {k for k, t in tasks.items() if t["state"] in {"ACCEPTED", "REVIEW_PENDING"}
                or (t["state"] != "CANCELLED" and eligible_owner(t))}
    waiting, candidates = [], []
    for row in pending:
        if not eligible_owner(row) or not possible.issuperset(row["after"]):
            waiting.append(row["id"])
        else:
            possible.add(row["id"])
            if active and available(row):
                candidates.append(row)
    summary = dict(remaining=len(pending), ready=ready, waiting=waiting)
    return summary, candidates, board["version"]


def refill(root, items, low, target, *, eligible=None, allowed=None):
    """Use load() output, count only schedulable work and recheck limits per add."""
    require(type(low) is int and type(target) is int and 0 <= low <= target and target > 0,
            "任务池水位需要满足 0 ≤ low ≤ target，且 target 为正整数")
    store = Store(Path(root).resolve())
    summary, candidates, version = _snapshot(store, items, eligible)
    added = []
    if summary["ready"] <= low:
        for row in candidates[:target - summary["ready"]]:
            # Data never goes through shell or option parsing. ctl.run rechecks role
            # credentials, global version and ACTIVE mode under the write lock.
            args = argparse.Namespace(root=store.root, command="add", actor="lead",
                                      op=None, expect=version, **row)
            if allowed is not None and not allowed():
                break
            try:
                result = ctl.run(args)
            except ValueError as exc:
                if not str(exc).startswith("黑板版本冲突"):
                    raise
                summary, _, _ = _snapshot(store, items, eligible)
                break
            version = result["version"]
            added.append(row["id"])
            summary["ready"] += 1
            summary["remaining"] -= 1
    return dict(added=added, **summary)
