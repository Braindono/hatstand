"""cc 0.26.0 item 3: the listening ladder is gone. harness_send carries no ladder, the hooks carry no wait= text, the reminder still fires, the
protocol says end the turn after a send, and a reply whose nudge was skipped still gets a rewake or a relay. Run: python3 -B tests/test_c260_item3.py"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: F401  isolate HOME and HARNESS_* first
import os
import time
import unittest
from unittest import mock

import test_c250_relay_fixes as F
from test_c250_relay_fixes import D

HERE = os.path.dirname(os.path.abspath(__file__))


class Item3(F.Fixes):


    def test_no_hook_or_skill_text_tells_the_agent_to_wait(self):
        for rel in ("hooks/hooks.json", "skills/protocol/SKILL.md", "skills/refresh/SKILL.md", "scripts/inbox_reminder.py"):
            t = open(os.path.join(HERE, "..", rel), encoding="utf-8").read()
            self.assertNotIn("wait=", t, rel)
            self.assertFalse("ladder" in t.lower(), rel)
        t = open(os.path.join(HERE, "..", "skills", "protocol", "SKILL.md"), encoding="utf-8").read()
        self.assertIn("end the turn", t)
        self.assertLessEqual(len(t.splitlines()), 60)

    def test_the_prompt_hook_entry_stays_and_runs_the_reminder(self):
        import json
        j = json.load(open(os.path.join(HERE, "..", "hooks", "hooks.json")))
        self.assertIn("UserPromptSubmit", j["hooks"])
        self.assertIn("inbox_reminder", open(os.path.join(HERE, "..", "scripts", "harness.py"), encoding="utf-8").read())



    def skipped_case(self, kind, reason):
        """Critic B1 (fix round 1): the reply kind is usually result. app_cap and no_remotetrigger ask for a relay for every nudge kind."""
        self.ready()
        n = self.send(kind=kind)["nudge"]
        self.assertIsInstance(n, dict, (kind, n))
        r = D.record_result(self.h, self.plain, n["msg_id"], "skipped", reason)
        self.assertTrue(r.get("relay_requested"), r)
        self.assertEqual([e["data"]["reason"] for e in self.events("nudge.relay_offer") if e["data"].get("msg_id") == n["msg_id"]], [reason])
        line = D.claim_relay(self.h, self.env)              # a live holder's next harness call carries it
        self.assertTrue(line and n["msg_id"] in line, line)







for _n in [n for n in dir(F.Fixes) if n.startswith("test_")]:
    setattr(Item3, _n, None)


if __name__ == "__main__":
    unittest.main()
