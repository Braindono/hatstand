"""Tests for bs_checkpoint on a temp git repo."""
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from bs_board import Board  # noqa: E402
from bs_checkpoint import checkpoint, CheckpointError  # noqa: E402


def git(repo, *a):
    return subprocess.run(["git", "-C", repo] + list(a), check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, universal_newlines=True).stdout


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q")
        git(self.repo, "config", "user.email", "t@example.invalid")
        git(self.repo, "config", "user.name", "t")
        git(self.repo, "config", "commit.gpgsign", "false")
        with open(os.path.join(self.repo, "f.txt"), "w") as fh:
            fh.write("one\n")
        git(self.repo, "add", "f.txt")
        git(self.repo, "commit", "-q", "-m", "first")
        self.board = Board(os.path.join(self.tmp.name, "board.jsonl"))
        self.branch = git(self.repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
        self.board.add({"id": "u1", "branch": self.branch, "state": "running"})

    def tearDown(self):
        self.tmp.cleanup()

    def test_clean_tree_checkpoints(self):
        sha = checkpoint(self.board, "u1", self.repo, "/n/note.md")
        self.assertEqual(sha, git(self.repo, "rev-parse", "HEAD").strip())
        row = self.board.get("u1")
        self.assertEqual((row["state"], row["last_sha"], row["note"]), ("checkpointed", sha, "/n/note.md"))

    def test_dirty_tree_refused_and_untouched(self):
        path = os.path.join(self.repo, "f.txt")
        with open(path, "a") as fh:
            fh.write("edit\n")
        with open(os.path.join(self.repo, "new.txt"), "w") as fh:
            fh.write("untracked\n")
        before = git(self.repo, "status", "--porcelain")
        with self.assertRaises(CheckpointError):
            checkpoint(self.board, "u1", self.repo, "n")
        self.assertEqual(git(self.repo, "status", "--porcelain"), before)
        with open(path) as fh:
            self.assertEqual(fh.read(), "one\nedit\n")
        self.assertTrue(os.path.exists(os.path.join(self.repo, "new.txt")))
        self.assertEqual(self.board.get("u1")["state"], "running")

    def test_unknown_unit(self):
        with self.assertRaises(CheckpointError):
            checkpoint(self.board, "nope", self.repo, "n")

    def test_wrong_branch_refused(self):
        self.board.add({"id": "u2", "branch": "some-other-branch", "state": "running"})
        with self.assertRaises(CheckpointError):
            checkpoint(self.board, "u2", self.repo, "n")
        self.assertEqual(self.board.get("u2")["state"], "running")
        self.assertIsNone(self.board.get("u2")["last_sha"])

    def test_subfolder_of_repo_refused(self):
        sub = os.path.join(self.repo, "sub")
        os.makedirs(sub)
        with open(os.path.join(sub, "x.txt"), "w") as fh:
            fh.write("x\n")
        git(self.repo, "add", "sub/x.txt")
        git(self.repo, "commit", "-q", "-m", "sub")
        with self.assertRaises(CheckpointError):
            checkpoint(self.board, "u1", sub, "n")
        self.assertEqual(self.board.get("u1")["state"], "running")

    def test_only_a_running_unit_moves(self):
        for st in ("failed", "done", "queued", "needs_look"):
            self.board.add({"id": "s_" + st, "branch": self.branch, "state": st})
            with self.assertRaises(CheckpointError):
                checkpoint(self.board, "s_" + st, self.repo, "n")
            self.assertEqual(self.board.get("s_" + st)["state"], st)


if __name__ == "__main__":
    unittest.main()
