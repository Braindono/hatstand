"""bs_checkpoint.py - unit end: record the worker branch's commit sha, note path and board state.

Depends on: bs_board (Board), git on PATH.
Interface: checkpoint(board, unit_id, repo, note_path) -> sha (str)
  Raises CheckpointError when the unit is unknown, the tree is dirty (`git status --porcelain`
  not empty, untracked files included), or git fails. Read-only toward the repo: it never
  resets, cleans, stashes or commits anything.
On success the board row gets state `checkpointed`, last_sha and note.
"""
import os
import subprocess

from bs_board import BoardError


class CheckpointError(Exception):
    pass


def _git(repo, *args):
    try:
        proc = subprocess.run(["git", "-C", str(repo)] + list(args), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        raise CheckpointError("git failed: %s" % exc)
    if proc.returncode != 0:
        raise CheckpointError("git %s failed: %s" % (" ".join(args), proc.stderr.strip()))
    return proc.stdout


def checkpoint(board, unit_id, repo, note_path):
    if board.get(unit_id) is None:
        raise CheckpointError("unknown unit: %s" % unit_id)
    dirty = _git(repo, "status", "--porcelain")
    if dirty.strip():
        raise CheckpointError("dirty tree, refusing to checkpoint:\n%s" % dirty.rstrip())
    row = board.get(unit_id)
    top = os.path.realpath(_git(repo, "rev-parse", "--show-toplevel").strip())
    if os.path.realpath(str(repo)) != top:
        raise CheckpointError("repo path %s is not the top of its git tree (%s): refusing" % (repo, top))
    if row.get("repo") and os.path.realpath(str(row["repo"])) != top:
        raise CheckpointError("unit %s belongs to repo %s, not %s" % (unit_id, row["repo"], top))
    branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
    if not row.get("branch") or row["branch"] != branch:
        raise CheckpointError("unit %s is on branch %r, the repo is on %r: refusing" % (unit_id, row.get("branch"), branch))
    sha = _git(repo, "rev-parse", "HEAD").strip()
    try:   # only a running unit moves to checkpointed, atomically (a failed, done or late unit is never set back)
        ok = board.compare_and_set(unit_id, {"state": "running", "branch": branch}, {"state": "checkpointed", "last_sha": sha, "note": str(note_path)})
    except BoardError as exc:
        raise CheckpointError(str(exc))
    if not ok:
        raise CheckpointError("unit %s is not in state running (now %s): refusing" % (unit_id, (board.get(unit_id) or {}).get("state")))
    return sha
