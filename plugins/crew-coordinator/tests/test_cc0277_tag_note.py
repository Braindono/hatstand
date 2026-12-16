"""0.27.7: the release tag note (hatstand_check.tag_note and the `note` command). Run: python3 -B tests/test_cc0277_tag_note.py"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: F401
import os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")
sys.path.insert(0, SCRIPTS)
import hatstand_check as C

LOG = """# Changelog

## 0.2.0 (2026-12-11): thing
Tag note: Adds a weekly summary of review findings.
Scope items:
- x

## 0.1.0: older
Tag note: Older note.
"""


class Pure(unittest.TestCase):
    def test_the_note_of_the_named_version_only(self):
        self.assertEqual(C.tag_note(LOG, "0.2.0"), "Adds a weekly summary of review findings.")
        self.assertEqual(C.tag_note(LOG, "0.1.0"), "Older note.")
        self.assertIsNone(C.tag_note(LOG, "0.3.0"))

    def test_a_note_before_any_heading_or_in_another_block_is_not_used(self):
        self.assertIsNone(C.tag_note("Tag note: Early.\n## 0.2.0\nno note here\n## 0.1.0\nTag note: Old.\n", "0.2.0"))

    def test_too_long_or_odd_characters_are_dropped(self):
        for note in ("x" * 91, "Uses $(rm) here", "Has `ticks`", 'Has "quotes"', "Back\\slash", "Line\tTab"):
            self.assertIsNone(C.tag_note("## 1.0.0\nTag note: %s\n" % note, "1.0.0"), note)
        self.assertEqual(C.tag_note("## 1.0.0\nTag note: %s\n" % ("x" * 90), "1.0.0"), "x" * 90)

    def test_a_heading_with_v_prefix_and_colon(self):
        self.assertEqual(C.tag_note("## v1.0.0: t\nTag note: Fine.\n", "1.0.0"), "Fine.")


class Command(unittest.TestCase):
    def run_note(self, home, log_text, version="0.2.0"):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "CHANGELOG.md")
        with open(p, "w") as f:
            f.write(log_text)
        r = subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, "hatstand_check.py"), "note", p, version, "--home", home],
                           capture_output=True, text=True)
        return r.returncode, r.stdout.strip()

    def test_no_lists_means_no_note_printed(self):
        home = tempfile.mkdtemp()            # no corpus and no term lists: the rules are fatal
        self.assertEqual(self.run_note(home, LOG), (0, ""))

    def test_a_missing_changelog_prints_nothing(self):
        home = tempfile.mkdtemp()
        r = subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, "hatstand_check.py"), "note", "/nonexistent/x.md", "1.0.0", "--home", home],
                           capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, ""))


if __name__ == "__main__":
    unittest.main()
