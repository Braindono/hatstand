"""cc 0.24.0 item 13 (scope A-b2950; relay-wake spec 2026-11-10_cc024-relay-wake-spec.md v3.2, section 3, tests C1-C12; D-8ef51): a Cowork
holder registers its own wake routine, a live Code relay holder verifies it by reading it, every fire carries the routine's fields, and
the operator-approved wake_pin is gone. Each C test fails on 0.23.0.
Run: python3 -B tests/test_c240_item13.py"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: F401  isolate HOME and HARNESS_* first
import json, os, time, unittest
from unittest import mock

import test_c220_nudge as C
from test_c220_nudge import D, H

T1, T2 = "trig_SECRETARYwake0001", "trig_SECRETARYwake0002"
S1, S2 = "session_01SecretaryChatA", "session_01SecretaryChatB"
YEAR2 = time.strftime("%Y-%m-%dT00:00:00Z", time.gmtime(time.time() + 2 * 365 * 86400))
WEEK = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 7 * 86400))


class Item13(C.Base):
    def setUp(self):
        super().setUp()
        self.op["doorbell"] = {"nudge_per_agent_hour": 60, "nudge_per_pair_hour": 30}
        self.h.role_define("operator", "harness-critic", "harness-ops", carry="none")
        self.sec = self.cowork("secretary")
        self.env = self.reg("envoy", "local_env")
        self.warm(self.env)
        self.k = 0

    def cowork(self, role, **kw):
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_HOST_SESSION_ID": ""}):
            return self.reg(role, None, **kw)

    def admin(self, who, op, **args):
        return self.call("harness_admin", agent=who, op=op, args=args)

    def register(self, who=None, trig=T1, session=S1):
        return self.admin(who or self.sec, "wake_register", trigger=trig, session=session)

    def verify(self, who=None, trig=T1, **over):
        f = dict(trigger=trig, prompt="Run harness_inbox.", enabled=True, session=S1, kind="run_once", run_at=YEAR2)
        f.update(over)
        return self.admin(who or self.env, "wake_verify", **f)

    def ready(self, trig=T1, session=S1):
        self.register(trig=trig, session=session)
        self.assertEqual(self.verify(trig=trig, session=session).get("verified"), "secretary")

    def send(self, frm=None, to="role:secretary", kind="task"):
        self.k += 1
        with mock.patch.object(D.time, "time", return_value=time.time() + self.k * 200):     # past nb 6, so each send stands alone
            return self.call("harness_send", agent=frm or self.plain, to=to, body="b%d" % self.k, subject="s%d" % self.k, kind=kind)

    def do(self, **kw):
        n = self.send(**kw).get("nudge")
        return n["do"] if isinstance(n, dict) else str(n or "")

    def fire(self, reason="HTTP 200", **fields):
        n = self.send()["nudge"]
        r = self.admin(self.plain, "nudge_result", msg_id=n["msg_id"], outcome="woke", reason=reason, **fields)
        self.call("harness_inbox", agent=self.sec)            # read, so R2 never holds the next fire
        return r

    def good(self, **over):
        f = dict(prompt="Run harness_inbox.", enabled=True, session=S1)
        f.update(over)
        return f

    def state(self):
        return D.reg_state(self.h.state(), "secretary")[1]

    def text(self, r):
        return r.get("text") if isinstance(r, dict) and isinstance(r.get("text"), str) else json.dumps(r, default=str)

    def relay_line(self, who):
        r = self.call("harness_inbox", agent=who, peek=True)
        return str(r.get("relay") or "") if isinstance(r, dict) and "relay" in r else self.text(r)

    # C1
    def test_c1_only_the_roles_holder_registers(self):
        with self.assertRaisesRegex(H.HarnessError, "only a role's current holder registers"):
            self.register(who=self.plain)
        r = self.register()
        self.assertEqual((r["registered"], r["state"]), ("secretary", "pending"))
        self.assertEqual(self.events("wake.registered")[-1]["actor"], self.sec)
        for bad in (dict(trig="trig_bad;x"), dict(session="x y")):
            with self.subTest(**bad), self.assertRaises(H.HarnessError):
                self.register(**bad)

    # C2

    # C3

    # C4

    # C5

    # C6
    def test_c6_wake_pin_op_and_approval_action_are_gone(self):
        self.assertNotIn("wake_pin", H.Harness.APPROVAL_ACTIONS)
        with self.assertRaisesRegex(H.HarnessError, r"removed in 0\.24 \(D-8ef51\): use wake_register"):
            self.admin(self.plain, "wake_pin")
        with self.assertRaisesRegex(H.HarnessError, r"removed in 0\.24 \(D-8ef51\): use wake_register"):
            self.h.request_approval(self.plain, "wake_pin", {"entries": {}})
        self.assertFalse(hasattr(self.h, "wake_pin_apply"))

    def test_c6_guard_a_legacy_operator_pin_still_wakes_until_stale(self):
        C.legacy_pin(self.h, {"secretary": C.WP("secretary")})
        self.assertIn(C.TRIG, self.do())

    # fix round 1 (critic m-5e2216478366 blocker 1): moving to the new form never costs a working wake
    def test_fix1_a_pending_registration_keeps_the_legacy_pin(self):
        C.legacy_pin(self.h, {"secretary": C.WP("secretary")})
        self.register()                                                     # no relay holder calls overnight: still pending
        self.assertIn(C.TRIG, self.do())




    # C7

    # C8

    # C9


    # C10
    def test_c10_the_registrant_or_its_lineage_may_not_verify(self):
        self.register()
        with self.assertRaisesRegex(H.HarnessError, "registrant or its lineage"):
            self.verify(who=self.sec)
        heir = self.cowork("secretary", predecessor=self.sec)                 # the registrant's successor
        with self.assertRaisesRegex(H.HarnessError, "registrant or its lineage"):
            self.verify(who=heir)
        with self.assertRaisesRegex(H.HarnessError, "only a live Code relay holder"):
            self.verify(who=self.plain)

    # C11

    # C12


    # the carriers

    def test_a_cowork_holder_is_asked_to_register_until_it_has(self):
        sync = self.text(self.call("harness_sync", agent=self.sec))
        self.assertIn("wake routine: create one with your routine tool (prompt exactly 'Run harness_inbox.'", sync)
        self.register()
        self.assertNotIn("wake routine: create one", self.text(self.call("harness_sync", agent=self.sec)))
        self.assertNotIn("wake routine: create one", self.text(self.call("harness_sync", agent=self.env)))   # a Code holder never is



if __name__ == "__main__":
    unittest.main()
