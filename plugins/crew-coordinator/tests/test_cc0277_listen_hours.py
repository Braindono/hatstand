"""0.27.7 item 3: operator.json listen.hours (scripts/listen_hours.py). Run: python3 -B tests/test_cc0277_listen_hours.py"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: F401  isolate HOME and HARNESS_* first
import calendar, unittest
from unittest import mock

import test_cc155_doorbell as B
import listen_hours as L

HOURS = {"days": "Mon-Fri", "start": "08:00", "end": "17:00", "tz": "America/Los_Angeles"}


def utc(day, hour, minute=0):
    return calendar.timegm((2026, 12, day, hour, minute, 0, 0, 0, 0))      # 2026-12-07 is a Monday; Pacific is UTC-8


class Window(unittest.TestCase):
    def check(self, hours, now):
        return L.refusal({"hours": hours}, now)

    def test_edges_and_days(self):
        self.assertIsNone(self.check(HOURS, utc(7, 16)))          # Mon 08:00
        self.assertIn("outside", self.check(HOURS, utc(7, 15, 59)))
        self.assertIn("outside", self.check(HOURS, utc(8, 1)))    # Mon 17:00
        self.assertIn("outside", self.check(HOURS, utc(12, 20)))  # Saturday

    def test_overnight_belongs_to_the_start_day(self):
        h = dict(HOURS, days="Fri", start="22:00", end="02:00")
        self.assertIsNone(self.check(h, utc(12, 9)))              # Sat 01:00
        self.assertIn("outside", self.check(h, utc(11, 9)))       # Fri 01:00

    def test_missing_is_no_limit(self):
        self.assertIsNone(L.refusal({}, 0))
        self.assertIsNone(L.refusal(None, 0))

    def test_invalid_values_refuse_with_a_reason(self):
        bad = ["08-17", dict(HOURS, tz="Mars/Base"), dict(HOURS, days="Funday"), dict(HOURS, start=8),
               dict(HOURS, end="25:00"), dict(HOURS, end="08:00"), dict(HOURS, extra="x")]
        for h in bad:
            self.assertIn("invalid", self.check(h, utc(7, 20)), h)


class Arm(B.DB):
    def listen(self, action):
        return self.adm("listen", self.a, action=action)

    def test_arm_and_rearm_refuse_outside_the_window(self):
        self.op["listen"] = {"roles": ["alpha"], "hours": HOURS}
        self.send(self.b, "role:alpha", kind="question")
        with mock.patch.object(L, "refusal", lambda s, now: None):
            self.assertTrue(self.listen("arm")["arm"])
        with mock.patch.object(L, "refusal", lambda s, now: "outside listen hours (x)"):
            self.assertEqual(self.listen("rearm"), {"rearm": False, "reason": "outside listen hours (x)"})
            self.assertEqual(self.listen("arm"), {"arm": False, "reason": "outside listen hours (x)"})

    def test_invalid_hours_refuse_arm(self):
        self.op["listen"] = {"roles": ["alpha"], "hours": {"days": "Mon"}}
        self.send(self.b, "role:alpha", kind="question")
        r = self.listen("arm")
        self.assertFalse(r["arm"])
        self.assertIn("listen.hours is invalid", r["reason"])


class NoWindow(unittest.TestCase):
    def test_null_or_empty_hours_means_no_limit(self):
        for v in (None, {}):
            self.assertIsNone(L.refusal({"hours": v}, 0))


if __name__ == "__main__":
    unittest.main()
