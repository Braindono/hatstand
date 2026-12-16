"""0.27.8: the Hatstand guard refuses an employer name in a commit message, a tag object or a ref name. SYNTHETIC names only.
Depends on: scripts/hatstand_guard.py, tests/_env.py."""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: F401  isolate HOME and HARNESS_* first
import hashlib, json, os, shutil, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import hatstand_guard as G

TERMS = "# synthetic\nzzz-synthetic-private-term\n"


def make_home(name_only=()):
    home = tempfile.mkdtemp()
    d = os.path.join(home, "_harness", "data")
    os.makedirs(d)
    with open(os.path.join(home, "_harness", "events.jsonl"), "w") as f:
        f.write(json.dumps({"type": "corpus.recorded", "data": {"title": "t", "tags": []}}) + "\n")
    with open(os.path.join(d, G.TERMS_FILE), "w") as f:
        f.write(TERMS)
    with open(os.path.join(d, G.IDENTITY_FILE), "w") as f:
        f.write("user zzsynthuser\n")
    if name_only:
        with open(os.path.join(d, G.EMP_NAME_ONLY_FILE), "w") as f:
            f.write("\n".join(hashlib.sha256(n.encode()).hexdigest() for n in name_only) + "\n")
    return home


def add_applied(base, *employers):
    for e in employers:
        os.makedirs(os.path.join(base, "Career", "Applied", "2026-01", "01 DONE %s - Synthetic Role" % e), exist_ok=True)


def add_mirrors(home, *employers):
    hf = os.path.join(home, "_harness", "hub_feed")
    os.makedirs(hf, exist_ok=True)
    docs = [{"id": "x%d" % i, "data": {"employer": e}} for i, e in enumerate(employers)]
    for m in G.EMP_MIRRORS:
        with open(os.path.join(hf, m), "w") as f:
            json.dump({"docs": docs}, f)


