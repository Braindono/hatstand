"""Tests for bs_view: empty board, missing readings, corrupt row, readings line, CLI."""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bs_board import Board  # noqa: E402
import bs_view  # noqa: E402


class ViewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.board_path = os.path.join(self.tmp.name, "board.jsonl")

    def tearDown(self):
        self.tmp.cleanup()

    def test_empty_board_missing_readings(self):
        out = bs_view.render([], os.path.join(self.tmp.name, "none.tsv"), None, now=1000.0)
        self.assertIn("(no units)", out)
        self.assertIn("usage: n/a", out)
        self.assertIn("tokens: n/a", out)

    def test_rows_and_age(self):
        b = Board(self.board_path)
        b.add({"id": "u1"})
        b.set_state("u1", state="checkpointed", last_sha="abcdef0123456789", note="n.md")
        row = b.get("u1")
        out = bs_view.render(b.rows(), now=row["updated_at"] + 600)
        self.assertIn("u1", out)
        self.assertIn("checkpointed", out)
        self.assertIn("abcdef01", out)
        self.assertNotIn("abcdef012", out)
        self.assertIn("10m", out)

    def test_readings_last_line(self):
        rp = os.path.join(self.tmp.name, "readings.tsv")
        with open(rp, "w") as fh:
            fh.write("utc_time\tsource\tweekly_all_pct\tweekly_fable_pct\tfive_hour_pct\tweekly_resets_utc\tnote\n")
            fh.write("t1\tui\t10\t5\t1\tr1\told\n")
            fh.write("t2\tui\t20\t6\t2\tr2\tnewest\n")
        out = bs_view.render([], rp, None, now=1.0)
        self.assertIn("t2", out)
        self.assertIn("20%", out)
        self.assertNotIn("t1", out)

    def test_corrupt_row_and_cli(self):
        b = Board(self.board_path)
        b.add({"id": "u1"})
        with open(self.board_path, "a") as fh:
            fh.write("{oops\n")
        res = subprocess.run([sys.executable, os.path.join(HERE, "..", "bs_view.py"), "--board", self.board_path],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("u1", res.stdout)
        self.assertIn("1 corrupt", res.stdout)

    def test_non_dict_rows_do_not_crash(self):
        out = bs_view.render(["junk", {"id": "x"}], now=5.0)
        self.assertIn("x", out)


if __name__ == "__main__":
    unittest.main()
