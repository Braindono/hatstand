"""0.27.6 cap gate: the cap line, the unit, observe then refuse, warnings in a subagent and in a main chat."""
import json, os, subprocess, sys, tempfile, unittest

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts")
sys.path.insert(0, SCRIPTS)
import cap_gate as C
import subagent_cap as S

SID, AID, DAY = "sess-1111", "abc12345", 86400


def turn(mid, new, read=0, out=0):
    u = {"input_tokens": new, "output_tokens": out, "cache_creation_input_tokens": 0, "cache_read_input_tokens": read}
    return json.dumps({"message": {"role": "assistant", "id": mid, "usage": u, "content": []}}) + "\n"


class Cap(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.home, "_harness"))
        self.proj = tempfile.mkdtemp()
        self.main = os.path.join(self.proj, SID + ".jsonl")
        os.makedirs(os.path.join(self.proj, SID, "subagents"))
        self.sub = os.path.join(self.proj, SID, "subagents", "agent-%s.jsonl" % AID)

    def write(self, path, *rows):
        with open(path, "a") as f:
            f.write("".join(rows))

    def call(self, tool="Bash", aid=None, response=None, now=1000.0):
        p = {"session_id": SID, "transcript_path": self.main, "tool_name": tool, "tool_response": response}
        if aid:
            p["agent_id"] = aid
        out = C.post(p, self.home, now)
        return out["hookSpecificOutput"]["additionalContext"] if out else None

    def test_cap_line_only_at_line_start(self):
        self.assertEqual(C.parse_cap("task\n  cap: 70k\n"), 70000)
        self.assertEqual(C.parse_cap("Cap: 1.5K"), 1500)
        self.assertEqual(C.parse_cap("  one item, operator approved). cap: 40k\n  Diff: x"), 40000)
        self.assertEqual(C.parse_cap("  cap: 10k\n  older\n  newer. cap: 60k."), 60000)
        self.assertEqual(C.parse_cap("cap: 0k"), 0)
        for text, cap in (("Build it. cap: 30k tokens", 30000), ("One item (cap: 20k).", 20000), ("**cap: 15k**", 15000)):
            self.assertEqual(C.parse_cap(text), cap, text)
        for text in ('every brief carries a "cap: 70k" line', "every brief carries a cap: 70k line", "> cap: 90k", "  > done. cap: 90k", "cap: Nk", "cap 70k", "", None):
            self.assertIsNone(C.parse_cap(text), text)

    def test_observe_three_days_then_refuse(self):
        p = {"session_id": SID, "tool_name": "Agent", "tool_input": {"prompt": "do it", "description": "d"}}
        self.assertIsNone(C.pre(p, self.home, 1000.0))
        out = C.pre(p, self.home, 1000.0 + 3 * DAY + 1)
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIsNone(C.pre(dict(p, tool_input={"prompt": "do it\ncap: 30k"}), self.home, 1000.0 + 4 * DAY))
        self.assertIsNone(C.pre(dict(p, tool_name="Bash"), self.home, 1000.0 + 4 * DAY))

    def test_subagent_warns_at_80_and_100_without_preload_or_cache_reads(self):
        self.write(self.sub, json.dumps({"message": {"role": "user", "content": "work\ncap: 10k"}}) + "\n", turn("m0", 57000), turn("m1", 1000, read=900000))
        self.assertIsNone(self.call(aid=AID))
        self.write(self.sub, turn("m2", 6000), turn("m2", 7000, out=100))   # the same message streamed twice counts once
        self.assertIn("(81%", self.call(aid=AID))
        self.assertIsNone(self.call(aid=AID))
        self.write(self.sub, turn("m3", 3000))
        self.assertIn("stop here", self.call(aid=AID))
        self.assertEqual([c["cap_tokens"] for c in S.read_caps(self.home)], [10000])
        self.assertEqual(S.usage_of(self.sub)[0], 11100)

    def test_main_chat_armed_by_mail_counts_only_after_it(self):
        self.write(self.main, turn("m1", 500000))
        self.assertIsNone(self.call())
        self.assertIsNone(self.call(tool="mcp__x__harness_inbox", response=[{"type": "text", "text": "mail\n  cap: 10k\n"}]))
        self.write(self.main, turn("m2", 12000))
        self.assertIn("ask before spending more", self.call())
        self.call(tool="mcp__x__harness_inbox", response="  cap: 0k")           # order A rev 1: a disarm with no sender is ignored
        self.write(self.main, turn("m3", 90000))
        self.assertIn("Stop line passed", self.call())

    def test_hook_never_fails_a_tool(self):
        env = dict(os.environ, HARNESS_HOME=self.home)
        for arg, text in (("pre", "not json"), ("post", "[]"), ("bad", "{}")):
            r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "cap_gate.py"), arg], input=text, env=env, capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout), (0, ""))


if __name__ == "__main__":
    unittest.main()
