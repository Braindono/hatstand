"""cc 0.24.1 (wake belongs to the role): a verified routine stays the role's wake across any holder change; it is listed for disabling only
when a different trigger replaced it; a same-trigger re-registration keeps it; a new holder sees which chat it wakes.
Run: python3 -B tests/test_c241_wake_role.py"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: F401  isolate HOME and HARNESS_* first
import unittest

import test_c240_item13 as I
from test_c240_item13 import D, H, T1, T2, S1, S2

CREATE = "wake routine: create one"
LINE = "wake routine for role:secretary is bound to session"


class WakeRole(I.C.Base):
    # helpers borrowed from the item 13 tests (no inheritance from a test class)
    for _n in ("cowork", "admin", "register", "verify", "ready", "send", "do", "fire", "good", "state", "text", "relay_line"):
        locals()[_n] = I.Item13.__dict__[_n]
    del _n

    def setUp(self):
        I.C.Base.setUp(self)
        self.op["doorbell"] = {"nudge_per_agent_hour": 60, "nudge_per_pair_hour": 30}
        self.h.role_define("operator", "harness-critic", "harness-ops", carry="none")
        self.sec = self.cowork("secretary")
        self.env = self.reg("envoy", "local_env")
        self.warm(self.env)
        self.k = 0

    def sync(self, who):
        return self.text(self.call("harness_sync", agent=who))

    def heir(self, **kw):
        return self.cowork("secretary", predecessor=self.sec, **kw)

    def reg_entry(self):
        return D.reg_state(self.h.state(), "secretary")[0]

    # items 1 and 2: the holder changes, the wake stays



    # item 3



    # added after the critic's read





    # item 4: the verify needs a pending routine, a verifier other than the registrant, no current-holder test

    def test_verify_by_the_registrants_own_lineage_is_still_refused(self):
        self.register()
        heir = self.heir()
        with self.assertRaisesRegex(H.HarnessError, "registrant or its lineage"):
            self.verify(who=heir)

    # item 5: the holder line





    # item 6

    # guards: the legacy pin and fire-failure staleness behave as before
    def test_guard_a_legacy_pin_still_goes_stale_when_its_holder_changes(self):
        I.C.legacy_pin(self.h, {"secretary": I.C.WP("secretary")})
        self.assertIn(I.C.TRIG, self.do())
        self.heir()
        self.assertNotIn(I.C.TRIG, self.do())



if __name__ == "__main__":
    unittest.main()
