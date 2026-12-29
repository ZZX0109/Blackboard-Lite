"""Checks for handover, restore and damaged files."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
import blackboardctl as bb


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.board = self.root / "blackboard.md"
        self.audit = self.root / "logs" / "audit.jsonl"
        self.init = ("init", "--local", "--project", "本地", "--goal", "查漏", "--workers", "writer", "qa")
        self.add = ("add", "T1", "--owner", "writer", "--title", "分类 | <!-- --> --> <b>",
                    "--scope", "list.md", "--accept", "有两类", "--op", "add-one")
        self.cli(*self.init)
        self.cli(*self.add)

    def cli(self, cmd, *args, actor="lead"):
        if cmd not in {"status", "show", "snapshots", "init"}:
            args = (*args, "--actor", actor)
        return bb.run(bb.parser().parse_args(["--root", str(self.root), cmd, *args]))

    def test_no_overwrite_or_dependency_deadlock(self):
        self.assertEqual(self.cli(*self.init)["result"], "EXISTS")
        self.assertEqual(self.cli("status")["version"], 2)
        self.cli("add", "T2", "--owner", "qa", "--title", "查漏", "--scope", "report",
                 "--accept", "无缺", "--after", "T1")
        with self.assertRaisesRegex(ValueError, "T2"):
            self.cli("cancel", "T1", "--rev", "1", "--note", "跳过")
        self.assertEqual(self.board.read_text(encoding="utf8").count("<!--"), 1)

    def test_restore_corrupt_board_keeps_original_and_rejects_old_worker(self):
        self.cli("claim", "T1", "--rev", "1", actor="writer")
        chosen = self.cli("snapshots")["snapshots"][-1]
        self.cli("checkpoint", "T1", "--rev", "2", "--note", "待核对", actor="writer")
        self.board.write_bytes(b"\xffBROKEN")
        self.cli("recover", chosen, "--note", "备份回退")
        self.assertEqual(next((self.root / "history").glob("*.bak")).read_bytes(), b"\xffBROKEN")
        self.assertEqual(self.cli("status")["mode"], "PAUSED")
        self.assertEqual(self.cli("show", "T1")["rev"], 5)
        self.cli("resume", "--note", "已核对")
        with self.assertRaisesRegex(ValueError, "rev"):
            self.cli("submit", "T1", "--rev", "3", "--note", "迟交", "--evidence", "x", actor="writer")

    def test_rollback_old_op_and_tampered_snapshot(self):
        original, modified = self.cli("snapshots")["snapshots"]
        path = self.root / "snapshots" / modified
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "校验"):
            self.cli("recover", modified, "--note", "拒绝")
        self.cli("recover", original, "--note", "回退")
        self.cli("resume", "--note", "继续")
        with self.assertRaisesRegex(ValueError, "早于"):
            self.cli(*self.add)

    def test_retention_replay_and_torn_last_log_line(self):
        self.audit.write_bytes(self.audit.read_bytes()[:-7])
        self.assertEqual(self.cli(*self.add)["result"], "REPLAY")
        for i in range(21):
            self.cli("plan", "--note", str(i))
        self.assertEqual(len(self.cli("snapshots")["snapshots"]), 20)
        self.assertEqual([json.loads(line)["version"] for line in
                          self.audit.read_text(encoding="utf8").splitlines()], list(range(1, 24)))
        self.assertEqual(self.cli(*self.add)["result"], "REPLAY")

    def test_message_and_stop(self):
        m = self.cli("send", "T1", "--rev", "1", "--to", "qa", "--note", "请看范围")["message"]
        self.assertEqual(self.cli("inbox", actor="qa")["actions"][0]["action"], "reply")
        with self.assertRaises(ValueError):
            self.cli("close", m, "--note", "越权")
        self.cli("close", m, "--note", "已看", actor="qa")
        self.assertFalse(self.cli("inbox", actor="qa")["actions"])
        self.cli("stop", "--note", "结束")
        self.assertFalse(self.cli("inbox", actor="writer")["actions"])
        with self.assertRaises(ValueError):
            self.cli("resume", "--note", "禁止")

    def test_rework_and_scope(self):
        self.cli("claim", "T1", "--rev", "1", actor="writer")
        with self.assertRaisesRegex(ValueError, "evidence"):
            self.cli("submit", "T1", "--rev", "2", "--note", "越界", "--evidence", "evidence/../blackboard.md", actor="writer")
        (self.root / "evidence/result").write_bytes(b"proof")
        self.cli("submit", "T1", "--rev", "2", "--note", "完成", "--evidence", "evidence/result", actor="writer")
        self.cli("rework", "T1", "--rev", "3", "--note", "缺少对照")
        self.assertNotIn("evidence", self.cli("show", "T1"))
        self.cli("claim", "T1", "--rev", "4", actor="writer")
        self.assertEqual(self.cli("show", "T1")["note"], "缺少对照")
