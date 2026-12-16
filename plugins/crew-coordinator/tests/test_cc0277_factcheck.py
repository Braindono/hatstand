"""Tests for factcheck.py, ledger_view.py and factcheck_hook.py (his order B, 12-11), synthetic only. Run: python3 -B -m unittest test_factcheck"""
import json, os, subprocess, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import _env  # noqa: F401
import factcheck as F, factcheck_hook as H, ledger_view as L

EV = [{"type": "message.sent", "data": {"id": "m-aaaaaaaaaaaa"}}, {"type": "message.sent", "data": {"id": "m-bbbbbbbbbbbb"}},
      {"type": "nudge.result", "data": {"msg_id": "m-aaaaaaaaaaaa", "outcome": "delivered"}},
      {"type": "nudge.result", "data": {"msg_id": "m-bbbbbbbbbbbb", "outcome": "held"}},
      {"type": "message.read", "data": {"ids": ["m-aaaaaaaaaaaa"]}},
      {"type": "release.published", "data": {"name": "crew-coordinator", "version": "0.27.3"}},
      {"type": "corpus.recorded", "data": {"id": "D-11111"}}, {"type": "corpus.recorded", "data": {"id": "D-22222", "supersedes": "D-11111"}},
      {"type": "approval.requested", "data": {"id": "A-abcde"}}]


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.ev = os.path.join(self.d, "events.jsonl")
        with open(self.ev, "w") as f:
            f.write("".join(json.dumps(e) + "\n" for e in EV))
        self.view = L.load(self.ev)
        self.f = os.path.join(self.d, "three.txt")
        open(self.f, "w").write("a\nb\nc\n")
        self.log = os.path.join(self.d, "gate.log")
        open(self.log, "w").write("Ran 5 tests\nOK\nRan 3 tests in 0.1s\nOK\n")
        self.js = os.path.join(self.d, "r.json")
        open(self.js, "w").write(json.dumps({"c": 0.608, "rows": [{"n": 120}]}))

    def lines(self, text):
        return F.check(F.claims(text), self.view)

    def rows(self, text):
        return [r for r, _ in self.lines(text)]


class LedgerView(Base):
    def test_fold_and_incremental_cache(self):
        v = self.view
        self.assertTrue(v.message("m-aaaaaaaaaaaa") and v.read("m-aaaaaaaaaaaa") and not v.read("m-bbbbbbbbbbbb"))
        self.assertEqual((v.outcome("m-aaaaaaaaaaaa"), v.outcome("m-bbbbbbbbbbbb")), ("delivered", "held"))
        self.assertTrue(v.release("crew-coordinator", "v0.27.3") and v.superseded("D-11111") and v.approval("A-abcde"))
        cache = os.path.join(self.d, "c.json")
        L.load(self.ev, cache)
        with open(self.ev, "a") as f:
            f.write(json.dumps({"type": "message.sent", "data": {"id": "m-cccccccccccc"}}) + "\n" + '{"type": "message.sent", "da')
        v2 = L.load(self.ev, cache)
        self.assertTrue(v2.message("m-cccccccccccc"))                     # only the new line was read
        self.assertEqual(v2.offset, os.path.getsize(self.ev) - len('{"type": "message.sent", "da'))   # a half line waits
        open(self.ev, "w").write(json.dumps(EV[0]) + "\n")                # a replaced, shorter log: rebuilt
        self.assertFalse(L.load(self.ev, cache).message("m-cccccccccccc"))


