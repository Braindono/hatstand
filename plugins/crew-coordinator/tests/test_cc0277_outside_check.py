"""0.27.7: the outside_check approval (his consent for a cross-vendor check package). Run: python3 -B tests/test_cc0277_outside_check.py"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: F401  isolate HOME and HARNESS_* first
import unittest

from test_cc151_w1 import Base
import harness as H

SHA = "a" * 64
SHA2 = "b" * 64


class OutsideCheck(Base):
    def ask(self, **args):
        return self.adm("outside_check", self.agent("curator"), **args)

    def sign(self, **args):
        r = self.ask(**args)
        i = r["pending"]
        self.h.approve(i, "cli-tty", self.h._approval_records()[i]["args_digest"][:4], True)
        return i

    def test_request_is_pending_and_counts_for_nothing(self):
        r = self.ask(kind="2", scope="package", sha256=SHA)
        self.assertTrue(r["pending"].startswith("A-"))
        self.assertEqual(self.h.outside_check_grants(), [])

    def test_signed_package_grant_counts(self):
        i = self.sign(kind="1", scope="package", sha256=SHA, company="Acme")
        g = self.h.outside_check_grants()
        self.assertEqual([(x["id"], x["kind"], x["sha256"]) for x in g], [(i, "1", SHA)])

    def test_a_grant_for_another_sha_is_a_different_grant(self):
        self.sign(kind="1", scope="package", sha256=SHA)
        self.assertEqual([x["sha256"] for x in self.h.outside_check_grants()], [SHA])
        self.assertNotIn(SHA2, [x["sha256"] for x in self.h.outside_check_grants()])

    def test_denied_and_expired_never_count(self):
        r = self.ask(kind="2", scope="package", sha256=SHA)
        self.h.deny(r["pending"], "cli-tty")
        self.assertEqual(self.h.outside_check_grants(), [])

    def test_standing_grant_lapses_after_until(self):
        self.sign(kind="2", scope="standing", until="2026-12-31")
        self.assertEqual(len(self.h.outside_check_grants(today="2026-12-31")), 1)
        self.assertEqual(self.h.outside_check_grants(today="2027-01-01"), [])

    def test_signed_revoke_cancels_the_package_grant(self):
        self.sign(kind="1", scope="package", sha256=SHA)
        self.sign(kind="1", scope="package", sha256=SHA2)
        self.sign(kind="1", scope="revoke", sha256=SHA)
        self.assertEqual([x["sha256"] for x in self.h.outside_check_grants()], [SHA2])

    def test_unsigned_revoke_cancels_nothing(self):
        self.sign(kind="2", scope="standing", until="2026-12-31")
        self.ask(kind="2", scope="revoke")
        self.assertEqual(len(self.h.outside_check_grants(today="2026-12-01")), 1)

    def test_signed_revoke_cancels_standing(self):
        self.sign(kind="2", scope="standing", until="2026-12-31")
        self.sign(kind="2", scope="standing", until="2027-03-01")
        self.sign(kind="2", scope="revoke")
        self.assertEqual(self.h.outside_check_grants(today="2026-12-01"), [])

    def test_shape_refusals(self):
        bad = [dict(kind="3", scope="package", sha256=SHA), dict(kind="2", scope="package"),
               dict(kind="2", scope="package", sha256="xyz"), dict(kind="2", scope="standing"),
               dict(kind="2", scope="standing", until="12-31"), dict(kind="2", scope="standing", until="2026-12-31", sha256=SHA),
               dict(kind="1", scope="forever", sha256=SHA), dict(kind="1", scope="revoke", until="2026-12-31"),
               dict(kind=2, scope="package", sha256=SHA)]
        for args in bad:
            with self.assertRaises(Exception, msg=args):
                self.ask(**args)

    def test_an_unknown_key_is_refused(self):
        with self.assertRaises(Exception):
            self.ask(kind="2", scope="package", sha256=SHA, who="me")

    def test_agent_made_grant_event_does_not_count(self):
        r = self.ask(kind="2", scope="package", sha256=SHA)
        self.h.store.append("approval.granted", "agent", {"id": r["pending"], "channel": "mcp", "by": "agent", "state": "granted",
                                                          "args_digest": self.h._approval_records()[r["pending"]]["args_digest"]})
        self.assertEqual(self.h.outside_check_grants(), [])


if __name__ == "__main__":
    unittest.main()
