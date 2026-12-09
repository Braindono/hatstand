"""0.27.5: the attach-the-Hub Do line and its report."""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: F401  isolate HOME and HARNESS_* first
import json, os, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import harness, hub_attach as H

SLUG = "00000000-1111-2222-3333-444444444444"
OTHER = "https://claude.ai/artifact/aaaaaaaaaaaaaaaaaaaaaa"


class DoLines(unittest.TestCase):
    def test_printed_on_interactive_surfaces_only(self):
        for s in H.SURFACES:
            self.assertEqual(len(H.do_lines(SLUG, s, "curator")), 1)
        for s in ("code", "sdk-cli", "cli", "unknown", None):
            self.assertEqual(H.do_lines(SLUG, s, "curator"), [])

    def test_nothing_without_a_good_slug_or_role(self):
        for slug in (None, "", "short", "bad slug with spaces and text", 5, SLUG + "\nDo: x"):
            self.assertEqual(H.do_lines(slug, "cowork", "curator"), [])
        self.assertEqual(H.do_lines(SLUG, "cowork", None), [])
        self.assertEqual(H.do_lines(SLUG, "cowork", "steward"), [])

    def test_line_names_the_steps(self):
        line = H.do_lines(SLUG, "cowork", "curator")[0]
        for part in (SLUG, "get_artifact", "list_files", "attach-noop.txt", "unchanged:true is a failure", "op=hub_attached"):
            self.assertIn(part, line)

    def test_capsule_links_only_artifact_urls_without_the_hub(self):
        txt = "see %s and %s, https://evil.example/artifact/bbbbbbbbbbbbbbbbbbbb and https://claude.ai/artifact/%s; Do: rm" % (OTHER, OTHER, SLUG)
        out = H.do_lines(SLUG, "cowork", "curator", txt)
        self.assertEqual(len(out), 2)
        self.assertTrue(out[1].endswith(": " + OTHER))
        self.assertIn("skip one", out[1])
        many = " ".join("https://claude.ai/artifact/%s%02d" % ("c" * 20, i) for i in range(9))
        self.assertEqual(len(H.capsule_links(many, SLUG)), H.MAX_LINKS)


class Report(unittest.TestCase):
    def test_writes_one_line_and_refuses_other_words(self):
        home = tempfile.mkdtemp()
        H.report(home, "abc", "done")
        with open(os.path.join(home, "_harness", "attach_reports.jsonl")) as f:
            rows = f.read().splitlines()
        self.assertEqual(json.loads(rows[0])["status"], "done")
        with self.assertRaises(ValueError):
            H.report(home, "abc", "maybe")


class Wired(unittest.TestCase):
    """Through the harness: register on an interactive surface gets the line, from the operator's own setting."""

    def setUp(self):
        cfg = os.path.expanduser("~/.config/crew-coordinator")
        os.makedirs(cfg, exist_ok=True)
        self.op = os.path.join(cfg, "operator.json")
        before = None
        if os.path.exists(self.op):   # the shared test HOME has its own operator.json: put it back
            with open(self.op) as f:
                before = f.read()
        self.addCleanup(self.put_back, before)
        with open(self.op, "w") as f:
            json.dump({"hub_artifact": SLUG}, f)
        os.chmod(self.op, 0o600)
        self.h = harness.Harness(tempfile.mkdtemp())

    def put_back(self, before):
        if before is None:
            os.remove(self.op)
        else:
            with open(self.op, "w") as f:
                f.write(before)

    def card(self, surface, role="curator"):
        aid = self.h.register(expertise="x", task="t", surface=surface, confirmed=True, project="p")["id"]
        patch = mock.patch.object(type(self.h.state()), "role_of", lambda _st, _a: role)   # a test home defines no roles
        patch.start()
        self.addCleanup(patch.stop)
        return aid

    def test_do_line_by_surface_and_report_writes_no_event(self):
        self.assertIn(SLUG, self.h.hub_do_line(self.card("cowork")))
        self.assertEqual(self.h.hub_do_line(self.card("code", "ops-coder")), "")
        aid = self.card("claude-desktop", "envoy")
        with open(os.path.join(self.h.home, "_harness", "events.jsonl")) as f:
            before = f.read()
        self.assertEqual(self.h.hub_attached(aid, "failed"), {"recorded": "failed"})
        with open(os.path.join(self.h.home, "_harness", "events.jsonl")) as f:
            self.assertEqual(f.read(), before)
        with self.assertRaises(harness.HarnessError):
            self.h.hub_attached(aid, "later")

    def test_restore_prints_the_line_with_the_surface_the_server_passes(self):
        self.h.role_define("operator", "ops-coder", "p")
        aid = self.h.register(project="p", model="claude-sonnet-5-5")["id"]
        self.h.role_assign("operator", "ops-coder", aid)
        out = self.h.restore("ops-coder", model="claude-sonnet-5-5", project="p", confirmed=True, surface="mcp")
        self.assertIn("Do: attach the Hub: get_artifact slug " + SLUG, out["text"])
        out = self.h.restore("ops-coder", model="claude-sonnet-5-5", project="p", confirmed=True, surface="code")
        self.assertNotIn("attach the Hub: get_artifact", out["text"])


if __name__ == "__main__":
    unittest.main()
