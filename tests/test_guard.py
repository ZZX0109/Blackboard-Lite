"""Launch disposable Python adapters with real locks and child processes."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
import unittest

BIN = Path(__file__).resolve().parents[1] / "bin"
sys.path.insert(0, str(BIN))
from board_store import atomic_write, file_lock


class GuardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "任务 测试"
        self.root.mkdir()
        self.key = secrets.token_hex(16)
        self.base = self.root / "state/jobs" / self.key
        self.handler = self.root / "test handler.py"
        self.lease = self.root / "state/leases/writer.json"
        self.inbox = {"actor": "writer", "actions": [{"id": "T1", "title": "目录"}]}

    def start(self, body, *, timeout=10, leased=True, handler=None):
        self.handler.write_text(body, encoding="utf-8")
        job = dict(actor="writer", key=self.key, handler=handler or self.handler.name,
                   inbox=self.inbox, deadline=time.time() + timeout)
        atomic_write(self.base.with_suffix(".json"), json.dumps(job))
        if leased:
            atomic_write(self.lease, json.dumps(job))
        env = dict(os.environ, BB_TOKEN_WRITER="test-token", BB_TOKEN_OTHER="other")
        return subprocess.Popen([sys.executable, "-X", "utf8", BIN / "worker_guard.py",
                                 "--root", self.root, "--actor", "writer", "--key", self.key],
                                env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def check(self, proc, reason):
        self.assertEqual(proc.wait(timeout=12), 0)
        result = json.loads(self.base.with_suffix(".result.json").read_text())
        log = (self.root / f"logs/jobs/{self.key}.log").read_text(encoding="utf-8")
        self.assertEqual(result["key"], self.key)
        self.assertEqual(result["reason"], reason, log)
        return log

    def wait_for(self, file):
        end = time.monotonic() + 5
        while not file.exists() and time.monotonic() < end:
            time.sleep(0.02)
        self.assertTrue(file.exists())

    def test_exact_input_and_role(self):
        proc = self.start("""
import json, sys, os
from pathlib import Path
assert Path.cwd() == Path(os.environ["BB_ROOT"])
assert os.environ["BB_ACTOR"] == "writer"
assert os.environ["BB_TOKEN_WRITER"] == "test-token"
assert "BB_TOKEN_OTHER" not in os.environ
assert os.environ["BB_LEASE_KEY"] == %r
print(json.dumps(json.load(sys.stdin)))
""" % self.key)
        self.assertEqual(json.loads(self.check(proc, "ok")), self.inbox)
        self.assertEqual(json.loads(self.base.with_suffix(".heartbeat.json").read_text())["pid"], proc.pid)

    def test_no_lease(self):
        self.check(self.start("raise SystemExit(3)", leased=False), "cancelled")

    def test_invalid_path(self):
        self.check(self.start("", handler="../outside.py"), "error")

    def test_busy(self):
        with file_lock(self.root / "state/scheduler.writer.lock"):
            self.check(self.start("raise SystemExit(5)"), "busy")

    def test_nonzero(self):
        self.check(self.start("raise SystemExit(3)"), "exit")
        self.assertEqual(json.loads(self.base.with_suffix(".result.json").read_text())["code"], 3)

    def test_timeout_while_stdin_unread(self):
        self.inbox["text"] = "x" * 2000000
        self.check(self.start("import time; time.sleep(20)", timeout=1.2), "timeout")

    def test_heartbeat(self):
        proc = self.start("import time; time.sleep(1.8)")
        pulse = self.base.with_suffix(".heartbeat.json")
        self.wait_for(pulse)
        first = json.loads(pulse.read_text())["at"]
        self.check(proc, "ok")
        last = json.loads(pulse.read_text())
        self.assertGreater(last["at"], first)
        self.assertGreater(last["child"], 0)

    @unittest.skipUnless(os.name == "nt", "Windows job object only")
    def test_guard_death_reaps_child(self):
        proc = self.start("""
from pathlib import Path
import time
Path("started").touch()
time.sleep(0.8)
Path("late").touch()
""")
        self.wait_for(self.root / "started")
        proc.kill()
        proc.wait(timeout=5)
        time.sleep(1.0)
        self.assertFalse((self.root / "late").exists())
        self.assertFalse(self.base.with_suffix(".result.json").exists())

    def test_stop(self):
        proc = self.start("import time; time.sleep(20)")
        self.wait_for(self.base.with_suffix(".heartbeat.json"))
        (self.root / "state/supervisor.stop").touch()
        self.check(proc, "cancelled")

    def test_lease_change_stops_tree(self):
        proc = self.start("""
from pathlib import Path
import sys, subprocess, time
subprocess.Popen([sys.executable, "-c", 'import time,pathlib; time.sleep(1); pathlib.Path("late").touch()'])
Path("started").touch()
time.sleep(15)
""")
        self.wait_for(self.root / "started")
        atomic_write(self.lease, "{}")
        self.check(proc, "cancelled")
        time.sleep(1.1)
        self.assertFalse((self.root / "late").exists())


if __name__ == "__main__":
    unittest.main()
