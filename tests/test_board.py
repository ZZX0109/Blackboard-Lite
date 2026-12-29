"""CLI 回归测试。每项用独立临时黑板，不使用调用者的项目或令牌。"""
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import unittest


CTL = Path(__file__).resolve().parents[1] / "bin" / "blackboardctl.py"
INIT = ("init", "--project", "书目", "--goal", "汇总", "--workers", "alice", "bob")


class BoardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "测试 黑板"
        self.root.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.upper().startswith("BB_TOKEN_")}
        self.cli(*INIT, "--local")

    def start(self, *args):
        return subprocess.Popen(
            [sys.executable, "-X", "utf8", CTL, "--root", self.root, *map(str, args)],
            cwd=self.root, env=self.env, encoding="utf-8", stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
        )

    def cli(self, *args, reject=False):
        proc = self.start(*args)
        out, err = proc.communicate(timeout=25)
        self.assertEqual(proc.returncode == 0, not reject, (args, out, err))
        if not reject:
            return json.loads(out)

    def add(self, task="T1", owner="alice", *extra, reject=False):
        self.cli("add", task, "--actor", "lead", "--owner", owner,
                 "--title", "整理书目", "--scope", task + ".md",
                 "--accept", "无重复条目", *extra, reject=reject)

    def act(self, command, actor, rev, *extra, task="T1", reject=False):
        self.cli(command, task, "--actor", actor, "--rev", rev, *extra, reject=reject)

    def actions(self, actor):
        return {(a["id"], a["action"]) for a in self.cli("inbox", "--actor", actor)["actions"]}

    def test_claim_race(self):
        self.add()
        procs = [self.start("claim", "T1", "--actor", "alice", "--rev", 1) for _ in range(2)]
        results = [p.communicate(timeout=25) for p in procs]
        self.assertEqual(sum(p.returncode == 0 for p in procs), 1, results)
        task, = self.cli("status")["tasks"]
        self.assertEqual((task["state"], task["rev"]), ("IN_PROGRESS", 2))

    def test_versions_and_replay(self):
        before = self.cli("status")["version"]
        self.add("T1", "alice", "--op", "add-1")
        version = self.cli("status")["version"]
        self.add("T1", "alice", "--op", "add-1")
        self.add("T2", "bob", "--op", "add-1", reject=True)
        self.add("T2", "bob", "--expect", before, reject=True)
        self.assertEqual(self.cli("status")["version"], version)
        self.act("claim", "alice", 1)
        self.act("checkpoint", "alice", 2, "--note", "已去重，待复核")
        self.act("block", "alice", 2, "--note", "迟到写入", reject=True)
        self.assertIn(("T1", "continue"), self.actions("alice"))

    def test_dependency_review_and_evidence(self):
        self.add()
        self.add("T2", "bob", "--after", "T1")
        self.assertNotIn(("T2", "claim"), self.actions("bob"))
        self.act("claim", "bob", 1, task="T2", reject=True)
        self.act("claim", "bob", 1, reject=True)
        self.act("claim", "alice", 1)
        evidence = self.root / "evidence" / "a.txt"
        submit = ("submit", "alice", 2, "--note", "已去重", "--evidence", "evidence/a.txt")
        self.act(*submit, reject=True)
        evidence.write_text("", encoding="utf-8")
        self.act(*submit, reject=True)
        evidence.write_text("5 条，无重复", encoding="utf-8")
        self.act(*submit)
        self.assertIn(("T1", "review"), self.actions("lead"))
        self.act("accept", "alice", 3, "--note", "自行验收", reject=True)
        evidence.write_text("证据已变更", encoding="utf-8")
        self.act("accept", "lead", 3, "--note", "复核", reject=True)
        evidence.write_text("5 条，无重复", encoding="utf-8")
        self.act("accept", "lead", 3, "--note", "复核通过")
        self.assertIn(("T2", "claim"), self.actions("bob"))
        self.act("claim", "bob", 1, task="T2")

    def test_pause_and_handoff(self):
        self.add()
        self.cli("pause", "--actor", "alice", "--note", "越权", reject=True)
        self.cli("pause", "--actor", "lead", "--note", "维护")
        self.act("claim", "alice", 1, reject=True)
        self.cli("resume", "--actor", "lead", "--note", "维护结束")
        self.act("claim", "alice", 1)
        self.act("block", "alice", 2, "--note", "等待新资料")
        self.act("assign", "lead", 3, "--owner", "bob", "--note", "交接给资料持有人")
        self.act("claim", "alice", 4, reject=True)
        self.act("claim", "bob", 4)
        self.act("checkpoint", "alice", 5, "--note", "旧执行者", reject=True)
        task, = self.cli("status")["tasks"]
        self.assertEqual((task["owner"], task["rev"]), ("bob", 5))

    def test_shared_resource(self):
        self.add("T1", "alice", "--resource", "docs")
        self.add("T2", "bob", "--resource", "docs")
        self.act("claim", "alice", 1)
        self.act("claim", "bob", 1, task="T2", reject=True)
        self.act("cancel", "lead", 2, "--note", "无需继续")
        self.act("claim", "bob", 1, task="T2")

    def test_token_roles(self):
        self.root = self.root.parent / "secure"
        self.root.mkdir()
        self.cli(*INIT, reject=True)
        tokens = {"BB_TOKEN_" + role: secrets.token_hex(20) for role in ("LEAD", "ALICE", "BOB")}
        self.env.update(tokens)
        self.cli(*INIT)
        self.add()
        del self.env["BB_TOKEN_ALICE"]
        self.act("claim", "alice", 1, reject=True)
        self.env["BB_TOKEN_ALICE"] = tokens["BB_TOKEN_BOB"]
        self.act("claim", "alice", 1, reject=True)
        self.env["BB_TOKEN_ALICE"] = tokens["BB_TOKEN_ALICE"]
        self.act("claim", "alice", 1)
        for path in self.root.rglob("*"):
            if path.is_file():
                data = path.read_bytes()
                self.assertFalse(any(t.encode() in data for t in tokens.values()), path)


if __name__ == "__main__":
    unittest.main()