class Employer(unittest.TestCase):
    def home(self, applied=("Zzsynthco",), mirror=("Zzmirrorco",), name_only=()):
        h = make_home(name_only)
        self.addCleanup(shutil.rmtree, h, True)
        add_applied(h, *applied)
        add_mirrors(h, *mirror)
        return h

    def hits(self, home, text):
        return [x for x in G.check_text("(commit)", "msg", text, G.Rules(home)) if x[3] == G.RULE["emp"]]

    def test_an_applied_folder_employer_is_refused_in_any_case(self):
        h = self.home()
        for t in ("note about Zzsynthco", "note about zzsynthco", "ZZSYNTHCO row"):
            self.assertEqual(len(self.hits(h, t)), 1, t)

    def test_a_mirror_employer_is_refused(self):
        self.assertEqual(len(self.hits(self.home(), "talks to Zzmirrorco soon")), 1)

    def test_the_refusal_never_prints_the_name(self):
        h = self.hits(self.home(), "about Zzsynthco")[0]
        self.assertNotIn("zzsynthco", " ".join(str(p) for p in h).lower())

    def test_a_whole_word_match_only(self):
        self.assertEqual(self.hits(self.home(), "the Zzsynthcorporation file"), [])

    def test_plain_release_text_passes(self):
        self.assertEqual(self.hits(self.home(), "Idle handoff for peers, a forged-approval fix and tag notes."), [])

    def test_a_ref_name_is_checked_too(self):
        h = self.home()
        self.assertEqual(len([x for x in G.check_text("(ref)", "refs/heads/zzsynthco-notes", "refs/heads/zzsynthco-notes", G.Rules(h))
                              if x[3] == G.RULE["emp"]]), 1)

    def test_a_name_only_entry_counts_only_capitalized_or_in_a_slug(self):
        h = self.home(applied=("Zzsynthco", "Zzcommon"), name_only=("zzcommon",))
        self.assertEqual(self.hits(h, "a zzcommon sentence"), [])
        self.assertEqual(len(self.hits(h, "a Zzcommon sentence")), 1)
        self.assertEqual(len(self.hits(h, "see the zzcommon-senior-pm row")), 1)
        self.assertEqual(len(self.hits(h, "zzsynthco is still case-blind")), 1)

    def test_the_allowed_coauthor_address_is_blanked_before_the_search(self):
        h = self.home(applied=("Zzsynthco", "Anthropic"))
        trailer = "fix\n\nCo-Authored-By: Claude <%s>" % G.EMAIL_OK_ADDRESSES[0]
        self.assertEqual(self.hits(h, trailer), [])
        self.assertEqual(len(self.hits(h, "about Anthropic")), 1)

    def test_fullwidth_zero_width_soft_hyphen_and_sharp_s_do_not_hide_a_name(self):
        h = self.home(applied=("Zzsynthco", "Zzstrasse"))
        self.assertEqual(len(self.hits(h, "about \uff3a\uff5a\uff53\uff59\uff4e\uff54\uff48\uff43\uff4f")), 1)   # fullwidth
        self.assertEqual(len(self.hits(h, "about Zzsy\u200bnthco")), 1)                                              # zero width space
        self.assertEqual(len(self.hits(h, "about Zzsyn\u00adthco")), 1)                                              # soft hyphen
        self.assertEqual(len(self.hits(h, "about Zzstra\u00dfe")), 1)    # the entry holds ss (casefold); the text has the sharp s
        self.assertEqual(len(self.hits(h, "about Zzstrasse")), 1)

    def test_a_mirror_row_with_no_employer_adds_nothing(self):
        h = self.home()
        hf = os.path.join(h, "_harness", "hub_feed")
        for m in G.EMP_MIRRORS:
            with open(os.path.join(hf, m), "w") as f:
                json.dump({"docs": [{"id": "release-notes-2026", "data": {}}, {"id": "x", "data": {"employer": "Zzmirrorco"}}]}, f)
        self.assertEqual(self.hits(h, "0.27.8 release notes"), [])
        self.assertEqual(len(self.hits(h, "talks to Zzmirrorco")), 1)

    def test_a_two_letter_entry_counts_only_as_a_name(self):
        h = self.home(applied=("Zzsynthco", "Zq"))
        self.assertEqual(self.hits(h, "the zq index"), [])
        self.assertEqual(len(self.hits(h, "the Zq index")), 1)

    def test_an_entry_that_is_a_dictionary_word_counts_only_as_a_name(self):
        h = self.home(applied=("Zzsynthco", "Zzdictword"))
        words = os.path.join(h, "words")
        with open(words, "w") as f:
            f.write("zzdictword\nother\n")
        r = G.Rules(h, words_file=words)
        hit = lambda t: [x for x in G.check_text("(commit)", "msg", t, r) if x[3] == G.RULE["emp"]]
        self.assertEqual(hit("a zzdictword sentence"), [])
        self.assertEqual(len(hit("a Zzdictword sentence")), 1)
        self.assertEqual(hit("see the zzdictword-based row"), [])                      # no slug match for a dictionary word
        self.assertEqual(len(hit("see the Zzdictword-based row")), 1)
        self.assertEqual(len(hit("zzsynthco stays case-blind")), 1)

    def test_no_word_list_keeps_every_entry_case_blind(self):
        h = self.home(applied=("Zzsynthco", "Zzdictword"))
        r = G.Rules(h, words_file=os.path.join(h, "no-such-words"))
        self.assertEqual(len([x for x in G.check_text("(commit)", "msg", "a zzdictword sentence", r) if x[3] == G.RULE["emp"]]), 1)

    def test_no_employer_source_stops_with_nothing_pushed(self):
        h = make_home()
        self.addCleanup(shutil.rmtree, h, True)
        add_mirrors(h, "Zzmirrorco")
        r = G.Rules(h, applied_dir=os.path.join(h, "nowhere"))
        self.assertIn("employer", r.fatal)
        self.assertIsNotNone(G.check_blobs([("a.md", b"fine\n")], r)[0])

    def test_an_unreadable_mirror_stops_with_nothing_pushed(self):
        h = self.home()
        os.remove(os.path.join(h, "_harness", "hub_feed", G.EMP_MIRRORS[0]))
        self.assertIn("cannot be read", G.Rules(h).fatal)

    def test_a_folder_planted_under_the_home_adds_names_but_removes_none(self):
        h = self.home()
        # the workspace folder is outside the tests' control; the home folder is the second source and the first name stays
        add_applied(h, "Zzextraco")
        self.assertEqual(len(self.hits(h, "about Zzextraco")), 1)
        self.assertEqual(len(self.hits(h, "about Zzsynthco")), 1)


if __name__ == "__main__":
    unittest.main()
