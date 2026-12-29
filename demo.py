"""Run a local CSV development sprint with five scripted roles and no model requests."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
PY = [sys.executable, "-B", "-X", "utf8"]
WORKERS = {"SPEC": "doubao", "CSV": "deepseek", "CLI": "glm", "QA": "hy4"}


def verify(root):
    events = [json.loads(line) for line in (root / "logs/audit.jsonl").read_text(encoding="utf8").splitlines()]
    sequences = {
        "SPEC": ["add", "claim", "submit", "accept"],
        "CSV": ["add", "claim", "submit", "rework", "claim", "submit", "accept"],
        "CLI": ["add", "claim", "checkpoint", "submit", "accept"],
        "QA": ["add", "claim", "submit", "accept"],
    }
    for key, sequence in sequences.items():
        steps = [evt for evt in events if evt.get("id") == key]
        if [e["command"] for e in steps] != sequence:
            raise RuntimeError(f"任务 {key} 与预期流程不符")
        for e in steps:
            owner = "lead" if e["command"] in ("add", "rework", "accept") else WORKERS[key]
            if e["actor"] != owner:
                raise RuntimeError(f"任务 {key} 角色不符")
    order = [(e["command"], e.get("id")) for e in events]
    for upstream, downstream in [("SPEC", "CSV"), ("SPEC", "CLI"), ("CSV", "QA"), ("CLI", "QA")]:
        if order.index(("accept", upstream)) > order.index(("claim", downstream)):
            raise RuntimeError(f"{downstream} 在 {upstream} 验收前被领取")
    jobs = [json.loads(s) for s in (root / "logs/supervisor.jsonl").read_text(encoding="utf8").splitlines()]
    if not any(e["event"] == "result" and e["actor"] == "glm" and e["reason"] == "exit" for e in jobs):
        raise RuntimeError("未验证 GLM 执行中断")
    print("\n按审计记录复盘")
    print("GPT 发布 4 张 TODO。起初仅 SPEC 满足 READY 条件，豆包交付样例并通过验收。")
    print("CSV 和 CLI 可并行领取。GLM 在断点后意外退出，重启后继续原任务。")
    print("GPT → REWORK ·", next(e["note"] for e in events if e["command"] == "rework"))
    print("DeepSeek 重新领取 CSV 并修复。GPT 验收 CSV 和 CLI 后，HY4 开始回归。")
    print((root / "evidence/qa.md").read_text(encoding="utf8"))
    print("GPT 最终验收通过。4/4 ACCEPTED，1 次返工，1 次断点续跑。")


def demo(root):
    subprocess.run([*PY, HERE / "new.py", root, "--local", "--project", "任务列表 CSV 导出",
                    "--goal", "按状态筛选，保留中文、逗号与双引号", "--workers", *WORKERS.values()],
                   check=True, stdout=subprocess.PIPE)
    (root / "src").mkdir()
    adapter = "adapters/dev_team.py"
    shutil.copyfile(HERE / "examples/dev_team.py", root / adapter)
    settings = dict(handlers=dict.fromkeys(["lead", *WORKERS.values()], adapter), plan_rounds=1,
                    low_water=0, target=4, poll_seconds=.15, timeout_seconds=30, max_retries=2,
                    retry_seconds=.3, max_parallel=2, max_calls=18, hours=.05)
    (root / "config/automation.json").write_text(json.dumps(settings, indent=2) + "\n", encoding="utf8")
    print("任务列表 CSV 导出 · GPT 规划验收，豆包、DeepSeek、GLM、HY4 分工执行。")
    print("五个角色由本地脚本模拟，实际生成并测试 Python 代码。模型调用 0 次。", flush=True)
    subprocess.run([*PY, root / "bin/supervisor.py", "start"], check=True)
    verify(root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", type=Path, help="保留演示项目，请指定尚不存在的目录")
    args = parser.parse_args()
    if args.keep is not None:
        if args.keep.exists() or args.keep.is_symlink():
            parser.error("目标已存在，请指定新的目录")
        demo(args.keep.absolute())
        print(f'试用筛选命令    python "{args.keep / "src/export_tasks.py"}" --state TODO')
    else:
        with tempfile.TemporaryDirectory() as tmp:
            demo(Path(tmp) / "dev-demo")
        print("临时项目已清理。加 --keep dev-demo 可保留代码、证据和运行日志。")


if __name__ == "__main__":
    main()
