"""0.27.7: the pre-send fact check wired into the hook dispatcher (factcheck-pre, factcheck-stop). Run: python3 -B tests/test_cc0277_factcheck_wiring.py"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: F401  isolate HOME and HARNESS_* first
import json, os, re, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")
sys.path.insert(0, SCRIPTS)
import harness as H

MODEL = "claude-sonnet-5-5"
SEND = "mcp__plugin_crew-coordinator_crew-coordinator__harness_send"
BAD = "The file /opt/nobody-here/zz/missing.md is written."


class Wired(unittest.TestCase):
    def setUp(self):
        self.home = os.path.join(tempfile.mkdtemp(), "h")
        os.makedirs(os.path.join(self.home, "_harness"))
        self.st = tempfile.mkdtemp()
        self.h = H.Harness(self.home)
        self.h.role_define("operator", "envoy", "harness-ops", carry="none")
        self.h.role_define("operator", "ops-coder", "harness-ops", carry="none")
        self.envoy = self.h.register(project="harness-ops", model=MODEL, session_id="s-e", role="envoy")["id"]
        self.coder = self.h.register(project="harness-ops", model=MODEL, session_id="s-c", role="ops-coder")["id"]
        for a, s in ((self.envoy, "s-e"), (self.coder, "s-c")):
            self.h.store.append("session.bound", a, {"session_id": s, "agent": a})

    def cfg(self, **kw):
        with open(os.path.join(self.home, "_harness", "config.json"), "w") as f:
            json.dump({"factcheck": kw}, f)

    def run_hook(self, event, payload):
        env = dict(os.environ, HARNESS_HOME=self.home, HARNESS_STATE_DIR=self.st)
        r = subprocess.run([sys.executable, "-B", os.path.join(SCRIPTS, "harness.py"), "hook", event], input=json.dumps(payload),
                           capture_output=True, text=True, env=env)
        return r.stdout.strip()

    def send(self, body, to="operator", sid="s-e", **kw):
        return self.run_hook("factcheck-pre", {"session_id": sid, "tool_name": SEND, "tool_input": dict({"to": to, "body": body}, **kw)})

    def events(self):
        return [e["data"] for e in H.Harness(self.home).store.read_all() if e["type"] == "hook.factcheck"]

    def test_a_send_to_the_operator_with_a_missing_path_is_held_once(self):
        out = json.loads(self.send(BAD))
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("Fact check", out["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertEqual(self.send(BAD), "")                       # the second try goes through
        self.assertEqual([e["action"] for e in self.events()], ["hold", "log"])

    def test_a_clean_send_prints_nothing_and_logs_no_text(self):
        self.assertEqual(self.send("All done, nothing to check here."), "")
        self.assertTrue(all("body" not in e and "text" not in e and "lines" not in e for e in self.events()))

    def test_a_send_to_a_peer_is_only_logged(self):
        self.assertEqual(self.send(BAD, to="role:ops-coder"), "")
        self.assertEqual([e["action"] for e in self.events()], ["log"])

    def test_urgent_is_never_held(self):
        self.assertEqual(self.send("URGENT " + BAD), "")

    def test_mode_off_does_nothing(self):
        self.cfg(mode="off")
        self.assertEqual(self.send(BAD), "")
        self.assertEqual(self.events(), [])

    def test_another_tool_is_ignored(self):
        self.assertEqual(self.run_hook("factcheck-pre", {"session_id": "s-e", "tool_name": "mcp__x__harness_sync", "tool_input": {"body": BAD}}), "")
        self.assertEqual(self.events(), [])

    def test_stop_of_an_operator_facing_role_blocks_once_with_a_correction_step(self):
        tp = os.path.join(self.st, "t.jsonl")
        with open(tp, "w") as f:
            f.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": BAD}]}}) + "\n")
        out = json.loads(self.run_hook("factcheck-stop", {"session_id": "s-e", "transcript_path": tp}))
        self.assertEqual(out["decision"], "block")
        self.assertEqual(self.run_hook("factcheck-stop", {"session_id": "s-e", "transcript_path": tp, "stop_hook_active": True}), "")

    def test_stop_of_a_peer_role_is_skipped(self):
        tp = os.path.join(self.st, "t2.jsonl")
        with open(tp, "w") as f:
            f.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": BAD}]}}) + "\n")
        self.assertEqual(self.run_hook("factcheck-stop", {"session_id": "s-c", "transcript_path": tp}), "")
        self.assertEqual(self.events(), [])

    def test_vendored_files_carry_no_machine_path(self):
        for n in ("factcheck.py", "factcheck_hook.py", "ledger_view.py"):
            with open(os.path.join(SCRIPTS, n), encoding="utf-8") as f:
                src = f.read()
            self.assertIsNone(re.search(r"/Users/[a-z][a-z0-9]+/", src), n)
        sys.path.insert(0, SCRIPTS)
        import factcheck_hook as F
        self.assertEqual(F.load_cfg()["mode"], "warn")


if __name__ == "__main__":
    unittest.main()
