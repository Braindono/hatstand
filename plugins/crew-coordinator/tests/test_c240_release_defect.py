"""cc 0.24.0 item 9 (scope A-b2950; curator spec 2026-11-10_cc024-release-defect-build-spec.md v2.1): release.defect, events only.
D1-D7 as numbered in the spec. Each test but the guards fails on 0.23.0 (the op, the event and the defects command do not exist).
Run: python3 -B tests/test_c240_release_defect.py"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: F401  isolate HOME and HARNESS_* first
import hashlib, os, threading, time, unittest
from unittest import mock

import test_c220_nudge as C
from test_c220_nudge import H, M


class D(C.Base):
    def setUp(self):
        super().setUp()
        for r in ("harness-critic", "ops-coder"):
            self.h.role_define("operator", r, "harness-ops", carry="none")
        self.crit = self.reg("harness-critic", "local_crit")
        self.env = self.reg("envoy", "local_env")
        self.coder = self.reg("ops-coder", "local_coder")
        self.cur = self.reg("curator", "local_cur")
        for v in ("0.22.5", "0.23.0"):
            self.h.store.append("release.published", "human", {"name": "crew-coordinator", "version": v, "kind": "plugin", "code": "c" * 64})
        self.h.release_scope("operator", "crew-coordinator", "0.24.0", ["item 9: release.defect"], "r", "A-b2950")

    def rd(self, who, **a):
        args = dict({"plugin": "crew-coordinator", "version": "0.24.0", "found_in": "build", "severity": "S2", "summary": "a gap"}, **a)
        return self.call("harness_admin", agent=who, op="release_defect", args=args)

    def bad(self, regex, who, **a):
        with self.assertRaisesRegex(H.HarnessError, regex):
            self.rd(who, **a)

    def listing(self, **kw):
        return self.h.defects_list(**kw)

    # D1

    # D2
    def test_d2_builder_and_curator_are_refused(self):
        for who in (self.coder, self.cur, self.plain):
            with self.subTest(who=who[:8]):
                self.bad("only a holder of role harness-critic or envoy", who)
        self.assertEqual(self.events("release.defect"), [])

    def test_d2b_by_role_and_id_cannot_be_passed_in(self):
        self.bad(r"unknown args \[.by_role.\]", self.crit, by_role="envoy")                 # refused at the MCP layer
        self.bad(r"unknown args \[.id.\]", self.crit, id="RD-00000")
        with self.assertRaisesRegex(H.HarnessError, "unknown or server-set keys: by_role"):
            self.h.release_defect(self.crit, {"plugin": "crew-coordinator", "version": "0.24.0", "found_in": "build", "severity": "S2",
                                              "summary": "x y z", "by_role": "envoy"})   # and in harness.py itself

    # D3

    # D4

    # D4b (blocker 1)


    # D4c (round 2)



    # D5


    # D6

    def test_d6_a_forged_by_role_is_not_counted(self):
        forged = {"id": "RD-f0f0f", "plugin": "crew-coordinator", "version": "0.24.0", "found_in": "build", "severity": "S0",
                  "summary": "forged", "refs": [], "by_role": "harness-critic", "supersedes": None}
        self.h.store.append("release.defect", self.coder, forged)               # actor holds ops-coder at this seq
        lie = dict(forged, id="RD-f1f1f", by_role="envoy")
        self.h.store.append("release.defect", self.crit, lie)                   # actor is the critic, but claims envoy
        st = H.State(self.h.store.read_all())
        self.assertNotIn("RD-f0f0f", st.defects)
        self.assertNotIn("RD-f1f1f", st.defects)
        self.assertEqual(len(st.defect_rejected), 2)
        self.assertEqual(self.listing()["rows"], [])
        self.assertIn("rejected release.defect events (not counted): 2", self.h.defects_text(dict(self.listing(), rows=[{
            "id": "x", "plugin": "p", "version": "v", "found_in": "build", "severity": "S3", "by_role": "envoy", "summary": "s"}])))


    # D7 guard
    def test_d7_no_approval_action_added(self):
        self.assertNotIn("release_defect", H.Harness.APPROVAL_ACTIONS)
        self.assertIn("release_defect", M.ADMIN_OPS)


if __name__ == "__main__":
    unittest.main()
