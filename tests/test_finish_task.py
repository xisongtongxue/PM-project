"""Use real temporary Git repositories. Only GitHub metadata is simulated."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tooling import finish_task as task


class FinishTaskTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.root)
        self.remote = self.root / "remote.git"
        self.primary = self.root / "checkout"
        self.tree = self.root / "_tasks" / "repo" / "issue-1" / "repo"
        self.branch = "codex/1-demo"
        self.ref = "refs/heads/" + self.branch
        self.git("init", "--bare", "-b", "trunk", str(self.remote))
        self.git("clone", str(self.remote), str(self.primary))
        os.chdir(self.primary)
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("symbolic-ref", "HEAD", "refs/heads/trunk")
        Path(".gitignore").write_text("cache/\n")
        self.git("add", ".gitignore")
        self.git("commit", "-m", "baseline")
        self.git("worktree", "add", "-b", self.branch, str(self.tree))
        (self.tree / "feature").write_text("change")
        self.git("-C", str(self.tree), "add", "feature")
        self.git("-C", str(self.tree), "commit", "-m", "feature")
        self.head = self.git("rev-parse", self.ref)
        self.git("push", "-u", "origin", self.branch)
        self.git("merge", "--squash", self.branch)
        self.git("commit", "-m", "squashed")
        self.git("push", "origin", "trunk")
        self.output = self.tree.parent / "output"
        self.output.mkdir()
        (self.output / "receipt.txt").write_text("evidence")
        repo = {"id": 1, "full_name": "team/repo", "default_branch": "trunk"}
        self.pr = {
            "merged": True, "merge_commit_sha": self.git("rev-parse", "HEAD"),
            "base": {"repo": repo, "ref": "trunk"},
            "head": {"repo": repo, "ref": self.branch, "sha": self.head},
        }
        self.protected = False
        self.open_prs = []
        identity = patch.object(task, "repository", return_value="team/repo")
        identity.start()
        self.addCleanup(identity.stop)
        metadata = patch.object(task, "api", side_effect=self.metadata)
        metadata.start()
        self.addCleanup(metadata.stop)

    def metadata(self, repo, endpoint):
        self.assertEqual(repo, "team/repo")
        if endpoint == "pulls/2":
            return self.pr
        if endpoint == "branches/codex%2F1-demo":
            return {"protected": self.protected, "commit": {"sha": self.head}}
        self.assertIn("state=open", endpoint)
        return self.open_prs

    def git(self, *args):
        return subprocess.check_output(["git", *args], stderr=subprocess.PIPE,
                                       encoding="utf-8").strip()

    def test_squash_and_retry(self):
        plan = task.inspect(2)
        self.assertEqual(plan.tree, self.tree)
        self.assertTrue(self.tree.exists())
        self.assertTrue(self.git("ls-remote", "origin", self.ref))
        task.apply(2, plan)
        self.assertFalse(self.tree.exists())
        self.assertTrue((self.output / "receipt.txt").is_file())
        self.assertFalse(self.git("ls-remote", "origin", self.ref))
        self.assertFalse(self.git("for-each-ref", self.ref))
        again = task.inspect(2)
        self.assertFalse(again.remote or again.local)
        task.apply(2, again)

    def test_remote_already_deleted(self):
        self.git("push", "origin", ":" + self.ref)
        plan = task.inspect(2)
        self.assertFalse(plan.remote)
        task.apply(2, plan)
        self.assertFalse(self.tree.exists())
        self.assertTrue(self.output.exists())

    def test_preserve_dirty_ignored_locked_and_unmerged(self):
        self.pr["merged"] = False
        with self.assertRaises(RuntimeError):
            task.inspect(2)
        self.pr["merged"] = True
        self.open_prs.append({"number": 3})
        with self.assertRaises(RuntimeError):
            task.inspect(2)
        self.open_prs.clear()
        self.protected = True
        with self.assertRaises(RuntimeError):
            task.inspect(2)
        self.protected = False
        self.git("worktree", "lock", str(self.tree))
        with self.assertRaises(RuntimeError):
            task.inspect(2)
        self.git("worktree", "unlock", str(self.tree))
        for name in ("notes.txt", "cache/log"):
            file = self.tree / name
            file.parent.mkdir(exist_ok=True)
            file.write_text("personal")
            with self.assertRaises(RuntimeError):
                task.inspect(2)
            self.assertEqual(file.read_text(), "personal")
            file.unlink()
        self.assertTrue(self.git("ls-remote", "origin", self.ref))

    def test_remote_advanced_after_recheck(self):
        plan = task.inspect(2)
        self.git("commit", "--allow-empty", "-m", "other work")
        new = self.git("rev-parse", "HEAD")
        self.git("push", "origin", "HEAD:refs/heads/other")
        self.git("-C", str(self.remote), "update-ref", self.ref, new)
        with self.assertRaises(RuntimeError):
            task.inspect(2)
        with patch.object(task, "inspect", return_value=plan):
            with self.assertRaises(RuntimeError):
                task.apply(2, plan)
        self.assertTrue(self.tree.exists())
        self.assertEqual(self.git("-C", str(self.remote), "rev-parse", self.ref), new)

    def test_wrong_repository_or_default_or_unreachable_merge(self):
        head = self.pr["head"]
        self.pr["head"] = dict(head, repo={"id": 2})
        with self.assertRaises(RuntimeError):
            task.inspect(2)
        self.pr["head"] = head
        self.pr["base"]["ref"] = "not-trunk"
        with self.assertRaises(RuntimeError):
            task.inspect(2)
        self.pr["base"]["ref"] = "trunk"
        self.pr["merge_commit_sha"] = self.head
        with self.assertRaises(RuntimeError):
            task.inspect(2)
        self.assertTrue(self.tree.exists())

    def test_local_advanced_after_preview(self):
        plan = task.inspect(2)
        self.git("-C", str(self.tree), "commit", "--allow-empty", "-m", "new task")
        with self.assertRaises(RuntimeError):
            task.apply(2, plan)
        self.assertTrue(self.git("ls-remote", "origin", self.ref))
        self.assertTrue(self.tree.exists())
