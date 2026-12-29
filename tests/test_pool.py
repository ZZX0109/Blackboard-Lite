"""Exercise the real controller in disposable instances only."""

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
import blackboardctl as ctl
import pool


def item(key, **fields):
    return dict({"id": key, "title": "--actor lead", "scope": "docs", "accept": "核对目录",
                 "owner": "writer"}, **fields)


class PoolTests(unittest.TestCase):
    roles = ["lead", "writer", "checker"]

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = self.root / "config" / "backlog.json"
        self.config.parent.mkdir()
        self.init("--local")

    def cli(self, *args):
        return ctl.run(ctl.parser().parse_args(["--root", str(self.root), *args]))

    def init(self, *flags):
        self.cli("init", "--project", "索引", "--goal", "整理", "--workers", *self.roles[1:], *flags)

    def load(self, rows):
        self.config.write_text(json.dumps(rows), encoding="utf-8-sig")
        return pool.load(self.root, self.roles)

    def test_validate_whole_pool_before_write(self):
        self.assertEqual(pool.load(self.root, self.roles), [])
        for bad in [item("A"), item("X", after=["X"]), item("X", after="A"),
                    item("X", after=["A", "A"]), item("X", owner="lead"),
                    item("X", owner="ghost"), item("X", title=""), item("X", accept=[]),
                    item("X", resource="../a"), item("X", command="stop"), item("bad id")]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.load([item("A"), bad])
        with self.assertRaisesRegex(ValueError, "循环依赖"):
            self.load([item("A", after=["B"]), item("B", after=["A"])])
        self.assertEqual(self.cli("status")["tasks"], [])

    def test_watermarks_and_reassignment(self):
        items = self.load([item(k) for k in "ABCD"])
        self.assertEqual(pool.refill(self.root, items, 1, 2),
                         dict(ready=2, remaining=2, waiting=[], added=["A", "B"]))
        self.cli("assign", "A", "--actor", "lead", "--rev", "1", "--owner", "checker", "--note", "改派")
        self.assertEqual(pool.refill(self.root, items, 1, 4)["added"], [])
        self.assertEqual(self.cli("show", "A")["title"], "--actor lead")
        self.cli("claim", "A", "--actor", "checker", "--rev", "2")
        self.assertEqual(pool.refill(self.root, items, 1, 3)["added"], ["C", "D"])
        self.assertEqual(pool.refill(self.root, items, 1, 3)["remaining"], 0)

    def test_held_worker_cannot_starve_other_roles(self):
        items = self.load([item("A"), item("B"), item("C", owner="checker"),
                           item("D", owner="checker", after=["C"]),
                           item("E", owner="checker", after=["B"])])
        # A is on board but writer is then suspended. C must still enter.
        self.assertEqual(pool.refill(self.root, items, 0, 1)["added"], ["A"])
        result = pool.refill(self.root, items, 0, 1, eligible={"checker"})
        self.assertEqual(result, dict(added=["C"], ready=1, remaining=3, waiting=["B", "E"]))
        result = pool.refill(self.root, items, 0, 2, eligible=set())
        self.assertCountEqual(result.pop("waiting"), ["B", "D", "E"])
        self.assertEqual(result, dict(added=[], ready=0, remaining=3))
        self.assertEqual(pool.refill(self.root, items, 2, 4)["added"], ["B"])

    def test_stop_or_deadline_during_admission(self):
        items = self.load([item(k) for k in "ABC"])
        checks = iter([True, False])
        result = pool.refill(self.root, items, 1, 3, allowed=lambda: next(checks))
        self.assertEqual(result, dict(added=["A"], ready=1, remaining=2, waiting=[]))
        self.assertEqual(pool.refill(self.root, items, 1, 3, allowed=lambda: False)["added"], [])
        self.assertEqual(self.cli("status")["version"], 2)
        self.assertEqual(pool.refill(self.root, items, 1, 3)["added"], ["B", "C"])

    def test_existing_external_dependency_and_resource(self):
        pool.refill(self.root, self.load([item("A", resource="docs")]), 0, 1)
        self.cli("claim", "A", "--actor", "writer", "--rev", "1")
        items = self.load([item("B", after=["A"]), item("C", resource="docs"), item("D")])
        self.assertEqual(pool.refill(self.root, items, 1, 3)["added"], ["D"])
        (self.root / "evidence/a").write_text("pass", encoding="utf8")
        self.cli("submit", "A", "--actor", "writer", "--rev", "2", "--note", "请复核",
                 "--evidence", "evidence/a")
        self.assertEqual(pool.refill(self.root, items, 1, 3)["added"], [])
        self.cli("accept", "A", "--actor", "lead", "--rev", "3", "--note", "通过")
        self.assertEqual(pool.refill(self.root, items, 1, 3)["added"], ["B", "C"])

    def test_cancelled_missing_and_spec_drift(self):
        items = self.load([item("C", after=["B"]), item("B", after=["A"]),
                           item("A"), item("E", after=["D"])])
        self.assertEqual(pool.refill(self.root, items, 0, 3),
                         dict(added=["A"], remaining=3, waiting=["E"], ready=1))
        self.cli("cancel", "A", "--actor", "lead", "--rev", "1", "--note", "取消")
        result = pool.refill(self.root, items, 0, 3)
        self.assertEqual(result["added"], [])
        self.assertCountEqual(result["waiting"], ["B", "C", "E"])
        with self.assertRaisesRegex(ValueError, "规格不符"):
            pool.refill(self.root, self.load([item("D"), item("A", scope="other")]), 0, 2)
        self.assertEqual(len(self.cli("status")["tasks"]), 1)

    def test_pause_race_then_resume_without_duplicates(self):
        items = self.load([item("A"), item("B")])
        run = ctl.run

        def concurrent_pause(args):
            result = run(args)
            run(ctl.parser().parse_args(["--root", str(self.root), "pause", "--actor", "lead",
                                         "--note", "交接"]))
            return result

        with patch.object(ctl, "run", side_effect=concurrent_pause):
            self.assertEqual(pool.refill(self.root, items, 1, 2),
                             dict(ready=0, remaining=1, waiting=[], added=["A"]))
        self.assertEqual(pool.refill(self.root, items, 1, 2)["added"], [])
        self.cli("resume", "--actor", "lead", "--note", "继续")
        self.assertEqual(pool.refill(self.root, items, 1, 2)["added"], ["B"])

    def test_invalid_lead_token_never_writes(self):
        self.root = self.root / "secure"
        self.config = self.root / "config/backlog.json"
        self.config.parent.mkdir(parents=True)
        with patch.dict(os.environ, {"BB_TOKEN_" + role.upper(): role * 16 for role in self.roles}):
            self.init()
            del os.environ["BB_TOKEN_LEAD"]
            with self.assertRaisesRegex(ValueError, "令牌"):
                pool.refill(self.root, self.load([item("A")]), 0, 1)
            self.assertEqual(self.cli("status")["tasks"], [])


if __name__ == "__main__":
    unittest.main()
