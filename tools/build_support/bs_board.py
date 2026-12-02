"""bs_board.py - the build board: one JSONL file of unit rows (the only writer).

Depends on: Python stdlib only (fcntl, json, os).
Interface:
  Board(path)
    add(unit_dict) -> row            error (BoardError) if the id exists; fills defaults
    get(id) -> row or None
    rows() -> list of rows           valid rows only, file order
    set_state(id, **fields) -> row   sets updated_at; BoardError if id unknown
    compare_and_set(id, expect, new) -> bool   applies `new` only if every key in
                                     `expect` equals the row's value (one locked read-modify-write)
    next_queued() -> row or None     oldest queued row
    bad_lines() -> list of str       raw lines that are not valid rows
Design: the lock is a SEPARATE file `<path>.lock` (flock); writes go to a temp file in the
same folder and replace the board by os.replace under the lock, so readers never see a
half-written board and a leftover temp file is never read. A rewrite keeps only valid rows;
the raw invalid lines are first appended to `<path>.rejected`, so nothing is silently lost.
"""
import fcntl
import json
import os
import time

STATES = ("queued", "running", "checkpointed", "done", "failed", "needs_look")
DEFAULTS = {"state": "queued", "branch": None, "last_sha": None, "note": None, "pid": None,
            "start_epoch": None, "token": None, "attempt": 0, "exit_status": None,
            "updated_at": None}


class BoardError(Exception):
    pass


def _parse(text):
    """Split file text into (valid rows, bad raw lines). Blank lines are ignored."""
    good, bad = [], []
    for line in text.splitlines():
        if not line.strip():
            continue
        if any("\udc80" <= ch <= "\udcff" for ch in line):   # undecodable bytes (surrogateescape): a bad line, never rewritten as changed text
            bad.append(line)
            continue
        try:
            row = json.loads(line)
        except ValueError:
            bad.append(line)
            continue
        if isinstance(row, dict) and isinstance(row.get("id"), str):
            good.append(row)
        else:
            bad.append(line)
    return good, bad


class Board(object):
    def __init__(self, path):
        self.path = str(path)
        self.lock_path = self.path + ".lock"
        self.rejected_path = self.path + ".rejected"

    # ---- low level -------------------------------------------------------
    def _read_text(self):
        """Only a missing file is an empty board. Any other read error raises BoardError and nothing is written (a read error must never
        look like an empty board). Invalid bytes are kept (surrogateescape) so _parse can reject that line unchanged."""
        try:
            with open(self.path, "r", encoding="utf-8", errors="surrogateescape") as fh:
                return fh.read()
        except FileNotFoundError:
            return ""
        except (IOError, OSError) as exc:
            raise BoardError("cannot read board %s: %s" % (self.path, exc))

    def _locked(self):
        folder = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(folder, exist_ok=True)
        fd = os.open(self.lock_path, os.O_RDWR | os.O_CREAT, 0o644)
        fcntl.flock(fd, fcntl.LOCK_EX)
        return fd

    def _write(self, rows, bad):
        """Caller holds the lock. Save dropped raw lines first, then replace the board."""
        if bad:
            with open(self.rejected_path, "a", encoding="utf-8", errors="surrogateescape") as fh:
                for line in bad:
                    fh.write(line + "\n")
        tmp = "%s.tmp.%d" % (self.path, os.getpid())
        with open(tmp, "w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self.path)

    def _mutate(self, fn):
        """Run fn(rows) under the lock; fn returns (result, changed). Writes if changed."""
        fd = self._locked()
        try:
            rows, bad = _parse(self._read_text())
            result, changed = fn(rows)
            if changed:
                self._write(rows, bad)
            return result
        finally:
            os.close(fd)  # closing releases the flock

    # ---- API -------------------------------------------------------------
    def rows(self):
        return _parse(self._read_text())[0]

    def bad_lines(self):
        return _parse(self._read_text())[1]

    def get(self, unit_id):
        for row in self.rows():
            if row["id"] == unit_id:
                return row
        return None

    def add(self, unit):
        if not isinstance(unit, dict) or not isinstance(unit.get("id"), str) or not unit["id"]:
            raise BoardError("unit needs a string id")
        if unit.get("state", "queued") not in STATES:
            raise BoardError("unknown state: %r" % unit.get("state"))

        def fn(rows):
            if any(r["id"] == unit["id"] for r in rows):
                raise BoardError("unit exists: %s" % unit["id"])
            row = dict(DEFAULTS)
            row.update(unit)
            row["updated_at"] = time.time()
            rows.append(row)
            return dict(row), True
        return self._mutate(fn)

    def set_state(self, unit_id, **fields):
        if "state" in fields and fields["state"] not in STATES:
            raise BoardError("unknown state: %r" % fields["state"])

        def fn(rows):
            for row in rows:
                if row["id"] == unit_id:
                    row.update(fields)
                    row["updated_at"] = time.time()
                    return dict(row), True
            raise BoardError("unknown unit: %s" % unit_id)
        return self._mutate(fn)

    def compare_and_set(self, unit_id, expect, new):
        if "state" in new and new["state"] not in STATES:
            raise BoardError("unknown state: %r" % new["state"])

        def fn(rows):
            for row in rows:
                if row["id"] == unit_id:
                    if all(k in row and row[k] == v for k, v in expect.items()):
                        row.update(new)
                        row["updated_at"] = time.time()
                        return True, True
                    return False, False
            return False, False
        return self._mutate(fn)

    def next_queued(self):
        for row in self.rows():
            if row.get("state") == "queued":
                return row
        return None
