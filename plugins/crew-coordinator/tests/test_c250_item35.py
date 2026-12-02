"""cc 0.25.0 item 35: the Stop hook reads the transcript once; last_exchange takes the lines already read. Run: python3 -B tests/test_c250_item35.py"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: F401  isolate HOME and HARNESS_* first
import builtins, io, json, os, tempfile, unittest
from contextlib import redirect_stdout
from unittest import mock

import test_c220_nudge as C
from test_c220_nudge import H

TWO = "A:\n```bash\na\n```\nB:\n```bash\nb\n```\n"


class Item35(unittest.TestCase):
    def rows(self, text):
        return [json.dumps({"type": "user", "message": {"content": "go"}}),
                json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}})]

    def test_last_exchange_takes_lines_and_opens_nothing(self):
        with mock.patch.object(builtins, "open", side_effect=AssertionError("last_exchange opened a file")):
            self.assertEqual(H.last_exchange(self.rows("hello"))[1], "hello")
        self.assertEqual(H.last_exchange(self.rows("x" * 5000), cap=100)[1], "x" * 100)

    def test_read_tail_reads_the_last_400k_and_a_missing_file_gives_no_lines(self):
        p = os.path.join(tempfile.mkdtemp(), "t.jsonl")
        open(p, "w").write("a\n" * 300000)
        self.assertLessEqual(sum(len(x) + 1 for x in H.read_tail(p)), 400000 + 2)
        self.assertEqual(H.read_tail(p + ".nope"), [])



if __name__ == "__main__":
    unittest.main()
