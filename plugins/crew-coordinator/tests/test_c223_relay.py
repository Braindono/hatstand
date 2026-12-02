"""cc 0.22.3 (scope A-8a3da, curator spec 2026-11-05_cc0223-relay-spec.md): cloud-to-local nudge relay, tests T1-T7 and T2b.
Run: python3 -B tests/test_c223_relay.py"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: F401  isolate HOME and HARNESS_* first
import os, time, unittest
from unittest import mock

import test_c220_nudge as C
from test_c220_nudge import D, H, TRIG, WP

EV = "delivery: delivered; message_id: a1b2c3d4-0000-4000-8000-0000000000e1"
FAKE_EV = "delivery: delivered; message_id: 00000000-0000-4000-8000-000000000000"
RUN = "cse_01Ft3xMWC2ETC3SihY2sLPDU"


class R(C.Base):
    def setUp(self):
        super().setUp()
        # 0.24.0 (item 5): these 0.22.3 tests send tasks to one recipient back to back as setup. nb 6 (one ring per 60 s) would hold the
        # later ones, so only that window is off here (SAME_SESSION_S = 0); R1, R1b, R1c, R2 and the scan stay on.
        nb6 = mock.patch.object(D, "SAME_SESSION_S", 0)
        nb6.start()
        self.addCleanup(nb6.stop)
        self.op["doorbell"] = {"nudge_per_agent_hour": 60, "nudge_per_pair_hour": 30}
        for r in ("harness-critic", "ops-coder", "steward"):
            self.h.role_define("operator", r, "harness-ops", carry="none")
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_HOST_SESSION_ID": ""}):
            self.cloud = self.reg("secretary", None)               # a bridged chat: no local_ app session id
        self.cur = self.reg("curator", "local_cur")                # the recipient
        self.warm(self.cur)

    def holders(self, *roles):
        out = []
        for r in roles:
            a = self.reg(r, "local_" + r.replace("-", "_"))
            self.warm(a)
            out.append(a)
        return out

    def nudge(self, kind="task", subject=None, body=None, to="role:curator"):
        self.n = getattr(self, "n", 0) + 1
        r = self.call("harness_send", agent=self.cloud, to=to, body=body or "b%d" % self.n,
                      subject=subject or "s%d" % self.n, kind=kind)
        return (r.get("nudge") or {}).get("msg_id") if isinstance(r.get("nudge"), dict) else None

    def ask(self, mid, reason="no_sendmessage"):
        return D.record_result(self.h, self.cloud, mid, "skipped", reason)

    def poll(self, aid):
        r = self.call("harness_inbox", agent=aid, peek=True)
        txt = r.get("text") if isinstance(r, dict) and isinstance(r.get("text"), str) else str(r.get("relay") or "")
        lines = [ln for ln in txt.split("\n") if ln.startswith("Do: SendMessage to ")]
        return lines[0] if lines else None

    def mid_of(self, line):
        return line.split("Mail ", 1)[1].split(" ", 1)[0]

    def ev(self, t):
        return [e["data"] for e in self.h.store.read_all() if e["type"] == t]

    # T1

    # T2

    # T2b

    def test_t2b_unclaimed_for_30_min_becomes_relay_expired_and_alarms(self):
        mid = self.nudge()
        self.ask(mid)
        later = time.time() + D.RELAY_TTL_S + 5
        with mock.patch.object(D, "_last_activity", lambda h, st, rid: later):
            out = D.alarm_scan(self.h, now=later, force=True)
        self.assertEqual([r for r in self.ev("nudge.result") if r["msg_id"] == mid], [])       # 0.25.0 (item 34): no system result
        self.assertEqual([r["reason"] for r in self.ev("relay.closed") if r["msg_id"] == mid], ["expired"])
        self.assertEqual([r["reason"] for r in self.ev("nudge.miss") if r["msg_id"] == mid], ["relay_expired"])
        self.assertEqual([(x["msg_id"], x["cond"]) for x in out], [(mid, "unread")])          # the alarm now rests on the unread condition

    def test_t2b_read_before_any_relay_expires_without_an_alarm(self):
        mid = self.nudge()
        self.ask(mid)
        self.call("harness_inbox", agent=self.cur)                   # the recipient reads it
        later = time.time() + D.RELAY_TTL_S + 5
        with mock.patch.object(D, "_last_activity", lambda h, st, rid: later):
            out = D.alarm_scan(self.h, now=later, force=True)
        self.assertEqual([r for r in self.ev("nudge.result") if r["msg_id"] == mid], [])       # 0.25.0 (item 34)
        self.assertEqual([x for x in out if x["msg_id"] == mid], [])

    # T3

    # T4

    # T5

    def test_t5_http_form_on_a_message_with_no_trigger_offer_is_refused(self):
        x, = self.holders("envoy")
        mid = self.nudge()                                            # no pinned trigger, no relay asked
        with self.assertRaises(H.HarnessError):
            D.record_result(self.h, x, mid, "woke", "HTTP 200 " + RUN)
        C.legacy_pin(self.h, {"curator": WP("curator")})      # 0.23.0 (gap 6): dict form
        mid2 = self.nudge()
        self.assertTrue(D.record_result(self.h, x, mid2, "woke", "HTTP 200 " + RUN).get("reported"))

    # T6


    # T7
    def test_t7_thirty_relay_offers_an_hour_per_sender(self):
        for i in range(D.RELAY_PER_SENDER_HOUR):
            self.h.store.append("nudge.relay_offer", self.cloud, {"msg_id": "m-x%d" % i, "to": self.cur, "to_session": "local_cur",
                                                                   "from": self.cloud, "role": "secretary", "thread": "t"})
        mid = self.nudge()
        r = self.ask(mid)
        self.assertNotIn("relay_requested", r)
        self.assertTrue(r.get("reported"))

    def test_t7_the_sender_cannot_report_refused_by_app(self):
        mid = self.nudge()
        with self.assertRaises(H.HarnessError):
            D.record_result(self.h, self.cloud, mid, "refused_by_app", "x")

    # 0.22.3b (critic blocker 1a): only relay_roles claim; the steward never does


    # 0.22.3b (critic blocker 1b): a silent claimer loses the claim after 5 min


    # 0.22.3b (addendum item 3): another holder's turn for the oldest offer does not block a later one

    # addendum test: a subagent-style call under a non-allowlisted id gets nothing
    def test_t10_a_non_allowlisted_local_id_gets_nothing(self):
        other, = self.holders("research-lead") if self._def("research-lead") else ()
        plain_local = self.reg(host="local_sub")                     # no role at all
        self.warm(plain_local)
        mid = self.nudge()
        self.ask(mid)
        self.assertIsNone(self.poll(other))
        self.assertIsNone(self.poll(plain_local))
        self.assertEqual(self.ev("nudge.relay_claim"), [])

    def _def(self, role):
        self.h.role_define("operator", role, "harness-ops", carry="none")
        return True


if __name__ == "__main__":
    unittest.main()
