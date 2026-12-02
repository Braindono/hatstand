"""Tests for bs_board: concurrency with real processes, CAS race, leftover temp, corrupt lines."""
import multiprocessing
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from bs_board import Board, BoardError  # noqa: E402


def _adder(path, k):
    b = Board(path)
    for i in range(25):
        b.add({"id": "u%d-%d" % (k, i)})


def _caser(path, who, q):
    q.put(Board(path).compare_and_set("x", {"state": "queued"}, {"state": "running", "token": who}))


class BoardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "board.jsonl")

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_defaults_and_duplicate(self):
        b = Board(self.path)
        row = b.add({"id": "a"})
        self.assertEqual(row["state"], "queued")
        self.assertEqual(row["attempt"], 0)
        self.assertIsNone(row["pid"])
        with self.assertRaises(BoardError):
            b.add({"id": "a"})
        self.assertEqual(len(b.rows()), 1)

    def test_set_state_and_next_queued(self):
        b = Board(self.path)
        b.add({"id": "a"})
        b.add({"id": "b"})
        b.set_state("a", state="running", pid=5)
        self.assertEqual(b.get("a")["pid"], 5)
        self.assertEqual(b.next_queued()["id"], "b")
        with self.assertRaises(BoardError):
            b.set_state("zz", state="done")

    def test_four_processes_hundred_rows(self):
        ps = [multiprocessing.Process(target=_adder, args=(self.path, k)) for k in range(4)]
        for p in ps:
            p.start()
        for p in ps:
            p.join(120)
            self.assertEqual(p.exitcode, 0)
        b = Board(self.path)
        self.assertEqual(len(b.rows()), 100)
        self.assertEqual(len(set(r["id"] for r in b.rows())), 100)
        self.assertEqual(b.bad_lines(), [])

    def test_cas_race_one_winner(self):
        b = Board(self.path)
        b.add({"id": "x"})
        q = multiprocessing.Queue()
        ps = [multiprocessing.Process(target=_caser, args=(self.path, "p%d" % i, q)) for i in range(2)]
        for p in ps:
            p.start()
        results = [q.get(timeout=60) for _ in ps]
        for p in ps:
            p.join(60)
        self.assertEqual(sorted(results), [False, True])
        self.assertEqual(b.get("x")["state"], "running")

    def test_cas_mismatch_changes_nothing(self):
        b = Board(self.path)
        b.add({"id": "x"})
        self.assertFalse(b.compare_and_set("x", {"state": "done"}, {"state": "failed"}))
        self.assertEqual(b.get("x")["state"], "queued")
        self.assertFalse(b.compare_and_set("nope", {}, {"state": "failed"}))

    def test_leftover_temp_file_ignored(self):
        b = Board(self.path)
        b.add({"id": "a"})
        with open(self.path + ".tmp.99999", "w") as fh:
            fh.write('{"id": "garbage"')
        self.assertEqual([r["id"] for r in b.rows()], ["a"])
        b.add({"id": "b"})
        self.assertEqual([r["id"] for r in b.rows()], ["a", "b"])

    def test_missing_and_corrupt_file(self):
        b = Board(self.path)
        self.assertEqual(b.rows(), [])
        self.assertIsNone(b.next_queued())
        with open(self.path, "w") as fh:
            fh.write("not json at all\n")
        self.assertEqual(b.rows(), [])
        self.assertEqual(b.bad_lines(), ["not json at all"])

    def test_corrupt_line_saved_to_rejected_on_rewrite(self):
        b = Board(self.path)
        b.add({"id": "a"})
        with open(self.path, "a") as fh:
            fh.write("{broken\n")
        self.assertEqual(b.bad_lines(), ["{broken"])
        b.add({"id": "b"})
        self.assertEqual(b.bad_lines(), [])
        self.assertEqual([r["id"] for r in b.rows()], ["a", "b"])
        with open(self.path + ".rejected") as fh:
            self.assertIn("{broken", fh.read())


class ReadErrorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "board.jsonl")
        self.b = Board(self.path)
        for i in range(3):
            self.b.add({"id": "u%d" % i})

    def tearDown(self):
        os.chmod(self.path, 0o600)
        self.tmp.cleanup()

    def test_unreadable_board_raises_and_is_not_wiped(self):
        os.chmod(self.path, 0)
        try:
            open(self.path).close()
            self.skipTest("running as a user that can read mode 0 files")
        except OSError:
            pass
        with self.assertRaises(BoardError):
            self.b.add({"id": "u9"})
        with self.assertRaises(BoardError):
            self.b.rows()
        os.chmod(self.path, 0o600)
        self.assertEqual([r["id"] for r in self.b.rows()], ["u0", "u1", "u2"])

    def test_invalid_bytes_row_is_rejected_unchanged(self):
        with open(self.path, "ab") as fh:
            fh.write(b'{"id": "bad\xff", "state": "queued"}\n')
        self.assertEqual(len(self.b.bad_lines()), 1)
        self.b.add({"id": "u3"})
        self.assertEqual([r["id"] for r in self.b.rows()], ["u0", "u1", "u2", "u3"])
        with open(self.path + ".rejected", "rb") as fh:
            self.assertIn(b"bad\xff", fh.read())


if __name__ == "__main__":
    unittest.main()
