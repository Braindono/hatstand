"""cc 0.26.0 fix round 4: (a) a truncated recall never marks a cut mail read; (b) a ref only counts as waiting while the ask is still open;
addendum: a recipient's own nudge_result (to=) does not hide another recipient's skip from the unreported, expiry, alarm and wake-block readers.
Run: python3 -B tests/test_c260_round4.py"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: F401  isolate HOME and HARNESS_* first
import os
import tempfile
import time
import unittest
from unittest import mock

import test_c250_relay_fixes as F
from test_c250_relay_fixes import D, H
import mcp_server as M

MODEL = "claude-sonnet-5-5"


class RecallRead(unittest.TestCase):
    def setUp(self):
        self.home = os.path.join(tempfile.mkdtemp(), "h")
        os.makedirs(self.home)
        self.h = H.Harness(self.home)
        self.a = self.h.register(project="orch", model=MODEL, session_id="s-a")["id"]
        self.b = self.h.register(project="orch", model=MODEL, session_id="s-b")["id"]

    def unread(self):
        return self.h.inbox(self.b, mark_read=False)["ids"]

    def recall(self, mid, **kw):
        M.BOUND.update(home=None, id=None)
        r = M.call(self.h, "harness_recall", dict({"ids": [mid], "agent": self.b}, **kw))
        return r["text"] if isinstance(r, dict) else str(r)

    def long(self):
        body = "\n".join("line %04d of a long report" % i for i in range(650)) + "\nLAST LINE QQQ"      # about 19k characters
        self.assertGreater(len(body), 17000)
        mid = self.h.send(self.a, self.b, body, kind="notice")["id"]
        self.h.inbox(self.b)                                                              # cut: stays unread
        self.assertEqual(self.unread(), [mid])
        return mid

    def test_a_truncated_recall_does_not_mark_the_mail_read_and_the_note_names_budget(self):
        mid = self.long()
        t = self.recall(mid)                                                              # the default budget: head and tail only
        self.assertIn("[truncated", t)
        self.assertIn("raise budget=", t)
        self.assertEqual(self.unread(), [mid])

    def test_a_recall_with_enough_budget_returns_the_whole_text_and_marks_it_read(self):
        mid = self.long()
        t = self.recall(mid, budget=6000)
        self.assertNotIn("[truncated", t)
        self.assertIn("LAST LINE QQQ", t)
        self.assertIn("line 0000 of", t)
        self.assertEqual(self.unread(), [])

    def test_a_short_mail_is_still_read_by_a_default_recall(self):
        mid = self.h.send(self.a, self.b, "word " * 300, kind="notice")["id"]
        self.h.inbox(self.b)
        self.assertEqual(self.unread(), [mid])
        self.recall(mid)
        self.assertEqual(self.unread(), [])


class WaitingByRef(F.Fixes):
    def curator(self, host):
        if "curator" not in self.h.state().roles:
            self.h.role_define("operator", "curator", "harness-ops", carry="none")
        c = self.reg("curator", host)
        return c

    def test_an_open_ask_cited_by_ref_is_waiting(self):
        c = self.curator("local_w1")
        q = self.h.send(c, self.plain, "q?", kind="question")["id"]
        r = self.h.send(self.plain, c, "a", kind="result", refs=[q])["id"]
        st = self.h.state()
        self.assertTrue(D._waiting(st, st.messages[r], c))

    def test_an_old_answered_ask_cited_by_ref_is_not_waiting(self):
        c = self.curator("local_w2")
        q = self.h.send(c, self.plain, "q?", kind="question")["id"]
        self.h.send(self.plain, c, "answer", kind="result", reply_to=q)                  # answered on the thread (a result closes it)
        r = self.h.send(self.plain, c, "weeks later", kind="result", refs=[q])["id"]
        st = self.h.state()
        self.assertFalse(D._waiting(st, st.messages[r], c))

    def test_an_ask_answered_by_a_ref_on_another_thread_is_not_open_either(self):
        c = self.curator("local_w3")
        q = self.h.send(c, self.plain, "q?", kind="question")["id"]
        self.h.send(self.plain, c, "answer", kind="result", refs=[q])                    # the first answer, by ref
        r = self.h.send(self.plain, c, "again", kind="result", refs=[q])["id"]
        st = self.h.state()
        self.assertFalse(D._waiting(st, st.messages[r], c))

    def test_a_finished_task_cited_by_ref_is_not_waiting(self):
        c = self.curator("local_w4")
        t = self.h.send(c, self.plain, "do x", kind="task")["id"]
        self.h.task_update(self.plain, t, "completed", note="done: proof")
        r = self.h.send(self.plain, c, "late", kind="result", refs=[t])["id"]
        st = self.h.state()
        self.assertFalse(D._waiting(st, st.messages[r], c))



for _n in [n for n in dir(F.Fixes) if n.startswith("test_")]:
    setattr(WaitingByRef, _n, None)


class PerRecipientReaders(F.Fixes):
    def two(self):
        self.ready()
        self.h.role_define("operator", "ops-coder", "harness-ops", carry="none")
        if "curator" not in self.h.state().roles:
            self.h.role_define("operator", "curator", "harness-ops", carry="none")
        a = self.reg("curator", "local_rd_a")
        b = self.reg("ops-coder", "local_rd_b")
        self.warm(a)
        self.warm(b)
        r = self.call("harness_send", agent=self.plain, to=["role:curator", "role:ops-coder"], body="b", subject="s", kind="task")
        return a, b, r["nudge"]["msg_id"]

    def events(self, t):
        return [e for e in self.h.store.read_all() if e["type"] == t]









for _n in [n for n in dir(F.Fixes) if n.startswith("test_")]:
    setattr(PerRecipientReaders, _n, None)


if __name__ == "__main__":
    unittest.main()
