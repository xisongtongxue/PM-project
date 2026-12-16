"""Offline tests. Run python -B -m unittest discover -s maintenance."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import upgrade as u


class Controls(unittest.TestCase):
    def test_private_registry_outside_repositories(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = {"source": root / "source", "projects": {"org/example": {"path": root / "target"}}}
            u.separate(config, root / "private" / "registry.json")
            for name in ["source", "target"]:
                self.assertRaises(u.Stop, u.separate, config, root / name / "registry.json")
            config["projects"][u.SOURCE] = {"path": root / "source"}
            self.assertRaises(u.Stop, u.separate, config, root / "registry.json")

    def test_risk(self):
        self.assertEqual(u.classify("AGENTS.md", "old", "new"), "rules")
        self.assertEqual(u.classify("tests/test_review.py", None, "print(1)"), "tools")
        for name, text in [("app.py", "code"), ("tooling/branch_policy.py", "admin"),
                           ("SECURITY.md", "change"), ("AGENTS.md", "允许新增权限"),
                           ("AGENTS.md", None), ("tests/test_x.py", "GITHUB_TOKEN")]:
            with self.subTest(name):
                self.assertRaises(u.Stop, u.classify, name, "", text)

    def test_ci_never_replaces_existing_steps(self):
        ci = "steps:\n"
        tests = ("      - name: Test updates\n"
                 "        run: python3 -B -m unittest discover -s tests -p test_a.py\n")
        self.assertEqual(u.classify(u.CI, ci, ci + tests), "tools")
        for candidate in [ci + "permissions: write-all", ci + "  run: deploy", tests,
                          ci + tests + "        env: {}\n"]:
            self.assertRaises(u.Stop, u.classify, u.CI, ci, candidate)

    def test_preserves_project_differences(self):
        self.assertEqual(u.combine("AGENTS.md", "intro\nbase", "intro\nnew\nbase",
                                   "intro\ncustom"), "intro\nnew\ncustom")
        for local in [None, "changed", "intro\nintro\n"]:
            self.assertRaises(u.Stop, u.combine, "AGENTS.md", "intro\n", "intro\nnew\n", local)
        self.assertRaises(u.Stop, u.combine, "tests/test_a.py", "old", "new", "custom")

    def test_missing_or_red_ci(self):
        for checks in [[], [{"name": "other", "conclusion": "SUCCESS"}],
                       [{"name": "repository", "conclusion": "FAILURE"}]]:
            self.assertRaises(u.Stop, u.ready, checks)

    def test_merge_identity(self):
        state = dict(base="base", head="head", branch="b", count=3)
        pr = dict(state="OPEN", baseRefName="main", baseRefOid="base", headRefOid="head",
                  headRefName="b", changedFiles=3, isCrossRepository=False, isDraft=False,
                  reviewDecision=None, mergeStateStatus="CLEAN",
                  statusCheckRollup=[dict(name="repository", conclusion="SUCCESS")])
        u.verify_pr(pr, state)
        for key, value in dict(baseRefOid="new", headRefOid="new", changedFiles=4,
                               isCrossRepository=True, reviewDecision="REVIEW_REQUIRED",
                               mergeStateStatus="DIRTY", isDraft=True).items():
            self.assertRaises(u.Stop, u.verify_pr, {**pr, key: value}, state)

    def test_only_verified_pointer_without_intervening_work(self):
        record = dict(verified=True, base="old", merged="new")
        with patch.object(u, "tree", return_value={"lib": ("160000", "old")}), \
                patch.object(u, "git", return_value="https://github.com/org/lib.git"):
            self.assertEqual(u.pin(None, "base", "lib", "org/lib", record), "new")
            for change in [dict(verified=False), dict(base="business")]:
                self.assertRaises(u.Stop, u.pin, None, "base", "lib", "org/lib", {**record, **change})

    def test_index_and_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            u.git(root, "init", "-q")
            (root / u.META).write_text("old")
            u.git(root, "add", u.META)
            u.git(root, "-c", "user.name=Test", "-c", "user.email=t@example.invalid", "commit", "-qm", "test")
            (root / "user.txt").write_text("keep")
            u.git(root, "add", "user.txt")
            original = u.git(root, "write-tree")
            files = {"docs/l3/README.md": "guide", u.META: "new"}
            oid, count = u.build(root, "HEAD", files, {})
            self.assertEqual(count, 2)
            self.assertEqual(u.git(root, "write-tree"), original)
            self.assertNotIn("user.txt", u.tree(root, oid))
            u.local_apply(root, files, root / "backup")
            self.assertEqual((root / "backup" / u.META).read_text(), "old")
            self.assertEqual(json.loads((root / "backup/new-files.json").read_text()), ["docs/l3/README.md"])
            self.assertEqual((root / "user.txt").read_text(), "keep")
