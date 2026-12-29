"""仅在临时目录运行本地假适配器。"""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
import scheduler


def box(rev=1, mode="ACTIVE"):
    actions = [{"id": "T1", "rev": rev, "action": "claim", "title": "整理资料"}] if rev else []
    return {"version": 2, "mode": mode, "actions": actions}


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.args = ["--root", str(self.root), "--actor", "worker"]
        self.script = self.root / "test handler.py"
        self.script.write_text(
            'import json, os, sys\n'
            'from pathlib import Path\n'
            'assert Path.cwd() == Path(os.environ["BB_ROOT"])\n'
            'assert os.environ["BB_ACTOR"] == "worker"\n'
            'assert Path(os.environ["BB_CTL"]).is_absolute()\n'
            'assert os.environ["BB_TOKEN_WORKER"] == "test"\n'
            'assert "BB_TOKEN_OTHER" not in os.environ\n'
            'data = json.load(sys.stdin)\n'
            'with open("calls.txt", "a", encoding="utf-8") as out:\n'
            '    print(json.dumps(data), file=out)\n', encoding="utf-8")
        self.calls = self.root / "calls.txt"

    def execute(self, replies, *flags):
        with patch.object(scheduler, "inbox", side_effect=replies), \
                patch.dict(os.environ, BB_TOKEN_WORKER="test", BB_TOKEN_OTHER="hidden"), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return scheduler.main([*self.args, "--handler", str(self.script), "--interval", "0.001", *flags])

    def test_no_handler_only_reads_once(self):
        fake_ctl = self.root / "blackboardctl.py"
        fake_ctl.write_text(
            'import sys\nassert sys.argv[1:] == ' + repr([*self.args[:2], "inbox", *self.args[2:]]) +
            '\nprint(' + repr(json.dumps(box(), ensure_ascii=False)) + ')', encoding="utf-8")
        with patch.object(scheduler, "CTL", fake_ctl), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(scheduler.main(self.args), 0)
        self.assertEqual(json.loads(out.getvalue()), box())
        self.assertFalse(self.calls.exists())

    def test_skip_idle_duplicate_and_unrelated_changes(self):
        result = self.execute([box(0), box(), dict(box(), version=3), box(2)], "--max-calls", "2")
        self.assertEqual(result, 0)
        self.assertEqual([json.loads(line) for line in self.calls.read_text().splitlines()], [box(), box(2)])

    def test_pause_and_stop(self):
        for mode in ("PAUSED", "STOPPED"):
            self.assertEqual(self.execute([box(mode=mode)]), 0)
        self.assertFalse(self.calls.exists())

    def test_duplicate_scheduler_blocked(self):
        with scheduler.file_lock(self.root / "state" / "scheduler.worker.lock"):
            self.assertEqual(self.execute([box()]), 1)
        self.assertFalse(self.calls.exists())

    def test_error_and_timeout_stop_without_retry(self):
        self.script.write_text("raise SystemExit(4)", encoding="utf-8")
        self.assertEqual(self.execute([box()]), 1)
        self.script.write_text("import time; time.sleep(5)", encoding="utf-8")
        self.assertEqual(self.execute([box()], "--timeout", "0.08"), 1)

    def test_idle_deadline(self):
        self.assertEqual(self.execute([box(0)], "--minutes", "0.001", "--interval", "1"), 0)
        self.assertFalse(self.calls.exists())


if __name__ == "__main__":
    unittest.main()
