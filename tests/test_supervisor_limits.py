"""End-to-end budgets, retry exhaustion and stop behavior, without an external model."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

KIT = Path(__file__).resolve().parents[1]
PYTHON = [sys.executable, "-B", "-X", "utf8"]
ADAPTER = """import json, os, sys, time
from pathlib import Path
inbox = json.load(sys.stdin)
assert inbox["actions"][0]["id"] == "T1"
with Path("invocations.txt").open("a", encoding="utf8") as f:
    print(os.environ["BB_LEASE_KEY"], file=f)
"""


class SupervisorLimits(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "预算 测试"
        self.env = {k: v for k, v in os.environ.items() if not k.upper().startswith("BB_")}
        self.env["PYTHONDONTWRITEBYTECODE"] = "1"
        subprocess.run([*PYTHON, KIT / "new.py", self.root, "--local", "--project", "调度边界",
                        "--goal", "核对预算", "--workers", "writer"],
                       cwd=tmp.name, env=self.env, check=True, timeout=20, stdout=subprocess.PIPE)
        self.cmd = [*PYTHON, self.root / "bin/supervisor.py"]
        self.log = self.root / "invocations.txt"

    def setup_adapter(self, body="", task=True, **options):
        config = dict(handlers={"writer": "adapters/local.py"}, poll_seconds=0.075,
                      retry_seconds=0.1, max_calls=5, timeout_seconds=8, max_retries=1)
        config.update(options)
        (self.root / "config/automation.json").write_text(json.dumps(config), encoding="utf8")
        (self.root / "adapters/local.py").write_text(ADAPTER + body, encoding="utf8")
        if task:
            row = dict(id="T1", title="Title", scope="example", accept="evidence", owner="writer")
            (self.root / "config/backlog.json").write_text(json.dumps([row]), encoding="utf8")

    def invoke(self, *args, code=0):
        result = subprocess.run([*self.cmd, *args], cwd=self.root, env=self.env,
                                capture_output=True, encoding="utf8", timeout=30)
        self.assertEqual(result.returncode, code, (result.stdout, result.stderr))
        return json.loads((self.root / "state/supervisor.json").read_text(encoding="utf8"))

    def verify(self, state, status, calls):
        self.assertEqual((state["status"], state["calls"]), (status, calls), state)
        keys = self.log.read_text(encoding="utf8").splitlines() if self.log.exists() else []
        self.assertEqual(len(keys), calls)
        self.assertEqual(len(set(keys)), calls)
        self.assertNotIn("active", state["roles"]["writer"])

    def test_budget_is_terminal(self):
        self.setup_adapter("sys.exit(7)", max_calls=1, max_retries=4)
        state = self.invoke("start", code=2)
        self.verify(state, "LIMIT", 1)
        self.verify(self.invoke("resume", "--retry-failed", code=1), "LIMIT", 1)

    def test_timeout_exhausts_retries(self):
        self.setup_adapter("time.sleep(30)", timeout_seconds=2)
        state = self.invoke("start", code=2)
        self.verify(state, "WAITING", 2)
        self.assertEqual(state["retries"], 1)
        actor = state["roles"]["writer"]
        self.assertEqual((actor["state"], actor["last_reason"], actor["failures"]),
                         ("HELD", "timeout", 2))
        self.verify(self.invoke("resume", code=2), "WAITING", 2)

    def test_no_progress_and_explicit_retry_keep_budget(self):
        self.setup_adapter(max_calls=2)
        first = self.invoke("start", code=2)
        self.verify(first, "WAITING", 1)
        self.assertEqual(first["roles"]["writer"]["state"], "NO_PROGRESS")
        self.verify(self.invoke("resume", code=2), "WAITING", 1)
        last = self.invoke("resume", "--retry-failed", code=2)
        self.verify(last, "LIMIT", 2)
        for field in ("cycle", "limit", "deadline"):
            self.assertEqual(first[field], last[field])

    def test_stop_cancels_active_job_and_is_terminal(self):
        self.setup_adapter("time.sleep(30)", timeout_seconds=15)
        with subprocess.Popen([*self.cmd, "start"], cwd=self.root, env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            try:
                until = time.monotonic() + 10
                while not self.log.exists() and time.monotonic() < until:
                    time.sleep(0.05)
                self.assertTrue(self.log.exists())
                self.invoke("stop")
                out, err = proc.communicate(timeout=10)
                self.assertEqual(proc.returncode, 0, (out, err))
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
        self.verify(self.invoke("resume", code=1), "STOPPED", 1)

    def test_empty_pool(self):
        self.setup_adapter(task=False)
        self.verify(self.invoke("start"), "DONE", 0)

    def test_deadline_prevents_retry(self):
        self.setup_adapter("time.sleep(30)", max_retries=4)
        state = self.invoke("start", "--hours", str(2 / 3600), code=2)
        self.verify(state, "EXPIRED", 1)
        self.assertGreaterEqual(time.time(), state["deadline"])
        self.verify(self.invoke("resume", code=1), "EXPIRED", 1)


if __name__ == "__main__":
    unittest.main()
