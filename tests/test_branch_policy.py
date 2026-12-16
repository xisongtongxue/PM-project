import unittest
from unittest.mock import patch

from tooling import branch_policy as policy


class BranchPolicyTests(unittest.TestCase):
    def setUp(self):
        self.repo = "owner/project"
        self.disabled = dict(deleteBranchOnMerge=False, viewerPermission="ADMIN", isArchived=False)
        self.enabled = dict(self.disabled, deleteBranchOnMerge=True)

    def test_no_write_for_audit_or_already_enabled(self):
        with patch.object(policy, "read_setting", side_effect=[self.disabled, self.enabled]), \
                patch.object(policy, "run") as run:
            self.assertFalse(policy.check(self.repo, False))
            self.assertTrue(policy.check(self.repo, True))
            run.assert_not_called()

    def test_enable_then_verify(self):
        for after in (self.disabled, self.enabled):
            with patch.object(policy, "read_setting", side_effect=[self.disabled, after]), \
                    patch.object(policy, "repository", return_value=self.repo), \
                    patch.object(policy, "run") as run:
                self.assertEqual(policy.check(self.repo, True), after["deleteBranchOnMerge"])
                run.assert_called_once_with("gh", "api", "--hostname", "github.com", "--method",
                                            "PATCH", "repos/owner/project", "-F",
                                            "delete_branch_on_merge=true", "--silent")

    def test_no_write_if_unauthorized_or_origin_changed(self):
        for info in (dict(self.disabled, viewerPermission="WRITE"),
                     dict(self.disabled, isArchived=True), self.disabled):
            with patch.object(policy, "read_setting", return_value=info), \
                    patch.object(policy, "repository", return_value="other/repo"), \
                    patch.object(policy, "run") as run:
                with self.assertRaises(RuntimeError):
                    policy.check(self.repo, True)
                run.assert_not_called()
