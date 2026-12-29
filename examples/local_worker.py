"""离线演示适配器。只认识示例项目中两张写死的任务卡。"""
import json
import os
from pathlib import Path
import subprocess
import sys

ROLE = os.environ["BB_ACTOR"]
CTL = [sys.executable, "-X", "utf8", os.environ["BB_CTL"], "--root", os.environ["BB_ROOT"]]


def update(action, key, rev, *args):
    result = subprocess.run([*CTL, action, key, "--actor", ROLE, "--rev", str(rev), *args],
                            check=True, stdout=subprocess.PIPE, encoding="utf-8")
    return json.loads(result.stdout)["new_rev"]


def handle(data):
    if data["project"] != "书目去重演示" or data["mode"] != "ACTIVE":
        raise SystemExit("只允许离线示例项目")
    for item in data["actions"]:
        key = item["id"]
        if item["action"] != "claim" or (ROLE, key) not in {("editor", "T1"), ("checker", "T2")}:
            continue
        rev = update("claim", key, item["rev"])
        if key == "T1":
            source = Path("input.txt").read_text(encoding="utf8").splitlines()
            unique = list(dict.fromkeys(source))
            rev = update("checkpoint", key, rev, "--note", f"已读 {len(source)} 行，下一步写出去重清单")
            path = "evidence/list.txt"
            content = "\n".join(unique) + "\n"
            note = f"保留原序，共 {len(unique)} 条"
        else:
            rows = Path("evidence/list.txt").read_text(encoding="utf8").splitlines()
            if rows != ["山海经", "史记", "论语"]:
                update("block", key, rev, "--note", "输出与样例不符，请核对源数据")
                return
            path = "evidence/check.txt"
            content = "PASS · 3 条，顺序正确，无重复\n"
            note = "与手工预期逐行比对通过"
        with open(path, "x", encoding="utf8") as f:
            f.write(content)
        update("submit", key, rev, "--note", note, "--evidence", path)
        print(f"{ROLE} · {key} · {note}，等待验收")


if __name__ == "__main__":
    handle(json.load(sys.stdin))
