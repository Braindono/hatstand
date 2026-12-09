"""0.27.4 restore fix B and C (D-36e28): capsule_spec lint, the handoff refusal, and the restore "read before acting" line.
Run: python3 -B -m unittest tests.test_capsule_spec"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: F401  isolate HOME and HARNESS_* first
import json, os, sys, tempfile, unittest
from unittest import mock
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import capsule_spec as CS, harness as H

def put(path, text):
    with open(path, "w") as f:
        f.write(text)


HEAD = "---\nhandoff: harness-ops/x\nstatus: open\n---\n# Handoff\n## 3. State\n- ok\n"


def cap(*items):
    return HEAD + "## 5. Next actions\n" + "".join(items) + "## 6. Notes\n- 1. not an item\n"


class Lint(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.home, "specs"))
        self.spec = os.path.join(self.home, "specs", "a.md")
        put(self.spec, "spec")

    def test_existing_spec_passes_absolute_and_relative(self):
        md = cap("1. Build it.\n   Spec: %s\n" % self.spec, "2. Then this. Spec: specs/a.md\n")
        self.assertEqual(CS.lint(md, self.home), [])
        self.assertEqual(CS.spec_paths(md, self.home), [self.spec])          # deduplicated, item order

    def test_missing_spec_line_refused(self):
        self.assertIn("item 1 has no Spec", CS.lint(cap("1. Build it.\n"), self.home)[0])

    def test_missing_path_refused(self):
        self.assertIn("does not exist", CS.lint(cap("1. Build it. Spec: specs/nope.md\n"), self.home)[0])

    def test_none_needs_a_reason(self):
        self.assertIn("Why none", CS.lint(cap("1. Reply. Spec: none\n"), self.home)[0])
        self.assertIn("Why none", CS.lint(cap("1. Reply. Spec: none Why none: ok\n"), self.home)[0])
        self.assertEqual(CS.lint(cap("1. Reply to mail.\n   Spec: none\n   Why none: a one-line reply\n"), self.home), [])
        self.assertEqual(CS.spec_paths(cap("1. Reply. Spec: none\n   Why none: one line\n"), self.home), [])

    def test_template_one_line_form(self):
        # fix round 1 (m-470e2f64d3ce): Exchange/templates/HANDOFF.template.md section 5 writes items on one line with pipes
        md = cap("1. Build it | Spec: %s | Why none: \n" % self.spec, "2. Other | Spec: none | Why none: ad hoc fix\n",
                 "3. Next | Spec: `specs/a.md` |\n")
        self.assertEqual(CS.lint(md, self.home), [])
        self.assertEqual(CS.spec_paths(md, self.home), [self.spec])
        items = CS.next_items(md)
        self.assertEqual([i["spec"] for i in items], [self.spec, "none", "specs/a.md"])
        self.assertEqual(items[1]["why"], "ad hoc fix")
        self.assertIn("does not exist", CS.lint(cap("1. X | Spec: specs/nope.md | Why none: \n"), self.home)[0])
        self.assertIn("Why none", CS.lint(cap("1. X | Spec: none | Why none: \n"), self.home)[0])

    def test_round2_spec_word_in_action_text(self):
        # B1a (critic m-4cbff4020c0a): a lowercase "spec:" in the action is not the field
        md = cap("1. Finish the spec: section 3 | Spec: specs/a.md\n", "2. Draft the spec: intro. Spec: specs/a.md\n")
        self.assertEqual(CS.lint(md, self.home), [])
        self.assertEqual([i["spec"] for i in CS.next_items(md)], ["specs/a.md", "specs/a.md"])

    def test_round2_nested_sub_list_is_not_an_item(self):
        # B1b: indented "1." lines under an item are continuation, not items
        md = cap("1. Build it | Spec: specs/a.md\n   1. sub step\n   2. another\n", "2. Reply | Spec: none | Why none: one line\n")
        self.assertEqual(CS.lint(md, self.home), [])
        self.assertEqual([i["n"] for i in CS.next_items(md)], [1, 2])

    def test_round2_only_regular_files_under_the_roots(self):
        # N1: "/", "~/.zshrc" and a file outside both roots are refused and never printed by restore
        outside = tempfile.mkdtemp()
        put(os.path.join(outside, "x.md"), "x")
        for bad in ("/", "~/.zshrc", os.path.join(outside, "x.md"), "specs"):
            self.assertIn("does not exist", CS.lint(cap("1. X | Spec: %s\n" % bad), self.home)[0], bad)
            self.assertEqual(CS.spec_paths(cap("1. X | Spec: %s\n" % bad), self.home), [], bad)
        self.assertEqual(CS.lint(cap("1. X | Spec: %s\n" % os.path.join(outside, "x.md")), self.home, outside), [])

    def test_round2_fences_and_bold_heading(self):
        # N2: a "## 5" inside a fence is not section 5; "## **5. Next**" is
        fenced = HEAD + "```\n## 5. Next\n1. Fake\n```\n## 6. Notes\n"
        self.assertIsNone(CS.next_items(fenced))
        self.assertEqual(CS.lint(fenced, self.home), [])
        bold = HEAD + "## **5. Next actions**\n1. Build it.\n## 6. Notes\n"
        self.assertIn("item 1 has no Spec", CS.lint(bold, self.home)[0])
        inner = HEAD + "## 5. Next\n1. Do | Spec: specs/a.md\n```\n2. not an item\n## 6 inside fence\n```\n2. Next | Spec: specs/a.md\n## 6. Notes\n"
        self.assertEqual([i["n"] for i in CS.next_items(inner)], [1, 2])

    def test_no_section_5_passes_and_reports_none(self):
        self.assertEqual(CS.lint(HEAD, self.home), [])
        self.assertIsNone(CS.next_items(HEAD))
        self.assertEqual(CS.next_items(cap()), [])

    def test_ops_root_and_tilde(self):
        ops = tempfile.mkdtemp(); open(os.path.join(ops, "s.md"), "w").write("x")
        self.assertEqual(CS.lint(cap("1. X. Spec: s.md\n"), self.home, ops), [])
        with mock.patch.dict(os.environ, {"HARNESS_OPS_ROOT": ops}):
            self.assertEqual(CS.lint(cap("1. X. Spec: s.md\n"), self.home), [])


class Wired(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.home = os.path.join(self.tmp, "Exchange")
        os.makedirs(os.path.join(self.home, "_harness"))
        os.makedirs(os.path.join(self.home, "rules", "roles"))
        self.role_file = os.path.join(self.home, "rules", "roles", "ops-coder.md")
        put(self.role_file, "# ops-coder\n")
        self.spec = os.path.join(self.home, "spec.md")
        put(self.spec, "spec")
        e = mock.patch.dict(os.environ, {"HARNESS_STATE_CACHE": "0"}); e.start(); self.addCleanup(e.stop)
        self.h = H.Harness(self.home)
        self.h.role_define("operator", "ops-coder", "harness-ops")
        self.aid = self.h.register(project="harness-ops", model="claude-sonnet-5-5")["id"]
        self.h.role_assign("operator", "ops-coder", self.aid)

    def events(self, typ):
        return [e for e in self.h.store.read_all() if e["type"] == typ]

    def test_handoff_refused_without_spec_and_nothing_written(self):
        with self.assertRaises(H.HarnessError) as c:
            self.h.handoff(self.aid, cap("1. Build it.\n"))
        self.assertIn("spec lint", str(c.exception)); self.assertIn("item 1", str(c.exception))
        self.assertEqual([e["data"]["source"] for e in self.events("handoff.gate_blocked")], ["spec"])
        self.assertEqual(self.events("capsule.written") + self.events("handoff.sent"), [])

    def test_override_passes_and_is_logged(self):
        self.h.handoff(self.aid, cap("1. Build it.\n"), gate_override="operator said go")
        ov = [e["data"] for e in self.events("handoff.gate_override") if e["data"].get("source") == "spec"]
        self.assertEqual((ov[0]["count"], ov[0]["reason"]), (1, "operator said go"))

    def test_restore_prints_role_file_then_specs(self):
        self.h.handoff(self.aid, cap("1. Build it.\n   Spec: %s\n" % self.spec))
        out = self.h.restore("ops-coder", model="claude-sonnet-5-5", project="harness-ops", confirmed=True)
        text = out if isinstance(out, str) else json.dumps(out)
        line = [l for l in text.replace("\\n", "\n").splitlines() if "Do: read before acting:" in l]
        self.assertTrue(line, text[-1500:])
        self.assertLess(line[0].index(self.role_file), line[0].index(self.spec))

    def test_restore_notes_missing_next_list(self):
        self.h.handoff(self.aid, HEAD)
        out = self.h.restore("ops-coder", model="claude-sonnet-5-5", project="harness-ops", confirmed=True)
        text = (out if isinstance(out, str) else json.dumps(out)).replace("\\n", "\n")
        self.assertIn("no Next list: ask the outgoing capsule owner", text)
        self.assertIn("Do: read before acting: " + self.role_file, text)


if __name__ == "__main__":
    unittest.main()
