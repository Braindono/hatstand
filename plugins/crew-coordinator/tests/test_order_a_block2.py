"""Order A block 2 (spec rev 1): attach messages on by default with a per-session ok log, and the restore gate. Synthetic only."""
import json, os, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.join(HERE, "..", "scripts"))
import restore_gate as G
import attach_hook as AH

SID, DAY = "sess-3333", 86400
EX = os.path.join(os.path.realpath(os.path.expanduser("~")), "synthetic-project")   # gated through config gates.restore_gate.projects


class Gate(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.home, "_harness"))
        self.tr = os.path.join(self.home, "t.jsonl")
        self.prompt("ops-coder")
        self.cfg({"gates": {"restore_gate": {"mode": "enforce"}}})

    def cfg(self, d):
        d = dict(d)
        g = dict(d.get("gates") or {})
        g["restore_gate"] = dict(g.get("restore_gate") or {}, projects=[EX])
        d["gates"] = g
        json.dump(d, open(os.path.join(self.home, "_harness", "config.json"), "w"))

    def prompt(self, text):
        open(self.tr, "w").write(json.dumps({"message": {"role": "user", "content": text}}) + "\n")

    def start(self, source="startup", cwd=EX, **kw):
        G.start(dict({"session_id": SID, "source": source, "cwd": cwd, "transcript_path": self.tr}, **kw), self.home, 1000.0)

    def post(self, tool, ti=None, resp=None):
        G.post({"session_id": SID, "tool_name": tool, "tool_input": ti or {}, "tool_response": resp}, self.home, 1001.0)

    def pre(self, tool="Edit", ti=None, now=1002.0, **kw):
        out = G.pre(dict({"session_id": SID, "tool_name": tool, "tool_input": ti or {}, "transcript_path": self.tr}, **kw), self.home, now)
        return out and out["hookSpecificOutput"]["permissionDecisionReason"]

    def do_reads(self):
        self.post("Read", {"file_path": EX + "/rules/CORE.md"})
        self.post("Bash", {"command": "cat %s/rules/INTENT.md %s/KNOWLEDGE-MAP.md" % (EX, EX)})

    def register(self):
        self.post("mcp__plugin_cc__harness_register", resp=[{"type": "text", "text": "Harness agent X #ab12: pass agent=\"ab12\""}])

    def attach(self, sid=SID, t=1500.0):
        with open(os.path.join(self.home, "_harness", "attach_ok.jsonl"), "a") as f:
            f.write(json.dumps({"t": t, "session_id": sid, "op": "add"}) + "\n")

    def test_fresh_restore_refused_names_register_first(self):
        self.start()
        why = self.pre()
        self.assertIn("Missing: register", why)
        self.assertIn("read rules/CORE.md", why)

    def test_reads_then_attach_open_it(self):
        self.start()
        self.register()
        self.do_reads()
        self.assertIn("attach the Hub", self.pre())
        self.attach(t=900.0)                                     # an attach from before this session started
        self.assertIn("attach the Hub", self.pre())
        self.attach(sid="sess-other")                             # another chat's attach
        self.assertIn("attach the Hub", self.pre())
        self.attach()
        self.assertIsNone(self.pre())
        self.assertIsNone(self.pre("Write"))

    def test_open_while_closed(self):
        self.start()
        self.assertIsNone(self.pre("mcp__p__harness_send", {"to": "role:envoy"}))
        self.assertIn("Restore gate", self.pre("mcp__p__harness_send", {"to": "role:guru"}))
        self.assertIsNone(self.pre("mcp__p__harness_record", {"kind": "note", "tags": ["mistake", "round7"]}))
        self.assertIn("Restore gate", self.pre("mcp__p__harness_record", {"kind": "decision", "tags": []}))
        self.assertIsNone(self.pre("mcp__p__harness_record", {"kind": "note", "tags": "mistake, round7"}))
        for tool in ("Read", "Grep", "mcp__p__harness_register", "mcp__claude-artifacts__publish_files", "mcp__p__harness_inbox"):
            self.assertIsNone(self.pre(tool), tool)

    def test_echo_is_not_a_read_and_missing_state_is_logged(self):
        self.start()
        self.post("Bash", {"command": "echo %s/rules/CORE.md" % EX})
        self.assertIn("read rules/CORE.md", self.pre())
        G.pre({"session_id": "sess-9999", "tool_name": "Edit", "tool_input": {}, "cwd": EX}, self.home, 1003.0)
        G.pre({"session_id": "sess-9999", "tool_name": "Edit", "tool_input": {}, "cwd": EX}, self.home, 1004.0)
        log = [json.loads(l) for l in open(os.path.join(self.home, "_harness", "restore_gate", "log.jsonl"))]
        self.assertEqual(sum(1 for r in log if r.get("no_gate_state")), 1)

    def test_bash_counted_and_forgery_flagged(self):
        self.start()
        self.assertIsNone(self.pre("Bash", {"command": "ls"}))
        self.assertIsNone(self.pre("Bash", {"command": "echo x >> $H/_harness/attach_ok.jsonl"}))
        st = json.load(open(os.path.join(self.home, "_harness", "restore_gate", SID + ".json")))
        self.assertEqual((st["bash_closed"], st["forgery_suspect"]), (2, 1))

    def test_exemptions(self):
        self.start(agent_id="abcd1234")
        self.assertIsNone(self.pre())
        for source in ("compact", "resume"):
            self.start(source=source)
            self.assertIsNone(self.pre())
        self.start(cwd="/opt/elsewhere")
        self.assertIsNone(self.pre())
        self.prompt("[scheduled] steward pass")
        self.start()
        self.assertIsNone(self.pre())
        self.assertIsNone(self.pre(agent_id="abcd1234"))

    def test_observe_then_enforce_and_off(self):
        self.cfg({})
        self.start()
        self.assertIsNone(self.pre(now=1002.0))
        self.assertIn("Restore gate", self.pre(now=1002.0 + 3 * DAY + 1))
        self.cfg({"gates": {"restore_gate": {"mode": "off"}}})
        self.assertIsNone(self.pre())

    def test_corrupt_state_allows_and_main_never_fails(self):
        self.start()
        open(os.path.join(self.home, "_harness", "restore_gate", SID + ".json"), "w").write("{bad")
        self.assertIsNone(self.pre())
        import io, contextlib
        buf = io.StringIO()
        sys.stdin = io.StringIO("not json")
        with contextlib.redirect_stdout(buf):
            self.assertEqual(G.main(["pre"]), 0)
        sys.stdin = sys.__stdin__
        self.assertEqual(buf.getvalue(), "")


class Attach(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.home, "_harness"))

    def test_messages_default_on_and_false_honored(self):
        self.assertTrue(AH.messages_on(self.home))                 # no config file
        json.dump({}, open(os.path.join(self.home, "_harness", "config.json"), "w"))
        self.assertTrue(AH.messages_on(self.home))
        json.dump({"attach_messages": False}, open(os.path.join(self.home, "_harness", "config.json"), "w"))
        self.assertFalse(AH.messages_on(self.home))

    def test_ok_log_checks_the_session_id(self):
        d = os.path.join(self.home, "_harness")
        AH.ok_log(d, SID, "add")
        AH.ok_log(d, "bad id\n", "add")
        rows = [json.loads(l) for l in open(os.path.join(d, "attach_ok.jsonl"))]
        self.assertEqual([r["session_id"] for r in rows], [SID])


if __name__ == "__main__":
    unittest.main()
