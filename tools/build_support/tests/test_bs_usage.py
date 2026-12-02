"""Tests for bs_usage.py (temp files only; the real ledger is never opened)."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import bs_usage as u  # noqa: E402


def sample(t, sid, tokens, i=0, o=0, cw=0, cr=0):
    return json.dumps({"type": "spend.sample", "t": t, "data": {
        "session_id": sid, "unit": "x", "in": i, "out": o, "cache_w": cw,
        "cache_r": cr, "tokens": tokens, "quota_pct": None}})


class UsageTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.ledger = os.path.join(self.d.name, "events.jsonl")
        self.rd = os.path.join(self.d.name, "readings.tsv")

    def tearDown(self):
        self.d.cleanup()

    def write_ledger(self, lines):
        with open(self.ledger, "w") as f:
            f.write("\n".join(lines) + "\n")

    def add(self, now, pct, resets="2026-12-08T09:00Z"):
        u.add_reading(self.rd, pct, 0, 0, resets, "n", now=now)

    def test_samples_are_increments_summed(self):
        # each sample is the tokens since that session's previous sample; a span sums the samples inside it
        self.write_ledger([
            sample(100, "a", 1000, i=10, o=5, cr=985), sample(200, "a", 500, i=20, o=10, cr=470),
            sample(300, "a", 600, i=30, o=15, cr=555),
            sample(100, "b", 50), sample(250, "b", 40), sample(400, "b", 500)])
        r = u.span_tokens(self.ledger, 150, 350)
        self.assertEqual(r["tokens"], 500 + 600 + 40)
        self.assertEqual(r["in"], 20 + 30)
        self.assertEqual(r["sessions"], 2)
        self.assertEqual(r["unbaselined_sessions"], 0)   # both sessions had an earlier sample

    def test_first_sample_in_span_flagged(self):
        # a session's first sample holds its whole earlier history, so it is counted but flagged
        self.write_ledger([sample(100, "a", 100), sample(200, "a", 300), sample(180, "n", 70)])
        r = u.span_tokens(self.ledger, 150, 250)
        self.assertEqual(r["tokens"], 300 + 70)
        self.assertEqual(r["unbaselined_sessions"], 1)

    def test_reset_span_refused(self):
        self.add(1000, 50)
        self.add(2000, 10)
        self.write_ledger([sample(1500, "a", 5)])
        out = u.report(self.rd, self.ledger)
        self.assertIn("REFUSED", out)
        self.assertIn("no figure", out)

    def test_reset_time_change_refused(self):
        self.add(1000, 10)
        self.add(2000, 20, resets="2026-12-15T09:00Z")
        self.write_ledger([sample(1500, "a", 5)])
        self.assertIn("reset time changed", u.report(self.rd, self.ledger))

    def test_pool_sums(self):
        self.add(1000, 10)
        self.add(2000, 20)
        self.add(3000, 40)
        self.write_ledger([sample(900, "a", 5), sample(2000, "a", 1000), sample(3000, "a", 3000)])
        out = u.report(self.rd, self.ledger)
        self.assertIn("30 points over 2 spans, 4000 tokens", out)
        self.assertIn("tokens per percent: 125 to 143", out)  # 4000/32, 4000/28

    def test_add_rejects_unreadable_value(self):
        with self.assertRaises(ValueError):
            u.add_reading(self.rd, "20%", 0, 0, "2026-12-08T09:00Z", "n", now=1000)
        self.assertFalse(os.path.exists(self.rd) and "20%" in open(self.rd).read())
        self.assertEqual(u.main(["add", "--weekly", "20%", "--resets", "2026-12-08T09:00Z", "--file", self.rd]), 2)

    def test_skipped_row_is_reported(self):
        self.add(1000, 10)
        with open(self.rd, "a") as fh:
            fh.write("2026-12-01T23:00Z\tsrc\t20%\t\t\t2026-12-08T09:00Z\tn\n")
        self.write_ledger([sample(900, "a", 5)])
        self.assertIn("1 reading row(s) could not be read", u.report(self.rd, self.ledger))

    def test_first_samples_make_the_high_end_not_a_floor(self):
        self.add(1000, 10)
        self.add(10000, 20)
        # session x first appears inside the span with 8000 tokens of old history; y already existed
        self.write_ledger([sample(500, "y", 1), sample(2000, "y", 1000), sample(3000, "x", 8000)])
        out = u.report(self.rd, self.ledger)
        self.assertIn("tokens per percent: 91 to 1000", out)   # (9000-8000)/11 to 9000/9
        self.assertIn("NOT a floor", out)

    def test_second_reading_after_recorded_reset_refused(self):
        u.add_reading(self.rd, 90, 0, 0, "2026-12-01T00:30Z", "n", now=1796083200)   # 2026-12-01T00:00Z
        u.add_reading(self.rd, 95, 0, 0, "2026-12-01T00:30Z", "n", now=1796083200 + 7200)
        out = u.report(self.rd, self.ledger)
        self.assertIn("after the first reading's recorded reset time", out)

    def test_short_span_warns(self):
        self.add(1000, 10)
        self.add(2000, 15)
        self.write_ledger([sample(1500, "a", 5)])
        self.assertIn("under 2 hours", u.report(self.rd, self.ledger))

    def test_zero_point_no_figure(self):
        self.add(1000, 10)
        self.add(2000, 10)
        self.write_ledger([sample(900, "a", 0), sample(1500, "a", 999)])
        out = u.report(self.rd, self.ledger)
        self.assertIn("no figure: the range is unbounded", out)
        self.assertNotIn("tokens per percent", out)

    def test_misses_always_print(self):
        self.write_ledger([sample(1, "a", 1)])
        out = u.report(self.rd, self.ledger)  # no readings file at all
        self.assertIn("floor, model mix unadjusted", out)
        self.assertIn("What this count misses", out)
        for m in u.MISSES:
            self.assertIn(m, out)

    def test_corrupt_reading_skipped(self):
        self.add(1000, 10)
        with open(self.rd, "a") as f:
            f.write("garbage\n2026-13-99T99:99Z\ta\tx\t\t\tr\tn\n")
        self.add(2000, 15)
        rows = u.read_readings(self.rd)
        self.assertEqual([r["weekly_all"] for r in rows], [10.0, 15.0])

    def test_ledger_noise_ignored(self):
        self.write_ledger(['{"type":"other","t":1}', "not json spend.sample {", sample(100, "a", 10),
                           '{"type":"spend.sample","t":"x","data":{}}', sample(200, "a", 40)])
        self.assertEqual(u.span_tokens(self.ledger, 150, 250)["tokens"], 40)

    def test_header_created_once(self):
        self.add(1000, 1)
        self.add(2000, 2)
        with open(self.rd) as f:
            self.assertEqual(f.read().count("utc_time"), 1)


if __name__ == "__main__":
    unittest.main()
