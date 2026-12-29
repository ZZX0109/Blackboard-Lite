"""Offline, deterministic role adapter for the CSV development sprint."""
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys

ACTOR = os.environ["BB_ACTOR"]
PY = [sys.executable, "-B", "-X", "utf8"]
SPEC = {"fields": ["id", "title", "state"], "rows": [
    ["T1", "登录,注册", "TODO"], ["T2", '修订"帮助"', "ACCEPTED"]]}
CARDS = {
    "SPEC": ("doubao", "确定字段和边界样例", "evidence/spec.json", "三列，覆盖逗号和双引号", []),
    "CSV": ("deepseek", "实现 CSV 序列化", "src/task_csv.py", "读回后各字段与样例逐字一致", ["SPEC"]),
    "CLI": ("glm", "实现按状态筛选", "src/export_tasks.py", "提供 --state 选项，默认导出全部", ["SPEC"]),
    "QA": ("hy4", "执行端到端回归", "evidence/qa.md", "全量、筛选、空结果均符合预期", ["CSV", "CLI"]),
}

# Deliberately faulty first delivery. The lead actually parses the resulting CSV.
FIRST = '''def emit(rows):
    for row in rows:
        print(",".join(row))
'''
FIXED = '''import csv
import sys


def emit(rows):
    csv.writer(sys.stdout, lineterminator="\\n").writerows(rows)
'''
CLI = '''"""Export the task sample to a UTF-8 CSV stream."""
import argparse
import json
from pathlib import Path
import sys

parser = argparse.ArgumentParser()
parser.add_argument("--state", help="Export tasks matching this exact state")
args = parser.parse_args()

from task_csv import emit

sys.stdout.reconfigure(encoding="utf8", newline="")
spec = Path(__file__).resolve().parents[1] / "evidence/spec.json"
data = json.loads(spec.read_text(encoding="utf8"))
rows = [row for row in data["rows"] if args.state is None or row[2] == args.state]
emit([data["fields"], *rows])
'''


def ctl(*args):
    return json.loads(subprocess.check_output([*PY, os.environ["BB_CTL"], *args, "--actor", ACTOR]))


def change(t, cmd, *args):
    t["rev"] = ctl(cmd, t["id"], "--rev", str(t["rev"]), *args)["new_rev"]


def plan():
    for key, (owner, title, scope, accept, after) in CARDS.items():
        deps = ["--after", *after] if after else []
        ctl("add", key, "--owner", owner, "--title", title, "--scope", scope, "--accept", accept, *deps)


def write(path, text):
    with open(path, "x", encoding="utf8", newline="") as out:
        out.write(text)
    return path


def expect(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def check_cli():
    expect(Path("src/export_tasks.py").read_text(encoding="utf8") == CLI, "CLI 源码有变化")
    return subprocess.check_output([*PY, "src/export_tasks.py", "--help"], encoding="utf8")


def regression():
    expect(Path("src/task_csv.py").read_text(encoding="utf8") == FIXED, "请核对 CSV 修订版")
    check_cli()
    lines = ["# HY4 · 任务导出回归", ""]
    for flag, rows in [([], SPEC["rows"]), (["--state", "TODO"], SPEC["rows"][:1]), (["--state", "REWORK"], [])]:
        cmd = ["src/export_tasks.py", *flag]
        result = subprocess.check_output([*PY, *cmd], encoding="utf8")
        parsed = list(csv.reader(io.StringIO(result)))
        expect(parsed == [SPEC["fields"], *rows], f"回归失败 {cmd}")
        lines.append(f"- PASS · python {' '.join(cmd)} · {len(rows)} 条数据，表头及内容正确")
    return "\n".join(lines) + "\n"


def produce(t):
    key = t["id"]
    path = CARDS[key][2]
    if key == "SPEC":
        return write(path, json.dumps(SPEC, ensure_ascii=False, indent=2) + "\n")
    if key == "CSV":
        retry = t["state"] == "REWORK"
        code = FIXED if retry else FIRST
        if retry:
            expect(Path(path).read_text(encoding="utf8") == FIRST, "工作区与首版不符")
            Path(path).write_text(code, encoding="utf8")
        else:
            write(path, code)
        rows = [SPEC["fields"], *SPEC["rows"]]
        runner = code + "\nimport json, sys\nemit(json.load(sys.stdin))"
        output = subprocess.check_output([*PY, "-I", "-c", runner], input=json.dumps(rows), encoding="utf8")
        return write("evidence/fixed.csv" if retry else "evidence/first.csv", output)
    if key == "CLI":
        if t["action"] == "claim":
            write(path, CLI)
            change(t, "checkpoint", "--note", "已写入命令行入口，下一步检查 --help")
            raise SystemExit(7)  # Simulated interruption. The next inbox must say continue.
        expect(t["action"] == "continue" and "--help" in t["progress"], "缺少 CLI 断点")
        return write("evidence/help.txt", check_cli())
    return write(path, regression())


def review(t):
    key = t["id"]
    path = t["evidence"]["path"]
    if key == "CSV":
        expect(path in ("evidence/first.csv", "evidence/fixed.csv"), "未知的 CSV 证据")
        with open(path, encoding="utf8", newline="") as src:
            rows = list(csv.reader(src))
        if rows != [SPEC["fields"], *SPEC["rows"]]:
            change(t, "rework", "--note", f"标题『登录,注册』未转义，T1 读回 {len(rows[1])} 列，应为 3 列。请用 csv.writer 转义并复测。")
            return
    elif key == "CLI":
        expect("--state" in check_cli(), "未提供筛选参数")
    elif key == "SPEC":
        expect(json.loads(Path("evidence/spec.json").read_text(encoding="utf8")) == SPEC, "样例不符合约定")
    else:
        expect(Path("evidence/qa.md").read_text(encoding="utf8") == regression(), "回归结论不一致")
    change(t, "accept", "--note", "复查通过，符合验收条件")


def main(box):
    expect(box["project"] == "任务列表 CSV 导出" and box["actor"] == ACTOR and box["mode"] == "ACTIVE", "非演示项目")
    for t in box["actions"]:
        if ACTOR == "lead" and t["action"] == "plan":
            plan()
            continue
        expect(CARDS[t["id"]][0] == t["owner"], "任务负责人不符")
        if ACTOR == "lead" and t["action"] == "review":
            review(t)
        elif ACTOR == t["owner"] and t["action"] in ("claim", "continue"):
            if t["action"] == "claim":
                change(t, "claim")
            evidence = produce(t)
            change(t, "submit", "--note", f"已生成 {evidence}，请复核", "--evidence", evidence)


if __name__ == "__main__":
    main(json.load(sys.stdin))
