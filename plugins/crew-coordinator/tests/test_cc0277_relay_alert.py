"""0.27.7 item 2: one phone push for a relay unclaimed 30 minutes (scripts/relay_alert.py).
Run: python3 -B tests/test_cc0277_relay_alert.py"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: F401  isolate HOME and HARNESS_* first
import json, os, time, unittest

import test_c223_relay as T
from test_c220_nudge import D, H
import relay_alert as A


class Alert(T.C.Base):
    holders, nudge, ask, poll, ev = T.R.holders, T.R.nudge, T.R.ask, T.R.poll, T.R.ev

    def setUp(self):
        super().setUp()
        nb6 = T.mock.patch.object(D, "SAME_SESSION_S", 0)
        nb6.start()
        self.addCleanup(nb6.stop)
        self.op["doorbell"] = {"nudge_per_agent_hour": 60, "nudge_per_pair_hour": 30}
        for r in ("harness-critic", "ops-coder", "steward"):
            self.h.role_define("operator", r, "harness-ops", carry="none")
        with T.mock.patch.dict(os.environ, {"CLAUDE_CODE_HOST_SESSION_ID": ""}):
            self.cloud = self.reg("secretary", None)
        self.cur = self.reg("curator", "local_cur")
        self.warm(self.cur)
        self.policy({"quiet": "off"})
        with T.mock.patch.dict(os.environ, {"CLAUDE_CODE_HOST_SESSION_ID": ""}):
            self.other = self.reg("ops-coder", None)      # calls tools but can never claim a relay
        self.mid = self.nudge()
        self.assertTrue(self.ask(self.mid).get("relay_requested"))

    def policy(self, notify):
        os.makedirs(os.path.join(self.home, "_harness"), exist_ok=True)
        with open(os.path.join(self.home, "_harness", "config.json"), "w") as f:
            json.dump({"notify": notify}, f)

    def push(self, minutes, caller=None, r=None):
        out = A.attach(self.h, caller or self.other, r if r is not None else {}, time.time() + minutes * 60)
        return (out.get("notify") or {}).get("do")

    def test_not_before_30_minutes_then_once_naming_the_chat(self):
        self.assertIsNone(self.push(29))
        line = self.push(31)
        self.assertTrue(line.startswith('Do: PushNotification "open chat '))
        self.assertIn(self.h.state().expected_title(self.cur), line)
        self.assertIn(self.mid, line)
        self.assertIsNone(self.push(40))
        self.assertEqual(len(self.ev("notify.queued")), 1)

    def test_read_mail_pushes_nothing(self):
        self.call("harness_inbox", agent=self.cur)
        self.assertIsNone(self.push(31))

    def test_claimed_relay_pushes_nothing(self):
        a, = self.holders("envoy")
        self.assertTrue(self.poll(a))
        self.assertIsNone(self.push(31))

    def test_quiet_hours_defer_without_queueing(self):
        now = time.gmtime(time.time() + 31 * 60)
        hm = "%02d:%02d" % (now.tm_hour, now.tm_min)
        end = "%02d:%02d" % ((now.tm_hour + 2) % 24, now.tm_min)
        self.policy({"quiet": hm + "-" + end, "tz": "utc"})
        self.assertIsNone(self.push(31))
        self.assertEqual(self.ev("notify.queued"), [])
        self.policy({"quiet": "off"})
        self.assertTrue(self.push(31))

    def test_daily_cap_applies(self):
        self.policy({"quiet": "off", "cap_per_day": 1})
        self.assertTrue(self.push(31))
        self.nudge(to="role:curator")
        mid2 = self.ev("nudge.offered")[-1]["msg"]
        self.ask(mid2)
        self.assertEqual(len(self.ev("nudge.relay_offer")), 2)
        self.assertIsNone(self.push(32))

    def test_text_result_carries_the_line_and_steward_gets_none(self):
        stew, = self.holders("steward")
        self.assertEqual(A.attach(self.h, stew, {"text": "x"}, time.time() + 1900), {"text": "x"})
        out = A.attach(self.h, self.other, {"text": "x"}, time.time() + 1900)
        self.assertTrue(out["text"].startswith("Do: PushNotification "))


if __name__ == "__main__":
    unittest.main()