class Rows(Base):
    def test_row1_paths(self):
        self.assertEqual(self.lines("See %s and /opt/nobody/x.md." % self.f), [(1, "path not found: /opt/nobody/x.md")])
        self.assertEqual(self.rows("Temp file /private/tmp/x/y.json and https://site.com/opt/a.md"), [])
        self.assertEqual(self.rows("It will write /opt/nobody/new.md tonight."), [])
        self.assertEqual(self.rows("Open /opt/nobody/x.md (unchecked) later."), [])
        sp = os.path.join(self.d, "with space.txt"); open(sp, "w").write("x")
        self.assertEqual(self.rows("File `%s` is there." % sp), [])

    def test_row2_ids(self):
        self.assertEqual(self.lines("Sent m-aaaaaaaaaaaa; see A-abcde and D-22222."), [])
        self.assertEqual(self.lines("See m-ffffffffffff."), [(2, "id not found: m-ffffffffffff")])
        self.assertEqual(self.lines("Per D-11111."), [(2, "id superseded: D-11111 (cite its successor)")])
        self.assertEqual(self.rows("```\nharness.py send reply_to m-ffffffffffff\n```"), [2])   # ids in code count

    def test_row3_line_counts(self):
        self.assertEqual(self.rows("The file %s (3 lines) is fine." % self.f), [])
        self.assertEqual(self.lines("The file %s (4 lines) is fine." % self.f), [(3, "line count: %s has 3, message says 4" % self.f)])

    def test_row4_tests_never_runs_anything(self):
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("ran")), mock.patch.object(subprocess, "Popen", side_effect=AssertionError("ran")), \
                mock.patch.object(os, "system", side_effect=AssertionError("ran")):
            self.assertEqual(self.rows("Ran 3 tests OK (src: %s)." % self.log), [])
            self.assertEqual(self.lines("4 tests OK (src: %s)." % self.log), [(4, "tests: %s says 3, message says 4" % self.log)])
            self.assertIn("unverified number: 106 tests", self.lines("Ran 106 tests OK (python3 -m unittest discover /tmp/evil).")[0][1])

    def test_row5_src(self):
        self.assertEqual(self.rows("C is 0.608 (src: %s) and 120 (src: %s)." % (self.js, self.js)), [])
        self.assertEqual(self.lines("C is 0.61 (src: %s)." % self.js), [(5, "src mismatch: 0.61 not in %s" % self.js)])
        self.assertEqual(self.lines("C is 0.61 (src: python3 readout.py)."), [(5, "src command not rechecked: 0.61")])

    def test_h1_src_outside_roots_is_never_read(self):
        F.ALLOWED_ROOTS_SAVE = F.ALLOWED_ROOTS
        try:
            F.ALLOWED_ROOTS = (os.path.realpath(os.path.join(self.d, "inside")),)
            os.makedirs(os.path.join(self.d, "inside"))
            link = os.path.join(self.d, "inside", "link.json"); os.symlink(self.js, link)
            reads = []
            got = F.check(F.claims("C is 0.608 (src: %s) and 3 tests OK (src: %s)." % (link, self.log)), self.view, read=lambda p: reads.append(p) or "")
            self.assertEqual(reads, [])                                        # a symlink out of the root is not followed
            self.assertEqual([l for _, l in got], ["src outside the allowed roots: not checked"] * 2)
        finally:
            F.ALLOWED_ROOTS = F.ALLOWED_ROOTS_SAVE

    def test_row6_untagged_numbers(self):
        self.assertEqual(self.rows("On 2026-11-23 at 13:05, version 1.2.3, in 2026, 12-11, about 3 items."), [])
        self.assertEqual(self.lines("The gap is 0.086."), [(6, "unverified number: 0.086 (tag a src or mark it (unchecked))")])
        self.assertEqual(self.rows("The gap is 0.086 (unchecked), 11.6 per 1,000 events."), [6])
        many = self.lines(" ".join("%d.5" % i for i in range(8)))
        self.assertEqual(len(many), 6)
        self.assertEqual(many[-1], (6, "unverified numbers: 3 more"))

    def test_row7_state_words(self):
        self.assertEqual(self.rows("Mail m-aaaaaaaaaaaa was delivered and read. Mail m-bbbbbbbbbbbb is queued."), [])
        self.assertEqual(self.lines("Mail m-bbbbbbbbbbbb was delivered."), [(7, "state: m-bbbbbbbbbbbb is not delivered in the ledger (it is held)")])
        self.assertEqual(self.lines("He read m-bbbbbbbbbbbb."), [(7, "state: m-bbbbbbbbbbbb is not read in the ledger")])
        self.assertEqual(self.rows("Mail m-bbbbbbbbbbbb was not delivered."), [])
        self.assertEqual(self.rows("Nothing was delivered for m-bbbbbbbbbbbb."), [])
        self.assertEqual(self.rows("I pinged the envoy about m-aaaaaaaaaaaa."), [])                 # H2 synonym, recorded delivered
        self.assertEqual(self.rows("Mail m-bbbbbbbbbbbb sent to the guru."), [7])
        self.assertEqual(self.rows("crew-coordinator 0.27.3 is published."), [])
        self.assertEqual(self.lines("crew-coordinator 0.28.0 is live."), [(7, "state: crew-coordinator 0.28.0 has no release record")])


