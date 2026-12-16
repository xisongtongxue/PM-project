"""Check the review protocol in a temporary repository, across CLI sessions."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / ".agents/skills/aisoft-l3-workpack/scripts/review_gate.py"


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)

    def call(self, *args, version="v1", task="demo", blocked=False):
        p = subprocess.run([sys.executable, "-B", str(SCRIPT), task, version, *args],
                           cwd=self.root, capture_output=True, encoding="utf-8",
                           env={**os.environ, "PYTHONUTF8": "1"})
        self.assertEqual(p.returncode, 2 if blocked else 0, (args, p.stdout, p.stderr))
        return json.loads(p.stdout)

    def accept(self, stage):
        self.call("show", stage, "draft-" + stage)
        self.call("approve", stage, "msg-" + stage,
                  {"direction": "确认设计方向", "requirements": "确认需求"}[stage])

    def test_feedback_is_not_approval_and_previous_draft_expires(self):
        self.call("init", "major-gui")
        self.accept("requirements")
        self.call("show", "direction", "A")
        self.call("approve", "direction", "msg-b", "需要调整", blocked=True)
        self.call("revise", "v2", "major-gui", "改为 B", "direction")
        self.call("approve", "direction", "msg-old", "确认设计方向", blocked=True)
        self.call("check", "direction", version="v2")
        self.call("check", "prototype", version="v2", blocked=True)

    def test_pending_blocks_until_all_answers(self):
        self.call("init", "major-gui")
        self.call("ask", "问题A", "问题B")
        self.call("answer", "问题A", "msg1", "选项A")
        self.assertEqual(self.call("status")["pending"], ["问题B"])
        self.call("show", "requirements", "v1", blocked=True)
        self.call("check", "prototype", blocked=True)
        self.call("answer", "问题B", "msg2", "选项B")
        self.call("check", "develop", blocked=True)

    def test_gui_steps_cannot_be_skipped(self):
        self.call("init", "major-gui")
        self.call("check", "direction", blocked=True)
        self.accept("requirements")
        self.call("check", "direction")
        self.call("check", "prototype", blocked=True)
        self.accept("direction")
        self.call("check", "prototype")
        self.call("show", "prototype", "screens-v1")
        self.call("check", "prototype", blocked=True)
        self.call("approve", "prototype", "msg-ui", "界面可以")
        self.call("check", "develop", blocked=True)
        self.call("show", "start", "plan-v1")
        self.call("approve", "start", "msg-ui", "确认开工", blocked=True)
        self.call("approve", "start", "msg-start", "确认方案，开始开发")
        self.call("check", "develop")
        self.assertFalse(subprocess.check_output(["git", "status", "--porcelain"], cwd=self.root))

    def test_iteration_combines_prototype_and_start(self):
        self.call("init", "iteration-gui")
        self.accept("direction")
        self.call("check", "prototype")
        self.call("show", "combined", "ui+plan-v1")
        self.call("approve", "combined", "msg1", "界面可以", blocked=True)
        self.call("approve", "combined", "msg2", "确认原型和方案，开始开发")
        self.call("check", "develop")

    def test_no_implicit_start_or_shared_approval(self):
        self.call("init", "iteration")
        self.call("approve", "start", "msg", "确认开工", blocked=True)
        self.call("show", "start", "plan")
        for text in ("继续", "默认", "需求没问题", "先不要开工", "确认开工吗？", "界面可以"):
            self.call("approve", "start", "msg", text, blocked=True)
        self.call("approve", "start", "msg", "确认开工")
        self.call("check", "develop", task="other", blocked=True)
        self.call("check", "develop", version="v2", blocked=True)

    def test_pause_and_change_revoke_access(self):
        self.call("init", "iteration")
        self.call("show", "start", "plan")
        self.call("approve", "start", "msg", "确认开工")
        self.call("pause")
        self.call("check", "develop", blocked=True)
        self.call("resume", "msg2", "继续当前任务")
        self.call("check", "develop")
        self.call("revise", "v2", "iteration", "scope changed")
        self.call("check", "develop", blocked=True)
        self.call("check", "develop", version="v2", blocked=True)
        self.call("init", "fix", version="v2", blocked=True)

    def test_explicit_fix_and_unresolved_questions(self):
        self.call("init", "fix")
        self.call("check", "develop", blocked=True)
        self.call("direct", "issue-42", "修复已复现的错误", "项目允许直接修复，预期结果A")
        self.call("check", "develop")
        self.call("ask", "补充问题")
        self.call("check", "develop", blocked=True)
        self.call("answer", "补充问题", "msg3", "补充答案")
        self.call("check", "develop", blocked=True)

    def test_non_gui_major_and_corrupt_history(self):
        self.call("init", "major")
        self.accept("requirements")
        self.call("show", "start", "plan")
        self.call("approve", "start", "msg2", "确认开工")
        self.call("check", "develop")
        next((self.root / ".git/aisoft-l3").glob("*.json")).write_text("{")
        self.call("check", "develop", blocked=True)
