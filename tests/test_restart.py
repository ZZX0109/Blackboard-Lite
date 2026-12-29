"""Kill only a temporary supervisor. Its live worker must finish the original job."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

KIT = Path(__file__).resolve().parents[1]
PY = [sys.executable, "-B", "-X", "utf8"]

HANDLER = r'''
import json, os, subprocess, sys, time
from pathlib import Path

actor = os.environ["BB_ACTOR"]
task, = json.load(sys.stdin)["actions"]
with open("calls.log", "a", encoding="utf8") as f:
    print(actor, file=f)

def update(action, *args):
    out = subprocess.check_output([sys.executable, "-X", "utf8", os.environ["BB_CTL"],
        action, task["id"], "--actor", actor, "--rev", str(task["rev"]), *args])
    task["rev"] = json.loads(out)["new_rev"]

path = Path("evidence/result.txt")
if actor == "writer":
    update("claim")
    Path("claimed").touch()
    # Hold the live job until the test observes the replacement supervisor.
    for _ in range(500):
        if Path("release").exists():
            break
        time.sleep(.02)
    else:
        raise SystemExit(4)
    if Path("slow").exists():
        time.sleep(2)
    update("checkpoint", "--note", "prepared")
    path.write_text("finished", encoding="utf8")
    update("submit", "--evidence", path.as_posix(), "--note", "done")
elif actor == "lead" and task["action"] == "review" and path.read_text(encoding="utf8") == "finished":
    update("accept", "--note", "verified")
else:
    raise SystemExit(5)
'''


class SupervisorRestart(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "restart case"
        subprocess.run([*PY, KIT / "new.py", self.root, "--project", "restart", "--goal", "resume",
                        "--workers", "writer", "--local"], check=True, stdout=subprocess.PIPE, timeout=15)
        adapter = "adapters/restart.py"
        (self.root / adapter).write_text(HANDLER, encoding="utf8")
        conf = dict(handlers={"writer": adapter, "lead": adapter}, hours=.02, max_calls=2,
                    max_parallel=1, max_retries=0, timeout_seconds=20, poll_seconds=.1)
        row = dict(id="T1", owner="writer", title="test", scope="result.txt", accept="finished")
        for name, data in (("automation", conf), ("backlog", [row])):
            (self.root / f"config/{name}.json").write_text(json.dumps(data), encoding="utf8")
        self.cmd = [*PY, self.root / "bin/supervisor.py"]
        self.runtime = self.root / "state/supervisor.json"
        self.log = self.root / "logs/supervisor.jsonl"
        self.parents = []
        self.addCleanup(self.shutdown)

    def shutdown(self):
        if not self.runtime.exists() or self.read()["status"] != "DONE":
            subprocess.run([*self.cmd, "stop"], capture_output=True, timeout=12)
        for p in self.parents:
            if p.poll() is None:
                p.kill()
            p.communicate(timeout=5)

    def read(self):
        return json.loads(self.runtime.read_text(encoding="utf8"))

    def launch(self, action, ready):
        proc = subprocess.Popen([*self.cmd, action], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                encoding="utf8")
        self.parents.append(proc)
        end = time.monotonic() + 8
        while not ready():
            if proc.poll() is not None:
                self.fail(proc.communicate()[0])
            if time.monotonic() >= end:
                self.fail(f"timeout waiting for {action}")
            time.sleep(.03)
        return proc

    def finish(self, proc):
        (self.root / "release").touch()
        output, _ = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 0, output)
        state = self.read()
        self.assertEqual((state["status"], state["calls"], state["limit"], state["retries"]),
                         ("DONE", 2, 2, 0), output)
        self.assertEqual((self.root / "calls.log").read_text().splitlines(), ["writer", "lead"])
        audit = (self.root / "logs/audit.jsonl").read_text(encoding="utf8")
        self.assertEqual([json.loads(row)["command"] for row in audit.splitlines()],
                         ["init", "add", "claim", "checkpoint", "submit", "accept"])
        return state

    def test_adopt_live_guard_after_supervisor_crash(self):
        (self.root / "slow").touch()
        first = self.launch("start", (self.root / "claimed").exists)
        first.kill()
        first.communicate(timeout=5)
        original = self.read()
        key = original["roles"]["writer"]["active"]["key"]
        self.assertEqual(original["calls"], 1)
        resumed = self.launch("resume", lambda: '"resume"' in self.log.read_text(encoding="utf8"))
        self.assertEqual(self.read()["roles"]["writer"]["active"]["key"], key)
        final = self.finish(resumed)
        self.assertEqual(final["deadline"], original["deadline"])
        self.assertEqual(final["cycle"], original["cycle"])
        wakes = [json.loads(line) for line in self.log.read_text(encoding="utf8").splitlines()]
        self.assertEqual([e["actor"] for e in wakes if e["event"] == "wake"], ["writer", "lead"])

    def test_watchdog_resumes_only_original_cycle(self):
        # Inject one abrupt parent exit in the disposable project, leaving its guard alone.
        path = self.root / "bin/supervisor.py"
        source = path.read_text(encoding="utf8")
        site = '            self.children[key] = proc'
        self.assertEqual(source.count(site), 1)
        source = source.replace(site, site + """
            marker = self.root / "crashed.once"
            if not marker.exists():
                marker.write_text(self.r["cycle"])
                os._exit(71)
""")
        path.write_text(source, encoding="utf8")
        proc = subprocess.Popen([*PY, self.root/"bin/watchdog.py", "start", "--backoff", ".2"],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf8")
        self.parents.append(proc)
        final = self.finish(proc)
        self.assertEqual((self.root / "crashed.once").read_text(), final["cycle"])
        self.assertEqual(json.loads((self.root/"state/watchdog.json").read_text())["attempt"], 1)

    def test_second_supervisor_cannot_take_over(self):
        first = self.launch("start", (self.root / "claimed").exists)
        other = subprocess.run([*self.cmd, "resume"], capture_output=True, encoding="utf8", timeout=5)
        self.assertEqual(other.returncode, 1)
        self.assertIn("supervisor.lock", other.stderr)
        self.finish(first)


if __name__ == "__main__":
    unittest.main()
