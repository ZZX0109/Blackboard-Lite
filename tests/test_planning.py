"""Real stdin bridge, planning, idempotence and expired lease checks."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PY = [sys.executable, "-X", "utf8"]

PLANNER = '''
import json, os, sys, subprocess
from pathlib import Path
msg = sys.stdin.buffer.read().decode("utf8")
assert "补单" in msg and '"action": "plan"' in msg
ctl = [sys.executable, "-X", "utf8", os.environ["BB_CTL"]]
if not Path("attempt.txt").exists():
    Path("attempt.txt").write_text("failed")
    sys.exit(8)
if Path("finish").exists():
    subprocess.run(ctl + ["plan-done", "--actor", "lead", "--note", "完成"], check=True)
else:
    def add(n):
        return subprocess.run(ctl + ["add", n, "--actor", "lead", "--owner", "writer",
                                "--title", "稿件", "--scope", "draft.txt", "--accept", "500字"]).returncode
    assert add("T1")==0 and add("T2")!=0
'''


class PlanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "plan"
        subprocess.run([*PY, ROOT/"new.py", self.root, "--local", "--project", "策划",
                        "--goal", "补单", "--workers", "writer"], stdout=subprocess.PIPE, check=True)
        cfg = dict(handlers={"lead": "adapters/cli.py"}, hours=.1, timeout_seconds=10,
                   max_calls=4, plan_rounds=1, max_retries=1, retry_seconds=.1,
                   poll_seconds=.1, low_water=0, target=1)
        (self.root / "config/automation.json").write_text(json.dumps(cfg))
        (self.root / "config/cli.json").write_text(json.dumps({"lead": [*PY, "planner.py"]}))
        (self.root / "planner.py").write_text(PLANNER, encoding="utf8")
        self.ctl = [*PY, self.root/"bin/blackboardctl.py"]

    def launch(self, expected):
        p = subprocess.run([*PY, self.root/"bin/supervisor.py", "start"], capture_output=True, timeout=20)
        self.assertEqual(p.returncode, expected, p.stdout + p.stderr)
        return json.loads((self.root / "state/supervisor.json").read_text(encoding="utf8"))

    def test_unconfigured_cli_is_rejected_without_spending_budget(self):
        (self.root / "config/cli.json").write_text("{}")
        p = subprocess.run([*PY, self.root/"bin/supervisor.py", "start"], capture_output=True, timeout=10)
        self.assertNotEqual(p.returncode, 0)
        self.assertFalse((self.root / "state/supervisor.json").exists())

    def test_failed_planning_retries_without_consuming_round(self):
        run = self.launch(2)
        self.assertEqual((run["plans"], run["calls"], run["status"]), (1, 2, "WAITING"))
        tasks = json.loads(subprocess.check_output(self.ctl + ["status"]))["tasks"]
        self.assertEqual([t["id"] for t in tasks], ["T1"])

    def test_planner_can_decline_more_work(self):
        (self.root / "finish").touch()
        self.assertTrue(self.launch(0)["plan_closed"])

    def test_no_false_success_for_empty_planning(self):
        (self.root / "planner.py").write_text("pass")
        run = self.launch(2)
        self.assertEqual(run["roles"]["lead"]["state"], "HELD")
        self.assertEqual(run["status"], "WAITING")

    def test_expired_or_replaced_lease_cannot_commit(self):
        leases = self.root / "state/leases"
        leases.mkdir()
        env = dict(os.environ, BB_ACTOR="writer", BB_ROOT=str(self.root.resolve()), BB_LEASE_KEY="old")
        subprocess.run(self.ctl + ["add", "X", "--actor", "lead", "--owner", "writer",
                        "--title", "x", "--scope", "x", "--accept", "x"], check=True, capture_output=True)
        for key, end in [("old", 1), ("new", 10**10)]:
            (leases/"writer.json").write_text(json.dumps({"key": key, "deadline": end}))
            p = subprocess.run(self.ctl + ["claim", "X", "--actor", "writer", "--rev", "1"],
                               capture_output=True, env=env)
            self.assertNotEqual(p.returncode, 0)
        self.assertEqual(json.loads(subprocess.check_output(self.ctl + ["show", "X"]))["state"], "TODO")
