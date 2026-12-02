"""Tests for design_pulse.py and install_pulse.py: fake fetch, temp folders, no network, no mail, no launchctl."""
import contextlib, datetime as dt, io, json, os, shutil, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import design_pulse as D
import install_pulse as I

FEED = b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>News %d</title><link href="https://a.test/n%d"/><summary>&lt;p&gt;Short   text&lt;/p&gt;</summary></entry></feed>'
SOURCES = [("Feed", "https://a.test/feed.xml", "feed", ""), ("Page", "https://b.test/", "page", "/sites/")]


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.d, True)
        self.pages = {"https://a.test/feed.xml": FEED % (1, 1), "https://b.test/": b'<nav><a href="/sites/menu">Menu</a></nav><a href="#main">Skip to content</a><a href="/sites/x">Site X</a><a href="/login">Log in</a>'}
        self.mail, self.fetched = [], []

    def fetch(self, url):
        self.fetched.append(url)
        got = self.pages.get(url, (404, b""))
        if isinstance(got, Exception):
            raise got
        return got if isinstance(got, tuple) else (200, got)

    def go(self, month, argv=()):
        return D.main(list(argv), out=self.d, fetch=self.fetch, send=lambda s, b: self.mail.append((s, b)),
                      today=dt.date(2026, month, 7), sources=SOURCES)

    def digest(self, month):
        return open(os.path.join(self.d, "2026-%02d.md" % month)).read()

    def test_first_run_then_only_changes_and_one_notice_each(self):
        self.assertEqual(self.go(1), 0)
        first = self.digest(1)
        self.assertIn("[News 1](https://a.test/n1): Short text", first)
        self.assertIn("[Site X](https://b.test/sites/x)", first); self.assertNotIn("Log in", first)
        self.assertNotIn("Menu", first); self.assertNotIn("Skip to", first)
        self.assertEqual(self.mail[0][0], "DESIGN PULSE 2026-01 ready")
        self.pages["https://a.test/feed.xml"] = FEED % (2, 2)
        self.go(2)
        self.assertIn("News 2", self.digest(2)); self.assertNotIn("Site X", self.digest(2)); self.assertIn("no change", self.digest(2))

    def test_a_second_run_in_the_same_month_does_nothing(self):
        self.go(1); before = self.digest(1); n = len(self.fetched)
        self.assertEqual(self.go(1), 0)
        self.assertEqual((self.digest(1), len(self.fetched), len(self.mail)), (before, n, 1))

    def test_robots_disallow_means_not_fetched(self):
        self.pages["https://b.test/robots.txt"] = b"User-agent: *\nDisallow: /\n"
        self.go(1)
        self.assertNotIn("https://b.test/", self.fetched); self.assertIn("robots.txt does not allow", self.digest(1))

    def test_a_blocked_host_is_reported_and_its_old_snapshot_kept(self):
        self.go(1)
        self.pages["https://b.test/"] = OSError("Tunnel connection failed: 403")
        self.go(2)
        self.assertIn("NOT READ", self.digest(2)); self.assertIn("Tunnel connection failed", self.mail[1][1])
        self.assertIn("Site X", open(os.path.join(self.d, "snapshots", "page.json")).read())

    def test_a_page_with_nothing_readable_says_so_and_at_most_15_items(self):
        self.pages["https://b.test/"] = b"<html><script>x()</script></html>"
        self.pages["https://a.test/feed.xml"] = b"<rss><channel>" + b"".join(b"<item><title>T%d</title><link>https://a.test/%d</link></item>" % (i, i) for i in range(20)) + b"</channel></rss>"
        self.go(1)
        self.assertIn("nothing readable", self.digest(1)); self.assertEqual(self.digest(1).count("- [T"), 15); self.assertIn("5 more", self.digest(1))

    def test_dry_run_writes_and_sends_nothing(self):
        self.go(1, ["--dry-run"])
        self.assertEqual((os.listdir(self.d), self.mail), ([], []))

    def files(self):
        return sorted(f for _r, _d, fs in os.walk(self.d) for f in fs)

    def test_no_source_read_writes_no_month_file_and_fails(self):
        self.pages = {}
        self.assertNotEqual(self.go(1), 0)
        self.assertEqual((self.files(), self.mail), ([], []))

    def test_unwritable_snapshot_folder_writes_no_month_file_and_fails(self):
        open(os.path.join(self.d, "snapshots"), "w").close()          # a file where the folder should be
        self.assertNotEqual(self.go(1), 0)
        self.assertEqual((self.files(), self.mail), (["snapshots"], []))

    def test_a_failed_send_is_retried_alone_and_marked_once_sent(self):
        def boom(s, b):
            raise OSError("mailbox locked")
        self.pages["https://b.test/"] = (404, b"")
        self.assertNotEqual(D.main([], out=self.d, fetch=self.fetch, send=boom, today=dt.date(2026, 1, 7), sources=SOURCES), 0)
        self.assertNotIn("2026-01.sent", self.files())
        before, n = self.digest(1), len(self.fetched)
        self.assertEqual(self.go(1), 0)
        self.assertEqual((self.digest(1), len(self.fetched), len(self.mail)), (before, n, 1))
        self.assertIn("Page: HTTP 404", self.mail[0][1]); self.assertIn("2026-01.sent", self.files())
        self.go(1); self.assertEqual(len(self.mail), 1)

    def test_a_big_drop_keeps_the_old_snapshot_and_says_so(self):
        link = '<a href="/sites/%d">Site %d</a>'
        self.pages["https://b.test/"] = "".join(link % (i, i) for i in range(9)).encode()
        self.go(1)
        self.pages["https://b.test/"] = (link % (0, 0)).encode()
        self.go(2)
        self.assertIn("kept the old snapshot", self.digest(2)); self.assertIn("1 items, was 9", self.mail[1][1])
        with open(os.path.join(self.d, "snapshots", "page.json")) as fh:
            self.assertEqual(len(json.load(fh)), 9)

    def test_writes_are_atomic(self):
        self.go(1)
        before = self.digest(1)
        real, D.os.replace = D.os.replace, lambda a, b: (_ for _ in ()).throw(OSError("disk full"))
        try:
            self.pages["https://a.test/feed.xml"] = FEED % (2, 2)
            self.assertNotEqual(self.go(2), 0)
        finally:
            D.os.replace = real
        self.assertEqual(self.digest(1), before)
        self.assertEqual(self.files(), ["2026-01.md", "2026-01.sent", "feed.json", "page.json"])

    def test_robots_429_means_not_fetched(self):
        self.pages["https://b.test/robots.txt"] = (429, b"")
        self.go(1)
        self.assertNotIn("https://b.test/", self.fetched); self.assertIn("robots.txt answered 429", self.digest(1))

    def test_a_cross_host_redirect_reads_that_hosts_robots_first(self):
        self.pages["https://b.test/"] = (301, b"https://c.test/")
        self.pages["https://c.test/robots.txt"] = b"User-agent: *\nDisallow: /\n"
        self.pages["https://c.test/"] = b'<a href="/sites/y">Site Y</a>'
        self.go(1)
        self.assertNotIn("https://c.test/", self.fetched); self.assertIn("robots.txt does not allow", self.digest(1))
        del self.pages["https://c.test/robots.txt"]
        self.go(2)
        self.assertIn("[Site Y](https://c.test/sites/y)", self.digest(2))
        self.assertLess(self.fetched.index("https://c.test/robots.txt"), self.fetched.index("https://c.test/"))

    def test_the_real_fetcher_does_not_follow_redirects_by_itself(self):
        h = D.NoRedirect()
        self.assertIsNone(h.redirect_request(None, None, 301, "", {}, "https://c.test/"))

    def test_a_notice_unsent_at_month_end_still_goes_next_month(self):
        def boom(s, b):
            raise OSError("locked")
        D.main([], out=self.d, fetch=self.fetch, send=boom, today=dt.date(2026, 1, 28), sources=SOURCES)
        self.assertEqual(self.go(2), 0)
        self.assertEqual([m[0] for m in self.mail], ["DESIGN PULSE 2026-01 ready", "DESIGN PULSE 2026-02 ready"])
        self.assertIn("2026-01.sent", self.files())

    def test_a_failed_snapshot_rename_does_not_claim_there_is_no_month_file(self):
        real = D.os.replace
        D.os.replace = lambda a, b: real(a, b) if b.endswith(".md") else (_ for _ in ()).throw(OSError("disk full"))
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                self.assertEqual(self.go(1), 1)
        finally:
            D.os.replace = real
        self.assertIn("2026-01.md", self.files())
        self.assertNotIn("no month file", out.getvalue()); self.assertIn("month file written", out.getvalue())

    def test_installer_dry_run_apply_twice_remove(self):
        s, e, logs, restarts = os.path.join(self.d, "s.json"), os.path.join(self.d, "e.json"), os.path.join(self.d, "logs"), []
        for p in (s, e):
            json.dump({"jobs": []}, open(p, "w"))
        run = lambda *a: I.main(list(a), sched=s, extra=e, log_dir=logs, restart=lambda: restarts.append(1) or 0, now=dt.datetime(2026, 12, 2, 9, 0))
        run(); self.assertEqual((json.load(open(s))["jobs"], restarts), ([], []))
        run("--apply"); run("--apply")
        self.assertEqual([j["name"] for j in json.load(open(s))["jobs"]], ["design-pulse"])
        self.assertEqual(json.load(open(e)), json.load(open(s))); self.assertEqual(len(restarts), 1)
        self.assertEqual(json.load(open(s))["jobs"][0]["weekly"], [1, 3, 15])
        run("--remove", "--apply"); self.assertEqual(json.load(open(s))["jobs"], [])


if __name__ == "__main__":
    unittest.main()
