"""COS 上班 · 四位脚本同事接力完成一份咖啡店周报，全程离线。"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
PY = [sys.executable, "-B", "-X", "utf8"]
BACKLOG = [
    dict(id="CUPS", owner="barista", title="统计杯数", scope="evidence/cups.txt",
         accept="统计周末两天的美式和拿铁，核对总杯数"),
    dict(id="CASH", owner="cashier", title="核对营收", scope="evidence/cash.txt",
         accept="逐日核算美式和拿铁的销售额，并汇总"),
    dict(id="REPORT", owner="editor", title="写周报", scope="evidence/report.md",
         accept="引用两项已核对的数据，写出杯数和营收", after=["CUPS", "CASH"]),
]


def demo(root):
    workers = [t["owner"] for t in BACKLOG]
    subprocess.run([*PY, HERE / "new.py", root, "--local", "--project", "周末咖啡店",
                    "--goal", "完成模拟营业周报", "--workers", *workers], check=True,
                   stdout=subprocess.PIPE)
    for directory in ("config", "adapters"):
        (root / directory).mkdir(exist_ok=True)
    shutil.copyfile(HERE / "examples/office.py", root / "adapters/office.py")
    settings = dict(handlers={role: "adapters/office.py" for role in ["lead", *workers]},
                    low_water=0, target=2, poll_seconds=0.15, timeout_seconds=20,
                    max_retries=2, retry_seconds=0.3, max_parallel=2, max_calls=18, hours=0.02)
    for name, data in (("automation", settings), ("backlog", BACKLOG)):
        (root / f"config/{name}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    (root / "sales.json").write_text('{"sat": [16, 11], "sun": [24, 19]}\n', encoding="utf8")

    print("COS 上班 | 周末咖啡店 · 4 个本地脚本 · 0 次模型调用", flush=True)
    print("咖啡师数杯，收银员对账。收银员会在周六结账后故意退出一次。", flush=True)
    subprocess.run([*PY, root / "bin/supervisor.py", "start"], check=True)

    # 核对真实写入的交接顺序，避免把“进程退出成功”误当成任务验收。
    status = json.loads(subprocess.check_output([*PY, root / "bin/blackboardctl.py", "status"]))
    states = {t["id"]: t["state"] for t in status["tasks"]}
    events = [json.loads(line) for line in (root / "logs/audit.jsonl").read_text(encoding="utf8").splitlines()]
    steps = [(e["command"], e.get("id")) for e in events]
    if states != {t["id"]: "ACCEPTED" for t in BACKLOG}:
        raise RuntimeError(f"任务尚未全部验收 {states}")
    if (steps.count(("claim", "CASH")) != 1 or steps.count(("checkpoint", "CASH")) != 1
            or steps.index(("checkpoint", "CASH")) >= steps.index(("submit", "CASH"))):
        raise RuntimeError("收银员没有从同一张任务卡恢复")
    if any(steps.index(("accept", key)) >= steps.index(("add", "REPORT")) for key in ("CUPS", "CASH")):
        raise RuntimeError("周报入板过早")
    report = (root / "evidence/report.md").read_text(encoding="utf8")
    if "共 70 杯" not in report or "合计 1020 元" not in report:
        raise RuntimeError("周报数据不符")
    print("\n收银员从周六账单续做。两项数据验收后，任务池自动补入周报。")
    print(f"3/3 已验收\n\n{report}", end="")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", type=Path, help="保留演示项目，请指定尚不存在的目录")
    args = parser.parse_args()
    if args.keep is not None:
        if args.keep.exists() or args.keep.is_symlink():
            parser.error("目标已存在，请指定新的目录")
        demo(args.keep.absolute())
        print(f"\n项目已保留在 {args.keep.absolute()}")
    else:
        with tempfile.TemporaryDirectory() as tmp:
            demo(Path(tmp) / "office")
        print("\n临时项目已清理。加 --keep office-demo 可保留黑板、证据和运行日志。")


if __name__ == "__main__":
    main()
