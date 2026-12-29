"""Local Markdown storage, role tokens and recoverable version history."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


@contextmanager
def file_lock(path: Path, timeout=10.0):
    """Keep the inode. Process exit releases the OS lock, even after a crash."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as f:
        if os.name == "nt":
            import msvcrt
            if not f.seek(0, 2):
                f.write(b"\0")
                f.flush()
            f.seek(0)
            def acquire():
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            def acquire():
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        end = time.monotonic() + timeout
        while True:
            try:
                acquire()
                break
            except OSError as exc:
                if time.monotonic() >= end:
                    raise TimeoutError(f"锁超时 {path.name}") from exc
                time.sleep(0.03)
        yield


def token_digest(token: str, salt_hex: str, iterations: int = 200_000) -> str:
    return hashlib.pbkdf2_hmac("sha256", token.encode("utf-8"), bytes.fromhex(salt_hex), iterations).hex()


def now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def json_compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    finally:
        try:
            os.unlink(tmp_name)
        except FileNotFoundError:
            pass


def append_audit(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json_compact(record) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def token(role):
    return os.environ.get("BB_TOKEN_" + role.upper(), "")


def make_identity(roles, local):
    auth = {"board_id": secrets.token_hex(12), "local": local, "roles": {}}
    seen = set()
    for role in roles:
        entry = {}
        if not local:
            secret = token(role)
            require(len(secret.strip()) >= 16 and secret not in seen,
                    f"请为 BB_TOKEN_{role.upper()} 设置独立的环境变量，至少 16 字符")
            seen.add(secret)
            salt = secrets.token_hex(16)
            entry = {"salt": salt, "digest": token_digest(secret, salt)}
        auth["roles"][role] = entry
    return auth


def authenticate(auth, role):
    require(role in auth["roles"], "角色未注册")
    if not auth["local"]:
        entry = auth["roles"][role]
        actual = token_digest(token(role), entry["salt"])
        require(hmac.compare_digest(actual, entry["digest"]), "角色令牌缺失或无效")


def display(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace(
        "[", "&#91;").replace("|", "&#124;").replace(chr(96), "&#96;")


def render(b):
    lines = [f"# {display(b['project'])} · 协作黑板", "",
             f"> {b['mode']} · v{b['version']} · {b['updated']} · {b['auth']}",
             "> 由 blackboardctl.py 生成。请通过命令更新，避免覆盖其他人的进度。", "",
             "## 00 总目标与计划", "", display(b["goal"]), "",
             f"最近操作  ·  {display(b['last']['actor'])} / {b['last']['command']}  "
             + display(b['last'].get('note', '')), ""]
    if b.get("control"):
        lines.extend(["调度说明  ·  " + display(b["control"]), ""])
    for i, role in enumerate(b["roles"], 1):
        lines.extend([f"## {i:02} {role}" + (" · 协调与验收" if i == 1 else " · 执行"), ""])
        if role == "lead":
            group = [t for t in b["tasks"] if t["state"] in ("BLOCKED", "REVIEW_PENDING")]
            lines.append("待处理  ·  " + ("、".join(t["id"] for t in group) or "无"))
        else:
            group = [t for t in b["tasks"] if t["owner"] == role]
            lines.extend(["| 任务 | 状态 | 目标 | 最新进展与下一步 |", "|---|---|---|---|"])
            for t in group:
                lines.append(f"| {t['id']} · r{t['rev']} | {t['state']} | {display(t['title'])} | "
                             f"{display(t['note'] or t['accept'])} |")
            if not group:
                lines.append("| — | 待分配 | — | — |")
        lines.extend(["", "交互（未关闭）", ""])
        notes = [f"- {m['id']} · {m['task']} · {m['sender']} → {role} · {display(m['text'])}"
                 for m in b["messages"] if m["to"] == role]
        lines.extend(notes or ["- 无"])
        lines.append("")
    # One deterministic, machine-readable record. Do not allow comment delimiters inside it.
    data = json_compact(b).replace("<", r"\u003c").replace(">", r"\u003e").replace("--", r"\u002d\u002d")
    return "\n".join(lines) + "\n<!-- BB1 " + data + " -->\n"


def parse(text, identity):
    try:
        b = json.loads(text.rsplit("\n<!-- BB1 ", 1)[1].removesuffix(" -->\n"))
        require(b["board_id"] == identity["board_id"] and b["roles"] == list(identity["roles"]),
                "黑板与本项目身份不匹配")
        require(text == render(b), "黑板被手工修改，请对照快照检查")
        return b
    except (KeyError, TypeError, IndexError, AttributeError, json.JSONDecodeError) as exc:
        raise ValueError("黑板结构损坏，请用 snapshots 查看备份并执行 recover") from exc


class Store:
    def __init__(self, root):
        self.root = root
        self.board = root / "blackboard.md"
        self.identity = root / "state" / "identity.json"
        self.log = root / "logs" / "audit.jsonl"
        self.snapshots = root / "snapshots"

    def load_identity(self):
        require(self.identity.is_file(), "未初始化或缺少 state/identity.json")
        return json.loads(self.identity.read_text(encoding="utf8"))

    def backups(self):
        return sorted(p for p in self.snapshots.glob("v*.md")
                      if re.fullmatch(r"v[0-9]{10}-[a-f0-9]{16}\.md", p.name))

    def repair_tail(self):
        """A record commits with its LF. Save incomplete bytes before truncating."""
        if not self.log.is_file() or not self.log.stat().st_size:
            return
        with self.log.open("r+b") as f:
            size = f.seek(0, 2)
            f.seek(max(0, size - 16384))
            tail = f.read()
            if tail.endswith(b"\n"):
                return
            partial = tail.rsplit(b"\n", 1)[-1]
            require(len(partial) < 16384, "审计日志末行异常，请检查备份")
            backup = self.root / "history" / ("partial-" + secrets.token_hex(8) + ".bak")
            backup.parent.mkdir(parents=True, exist_ok=True)
            backup.write_bytes(partial)
            f.truncate(size - len(partial))
            f.flush()
            os.fsync(f.fileno())

    def history(self):
        if self.log.exists():
            with self.log.open(encoding="utf8") as f:
                for line in f:
                    if line.strip():
                        yield json.loads(line)

    def read(self, identity):
        require(self.board.is_file(), "缺少 blackboard.md，请先检查备份")
        return parse(self.board.read_text(encoding="utf8"), identity)

    def sync(self, b):
        """Complete a pending snapshot/audit after a crash just past os.replace."""
        text = render(b)
        digest = sha256_text(text)
        name = f"v{b['version']:010}-{digest[:16]}.md"
        path = self.snapshots / name
        # The last committed operation is also in the board.
        last = None
        if self.log.exists() and self.log.stat().st_size:
            with self.log.open("rb") as f:
                f.seek(max(0, f.seek(0, 2) - 16384))
                last = json.loads(f.read().splitlines()[-1])
        if not last or last["version"] < b["version"]:
            append_audit(self.log, dict(b["last"], version=b["version"], at=b["updated"], sha256=digest))
        else:
            require(last["version"] == b["version"] and last["sha256"] == digest,
                    "黑板与审计记录冲突，请检查快照并恢复")
        if not path.exists():
            atomic_write(path, text)
        for old in self.backups()[:-20]:
            old.unlink()

    def commit(self, b, event):
        b.update(version=b["version"] + 1, updated=now(), last=event)
        atomic_write(self.board, render(b))
        try:
            self.sync(b)
        except (OSError, ValueError) as exc:
            raise ValueError(f"黑板已提交 v{b['version']}，快照或审计待修复，先查 status。{exc}") from exc

    def recover(self, identity, name):
        paths = self.backups()
        src = next((p for p in paths if p.name == name), None)
        require(src is not None and not src.is_symlink(), "只能指定本项目列出的快照文件名")
        raw = src.read_bytes()
        require(hashlib.sha256(raw).hexdigest()[:16] == name[12:28], "快照校验失败")
        b = parse(raw.decode("utf8"), identity)
        require(b["version"] == int(name[1:11]), "快照版本不符")
        high = int(paths[-1].name[1:11])
        for event in self.history():
            high = max(high, event["version"])
            if event["version"] == b["version"]:
                require(event["sha256"] == hashlib.sha256(raw).hexdigest(), "快照与审计记录不匹配")
        if self.board.exists():
            previous = self.board.read_bytes()
            saved = self.root / "history" / ("before-recover-" + secrets.token_hex(8) + ".bak")
            saved.parent.mkdir(parents=True, exist_ok=True)
            saved.write_bytes(previous)
            try:
                high = max(high, parse(previous.decode("utf8"), identity)["version"])
            except ValueError:
                pass
        b.update(version=high, mode="PAUSED")
        for task in b["tasks"]:
            task["rev"] = high + 1
        return b
