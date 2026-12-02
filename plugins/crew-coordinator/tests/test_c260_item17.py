"""cc 0.26.0 item 17: housekeeping. Steward or envoy archive and pin of routine (non-decision, unpinned) entries skip approval; restore auto-confirms
on a matching open capsule when the holder is idle. Run: python3 -B tests/test_c260_item17.py"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: F401  isolate HOME and HARNESS_* first
import os
import unittest
from unittest import mock

import test_cc154_restore_auto as R
from test_cc154_restore_auto import H, M
from test_cc151_w1 import Base, MODEL


class Housekeeping(Base):


    def test_a_plain_agent_and_unknown_ids_still_need_approval(self):
        a = self.agent()
        n = self.note(a)
        self.as_(a)
        self.assertIn("pending", self.adm("pin", a, ids=[n], reason='"rule line text"'))

    def test_the_role_comes_from_registration(self):
        a = self.agent()
        n = self.note(a)
        with self.assertRaisesRegex(H.HarnessError, "unknown args"):
            self.adm("pin", a, ids=[n], role="steward")





if __name__ == "__main__":
    unittest.main()
