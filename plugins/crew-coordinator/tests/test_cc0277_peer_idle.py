"""0.27.7 item 1: peer idle handoff (scripts/peer_idle.py, ctx_hook thin calls). Run: python3 -B tests/test_cc0277_peer_idle.py"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: F401  isolate HOME and HARNESS_* first
import json, os, re, tempfile, unittest
from unittest import mock

from test_cc151_w1 import Base, MODEL
import ctx_hook as C
import harness as H
import mcp_server as M
import peer_idle as P


class Arm(Base):
    def register(self, role):
        if role not in self.h.state().roles:
            self.h.role_define("operator", role, "orch")
        return M.call(self.h, "harness_register", {"role": role, "project": "orch", "model": MODEL})

    def test_peer_gets_the_do_line_with_default_minutes(self):
        r = self.register("ops-coder")
        m = P.LINE_RE.search(r["text"])
        self.assertEqual(m.group(1), "58")
        self.assertIn("send_later(delay_minutes=58", r["text"])

    def test_lifecycle_roles_and_steward_get_none(self):
        for role in P.SKIP:
            self.assertNotIn("peer idle wake", self.register(role)["text"], role)

    def test_minutes_from_config(self):
        os.makedirs(os.path.join(self.home, "_harness"), exist_ok=True)
        cfg = os.path.join(self.home, "_harness", "config.json")
        for value, want in ((20, 20), ("20", 58), (True, 58), (3, 58), (0, 0)):
            with open(cfg, "w") as f:
                json.dump({"idle_wake_peer_min": value}, f)
            self.assertEqual(P.minutes(self.home), want, value)
        self.assertNotIn("peer idle wake", self.register("ops-coder")["text"])

    def test_restore_arms_too(self):
        self.h.role_define("operator", "ops-coder", "orch")
        r = M.call(self.h, "harness_restore", {"role": "ops-coder", "model": MODEL, "project": "orch"})
        self.assertRegex(r["text"], P.LINE_RE)

    def test_notice_goes_to_the_first_task_sender(self):
        self.agent("envoy")
        boss, peer = self.agent("curator"), self.agent("ops-coder")
        self.h.send(boss, "role:ops-coder", "build it", "build", "task")
        r = M.call(self.h, "harness_admin", {"op": "peer_idle", "agent": peer, "args": {}})
        self.assertEqual(r["notified"], "role:curator")
        m = self.h.state().messages[r["id"]]
        self.assertEqual(m["kind"], "notice")
        self.assertIn("role:curator", m["to"])

    def test_notice_defaults_to_the_envoy(self):
        envoy, peer = self.agent("envoy"), self.agent("ops-coder")
        r = M.call(self.h, "harness_admin", {"op": "peer_idle", "agent": peer, "args": {}})
        self.assertEqual(r["notified"], "role:envoy")

    def test_a_refused_schedule_is_reported_not_silent(self):
        envoy, peer = self.agent("envoy"), self.agent("ops-coder")
        r = M.call(self.h, "harness_admin", {"op": "peer_idle", "agent": peer, "args": {"unarmed": True}})
        self.assertIn("NOT hand off", self.h.state().messages[r["id"]]["body"])
        self.assertIn("unarmed:true", P.do_line(self.h, peer))

    def test_career_roles_are_skipped_by_default(self):
        self.h.role_define("operator", "letters-manager", "orch")
        self.assertEqual(P.do_line(self.h, self.agent("letters-manager")), "")

    def test_a_chat_that_never_schedules_is_told(self):
        s = {"peer_nonce": "abc123", "peer_wait": 0}
        got = [P.unarmed_line(s, "Bash", {})[1] for _ in range(3)]
        self.assertEqual(got[:2], [None, None])
        self.assertIn("unarmed:true", got[2])
        s = {"peer_nonce": "abc123", "peer_wait": 0}
        P.unarmed_line(s, "CronCreate", {"prompt": "[idle-handoff] abc123"})
        self.assertNotIn("peer_wait", s)

    def test_a_lifecycle_chat_cannot_report(self):
        envoy = self.agent("envoy")
        with self.assertRaises(H.HarnessError):
            M.call(self.h, "harness_admin", {"op": "peer_idle", "agent": envoy, "args": {}})


class Clock(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp()
        env = mock.patch.dict(os.environ, {"HARNESS_STATE_DIR": tmp})
        env.start()
        self.addCleanup(env.stop)
        self.inp = {"session_id": "s-peer", "cwd": "/x/proj"}
        line = ('◆ Name #abcd1234 · ops-coder · orch\nDo: arm your peer idle wake (58 min): alongside your next tool '
                'call, call send_later(delay_minutes=58, name="idle-handoff orch aaaaaa", message="[idle-handoff] aaaaaa").')
        C.idle_tool(dict(self.inp, tool_name="mcp__h__harness_register", tool_input={}, tool_response=line), 1000)

    def state(self):
        return C.load_note(C.idle_path(self.inp))

    def fire(self, t, nonce=None):
        return C.idle_prompt(dict(self.inp, prompt="%s %s" % (C.WAKE, nonce or self.state()["peer_nonce"])), t, False)

    def tool(self, name, t):
        C.idle_tool(dict(self.inp, tool_name=name, tool_input={}, tool_response="ok"), t)

    def test_idle_peer_hands_off_and_does_not_rearm(self):
        out = self.fire(1000 + 58 * 60)
        self.assertIn("run /handoff", out)
        self.assertIn("op=peer_idle", out)
        self.assertNotIn("send_later", out)
        self.assertIn("Stale", self.fire(9000, "aaaaaa"))

    def test_prompt_resets_the_clock(self):
        self.assertIsNone(C.idle_prompt(dict(self.inp, prompt="go on"), 4000, False))
        out = self.fire(4000 + 600)
        self.assertEqual(re.search(r"delay_minutes=(\d+)", out).group(1), "48")
        self.assertIn("unarmed:true", out)
        self.assertNotIn("/handoff", out)

    def test_work_resets_the_clock_but_arming_calls_do_not(self):
        self.tool("Bash", 4000)
        self.assertIn("send_later", self.fire(4600))
        self.tool("send_later", 4600)
        self.assertIn("run /handoff", self.fire(4000 + 58 * 60))

    def test_unread_mail_resets_the_clock(self):
        C.save_note(C.note_path(self.inp), {"agent": "abcd1234"})
        marker = C.state_path("harness-unread-abcd1234.json")
        C.write_state(marker, "{}")
        os.utime(marker, (4000, 4000))
        self.assertIn("send_later", self.fire(4600))

    def test_a_non_peer_keeps_55_minutes(self):
        inp = dict(self.inp, session_id="s-talk")
        C.save_note(C.idle_path(inp), {"on": True, "project": "orch"})
        out = C.idle_prompt(dict(inp, prompt="hello"), 10 ** 6, False)
        self.assertIn("delay_minutes=55", out)


if __name__ == "__main__":
    unittest.main()
