"""0.27.8: filing an approval request twice leaves one pending file (the envoy's note of 12-15: running approve twice left three).
Depends on: scripts/operator_sign.py, tests/_env.py."""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: F401  isolate HOME and HARNESS_* first
import json, os, shutil, sys, tempfile, time, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import operator_sign as OS

EV = [{"type": "approval.granted", "data": {"id": "A-synth", "channel": "cli-tty", "by": "operator", "state": "granted", "args_digest": "ab" * 32}}]
DETAIL = {"action": "release_scope", "args": {"plugin": "synth"}}


class Idempotent(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, True)
        self.pend = os.path.join(self.home, "_harness", "operator-pending")

    def files(self):
        return sorted(f for f in os.listdir(self.pend) if f.endswith(".json"))

    def test_the_same_request_twice_is_one_file_and_one_id(self):
        a = OS.request_file(self.home, "approve", EV, requester="abcd1234", detail=DETAIL)
        time.sleep(1.1)       # the created time differs; the request does not
        b = OS.request_file(self.home, "approve", EV, requester="abcd1234", detail=DETAIL)
        self.assertEqual(a, b)
        self.assertEqual(len(self.files()), 1)

    def test_a_different_approval_is_a_second_file(self):
        OS.request_file(self.home, "approve", EV, requester="abcd1234", detail=DETAIL)
        other = [{"type": "approval.granted", "data": dict(EV[0]["data"], id="A-other")}]
        OS.request_file(self.home, "approve", other, requester="abcd1234", detail=DETAIL)
        self.assertEqual(len(self.files()), 2)

    def test_an_expired_request_is_replaced_not_reused(self):
        OS.request_file(self.home, "approve", EV, requester="abcd1234", detail=DETAIL, ttl=-5)
        OS.request_file(self.home, "approve", EV, requester="abcd1234", detail=DETAIL)
        self.assertEqual(len(self.files()), 2)

    def test_a_request_about_to_expire_is_replaced(self):
        OS.request_file(self.home, "approve", EV, requester="abcd1234", detail=DETAIL, ttl=30)
        OS.request_file(self.home, "approve", EV, requester="abcd1234", detail=DETAIL)
        self.assertEqual(len(self.files()), 2)

    def test_a_filed_away_request_is_not_reused(self):
        rid, p, _ = OS.request_file(self.home, "approve", EV, requester="abcd1234", detail=DETAIL)
        os.makedirs(os.path.join(self.pend, "done"))
        os.rename(p, os.path.join(self.pend, "done", rid + ".json"))
        again, _, _ = OS.request_file(self.home, "approve", EV, requester="abcd1234", detail=DETAIL)
        self.assertEqual(len(self.files()), 1)
        self.assertTrue(os.path.exists(os.path.join(self.pend, again + ".json")))

    def test_the_kept_file_is_byte_for_byte_the_first_one(self):
        rid, p, sha = OS.request_file(self.home, "approve", EV, requester="abcd1234", detail=DETAIL)
        raw = open(p, "rb").read()
        time.sleep(1.1)
        rid2, p2, sha2 = OS.request_file(self.home, "approve", EV, requester="abcd1234", detail=DETAIL)
        self.assertEqual((rid, sha), (rid2, sha2))
        self.assertEqual(open(p2, "rb").read(), raw)


if __name__ == "__main__":
    unittest.main()
