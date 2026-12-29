"""离线适配器。只处理周末咖啡店演示的三张卡，复用同一套领取、断点、提交流程。"""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROLE = os.environ["BB_ACTOR"]
ROOT = Path(os.environ["BB_ROOT"])
CTL = [sys.executable, "-X", "utf8", os.environ["BB_CTL"], "--root", str(ROOT)]
OWNERS = {"CUPS": "barista", "CASH": "cashier", "REPORT": "editor"}
FILES = {"CUPS": "evidence/cups.txt", "CASH": "evidence/cash.txt", "REPORT": "evidence/report.md"}
# 协调人用手算的对照值独立核验。模拟价格为美式 12 元，拿铁 18 元。
EXPECTED = {
    "CUPS": "美式 40 杯，拿铁 30 杯，共 70 杯。\n",
    "CASH": "周六 390 元，周日 630 元，合计 1020 元。\n",
}
EXPECTED["REPORT"] = "# 周末咖啡店 · 模拟营业周报\n\n" + EXPECTED["CUPS"] + "\n" + EXPECTED["CASH"]


def update(item, action, *args):
    out = subprocess.check_output([*CTL, action, item["id"], "--actor", ROLE,
                                   "--rev", str(item["rev"]), *args])
    item["rev"] = json.loads(out)["new_rev"]


def read(key):
    return (ROOT / FILES[key]).read_text(encoding="utf8")


def produce(item):
    if item["id"] == "REPORT":
        return "# 周末咖啡店 · 模拟营业周报\n\n" + read("CUPS") + "\n" + read("CASH")

    sales = json.loads((ROOT / "sales.json").read_text(encoding="utf8"))
    if item["id"] == "CUPS":
        coffee, latte = (sum(counts) for counts in zip(sales["sat"], sales["sun"]))
        return f"美式 {coffee} 杯，拿铁 {latte} 杯，共 {coffee + latte} 杯。\n"

    # 故障注入。仅在第一次完成周六结算时退出。恢复时直接取已落盘的断点。
    marker = ROOT / "state/cashier.interrupted"
    if not marker.exists():
        coffee, latte = sales["sat"]
        note = f"周六 {12 * coffee + 18 * latte} 元，下一步核对周日"
        update(item, "checkpoint", "--note", note)
        marker.touch(exist_ok=False)
        raise SystemExit(7)
    match = re.fullmatch(r"周六 (\d+) 元，下一步核对周日", item["progress"])
    if item["action"] != "continue" or not match:
        raise RuntimeError("未收到预期的收银断点")
    sat = int(match[1])
    coffee, latte = sales["sun"]
    sun = 12 * coffee + 18 * latte
    return f"周六 {sat} 元，周日 {sun} 元，合计 {sat + sun} 元。\n"


def handle(data):
    if data["project"] != "周末咖啡店" or data["mode"] != "ACTIVE" or ROLE != data["actor"]:
        raise SystemExit("仅处理周末咖啡店演示")
    for item in data["actions"]:
        key = item["id"]
        if key not in FILES or item.get("owner") != OWNERS[key]:
            continue
        if ROLE == "lead" and item["action"] == "review":
            if item["evidence"]["path"] != FILES[key] or read(key) != EXPECTED[key]:
                raise RuntimeError(f"{key} 核验失败")
            update(item, "accept", "--note", "已读证据，和独立核算结果一致")
        elif ROLE == OWNERS[key] and item["action"] in {"claim", "continue"}:
            if item["action"] == "claim":
                update(item, "claim")
            content = produce(item)
            file = ROOT / FILES[key]
            if not file.exists():
                with file.open("x", encoding="utf8") as f:
                    f.write(content)
            elif read(key) != content:
                raise RuntimeError(f"{key} 已有不同内容，请核对")
            update(item, "submit", "--note", "已生成结果，请复核", "--evidence", FILES[key])


if __name__ == "__main__":
    handle(json.load(sys.stdin))
