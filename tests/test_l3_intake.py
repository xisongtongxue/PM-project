"""Exercise project detection on isolated directories. No network or writes to a project."""
import json
from pathlib import Path
import runpy
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / ".agents/skills/aisoft-l3-workpack/scripts/detect_project.py"
detect = runpy.run_path(str(SCRIPT))["detect"]
SOURCE = "ahairsoft/aisoft-l3"


class IntakeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.root / ".template-source.json"
        self.guide = self.root / "docs/l3/README.md"

    def configure(self, revision=8, source=SOURCE):
        self.guide.parent.mkdir(parents=True, exist_ok=True)
        self.guide.write_text("guide")
        (self.root / "AGENTS.md").write_text("custom")
        self.config.write_text(json.dumps(dict(schema=1, source_repository=source,
                                               source_branch="main", policy_revision=revision,
                                               rule_paths=["AGENTS.md", "docs/l3/README.md"])))

    def test_new_and_existing(self):
        (self.root / ".git").mkdir()
        self.assertEqual(detect(self.root)["action"], "initialize")
        (self.root / "app.py").touch()
        self.assertEqual(detect(self.root)["action"], "onboard")

    def test_legacy_and_standalone(self):
        self.configure(6, "mCapricorn/dev-collaboration-template")
        self.assertEqual(detect(self.root, 8)["action"], "migrate")
        self.config.unlink()
        self.assertEqual(detect(self.root)["action"], "inspect")
        (self.guide.parent / "CI-SETUP.md").touch()
        self.assertEqual(detect(self.root)["action"], "standalone")

    def test_revisions_and_offline(self):
        self.configure()
        for latest, action in [(9, "upgrade"), (8, "continue"), (7, "inspect"), (None, "unverified")]:
            self.assertEqual(detect(self.root, latest)["action"], action)

    def test_unknown_and_invalid(self):
        self.configure(8, "other/template")
        self.assertEqual(detect(self.root, 8)["action"], "inspect")
        for text in ("{", "null", "{}", self.config.read_text().replace("AGENTS.md", "../outside")):
            self.config.write_text(text)
            self.assertEqual(detect(self.root, 8)["action"], "inspect")

    def test_incomplete_and_fresh_template(self):
        self.configure()
        status = self.root / "docs/status.md"
        status.write_text("待项目初始化", encoding="utf-8")
        self.assertEqual(detect(self.root, 8)["action"], "configure")
        self.guide.unlink()
        self.assertEqual(detect(self.root, 8)["missing"], ["docs/l3/README.md"])
        self.assertEqual(detect(self.root, 8)["action"], "repair")

    def test_repeat_does_not_change_files(self):
        self.configure()
        def snapshot():
            return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.root.rglob("*") if p.is_file()}
        before = snapshot()
        self.assertEqual(detect(self.root, 8), detect(self.root, 8))
        self.assertEqual(before, snapshot())