class Hook(Base):
    def run_(self, event, text, role="envoy", to="operator", prio="normal", thread="t-1", stop=False, cfg=None):
        return H.evaluate(event, text, role, to, prio, thread, "s1", self.d, self.view, cfg, stop_hook_active=stop)

    BAD = "See /opt/nobody/x.md."

    def test_hold_once_per_thread_then_pass(self):
        r = self.run_("pre", self.BAD)
        self.assertEqual(r["action"], "hold")
        self.assertIn("permissionDecision", H.render("pre", r))
        r2 = self.run_("pre", self.BAD + " edited")
        self.assertEqual((r2["action"], r2["counts"].get("sent_unfixed")), ("log", 1))
        self.assertEqual(self.run_("pre", self.BAD)["action"], "hold")         # a new cycle after the pass
        self.assertEqual(self.run_("pre", "All fine.")["action"], "allow")     # a clean send clears the mark
        self.assertEqual(self.run_("pre", self.BAD)["action"], "hold")

    def test_new_threads_keyed_by_first_line_and_stale_mark_expires(self):
        self.assertEqual(self.run_("pre", self.BAD, thread=None)["action"], "hold")
        self.assertEqual(self.run_("pre", "Other news. " + self.BAD, thread=None)["action"], "hold")   # a different new message
        for n in os.listdir(self.d):
            if n.startswith("factcheck-held-"):
                os.utime(os.path.join(self.d, n), (0, 0))
        self.assertEqual(self.run_("pre", self.BAD, thread=None)["action"], "hold")               # the old mark expired

    def test_urgent_priority_peers_observe_and_stop_rules(self):
        for r in (self.run_("pre", "URGENT: " + self.BAD), self.run_("pre", self.BAD, prio="high"), self.run_("pre", self.BAD, to="role:guru"),
                  self.run_("pre", self.BAD, cfg=dict(H.DEFAULTS, mode="observe")), self.run_("stop", self.BAD, stop=True)):
            self.assertEqual(r["action"], "log")
        self.assertEqual(self.run_("stop", self.BAD, role="curator")["action"], "allow")
        w = self.run_("stop", self.BAD)
        self.assertEqual(w["action"], "warn")
        self.assertIn('"decision": "block"', H.render("stop", w))
        self.assertEqual(self.run_("stop", "The gap is 0.086.")["action"], "allow")   # row 6 is observe-only in chat

    def test_checker_error_fails_open_and_mails_on_the_sixth(self):
        with mock.patch.object(F, "claims", side_effect=RuntimeError("boom")):
            res = [self.run_("pre", "x") for _ in range(7)]
        self.assertTrue(all(r["action"] == "allow" for r in res))
        self.assertEqual([r["counts"].get("mail_curator") for r in res], [False] * 5 + [True, False])

    def test_cli_dry_run(self):
        p = subprocess.run([sys.executable, "-B", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "factcheck_hook.py"), "check", "--events", self.ev],
                           input="See /opt/nobody/x.md and m-ffffffffffff.", capture_output=True, text=True)
        self.assertEqual(p.stdout.splitlines(), ["row 1: path not found: /opt/nobody/x.md", "row 2: id not found: m-ffffffffffff"])


if __name__ == "__main__":
    unittest.main()
