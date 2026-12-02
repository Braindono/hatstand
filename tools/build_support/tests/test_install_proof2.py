"""Tests for install_proof2 (the one-time HATSTAND proof entries): file edits only, in a temp folder; no launchctl is ever called here."""
import datetime as dt, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import install_proof2 as I


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.sched = os.path.join(self.d, "schedule.json")
        json.dump({"jobs": [{"name": "keep-me", "args": ["x"], "env": {}, "every": 3600}]}, open(self.sched, "w"))
        self.now = dt.datetime(2026, 12, 2, 9, 0, 0)

    def names(self):
        return [j["name"] for j in json.load(open(self.sched))["jobs"]]

    def test_dry_run_changes_nothing_and_names_the_entries(self):
        out = I.plan(self.sched, self.now)
        self.assertIn("bs-proof-1", out); self.assertIn("2026-12-02T09:03", out); self.assertIn("2026-12-02T09:09", out)
        self.assertEqual(self.names(), ["keep-me"]); self.assertEqual(os.listdir(self.d), ["schedule.json"])

    def test_apply_adds_two_once_jobs_after_a_backup_and_keeps_the_others(self):
        I.apply(self.sched, self.now)
        self.assertEqual(self.names(), ["keep-me", "bs-proof-1", "bs-proof-2"])
        jobs = {j["name"]: j for j in json.load(open(self.sched))["jobs"]}
        self.assertEqual(jobs["bs-proof-1"]["once"], "2026-12-02T09:03"); self.assertEqual(jobs["bs-proof-2"]["once"], "2026-12-02T09:09")
        for n in ("bs-proof-1", "bs-proof-2"):
            self.assertNotIn("every", jobs[n]); self.assertNotIn("daily", jobs[n]); self.assertIn("proof_hatstand.py", " ".join(jobs[n]["args"]))
        self.assertTrue(os.path.exists(self.sched + ".pre-bs-proof2"))

    def test_apply_twice_refuses_and_changes_nothing(self):
        I.apply(self.sched, self.now)
        with self.assertRaises(SystemExit):
            I.apply(self.sched, self.now)
        self.assertEqual(self.names(), ["keep-me", "bs-proof-1", "bs-proof-2"])

    def test_remove_takes_out_only_the_proof_entries(self):
        I.apply(self.sched, self.now)
        self.assertEqual(I.remove(self.sched), 2)
        self.assertEqual(self.names(), ["keep-me"])
        self.assertEqual(I.remove(self.sched), 0)

    def test_never_adds_the_permanent_resume_entry_or_a_live_switch(self):
        I.apply(self.sched, self.now)
        txt = open(self.sched).read()
        self.assertNotIn("bs-resume", txt); self.assertNotIn("LIVE", txt)

    def test_a_job_started_more_than_a_day_late_is_still_removed_by_name(self):
        I.apply(self.sched, self.now)
        j = json.load(open(self.sched)); j["jobs"].append({"name": "bs-proof-2", "args": ["dup"], "env": {}, "once": "2026-12-02T09:09"})
        json.dump(j, open(self.sched, "w"))
        self.assertEqual(I.remove(self.sched), 3)

    # ---- critic blockers 12-01 (m-c5d4985c4421) ----
    def logs(self, **named):
        ld = os.path.join(self.d, "logs"); os.makedirs(ld, exist_ok=True)
        for name, text in named.items():
            open(os.path.join(ld, name.replace("_", "-") + ".log"), "w").write(text)
        return ld

    def test_a_job_log_with_a_start_and_no_exit_after_it_blocks_the_restart(self):
        ld = self.logs(hub_backup="--- hub-backup start 2026-12-02T08:00:00\nout\n--- hub-backup exit 0\n--- hub-backup start 2026-12-02T08:59:00\nworking\n",
                       indexer="--- indexer start 2026-12-02T07:00:00\n--- indexer exit 0\n")
        busy = I.running_jobs(ld)
        self.assertEqual([n for n, _ in busy], ["hub-backup"])
        why = I.restart_blockers(ld, json.load(open(self.sched))["jobs"], self.now)
        self.assertTrue(any("hub-backup" in w for w in why))

    def test_cannot_start_counts_as_finished_and_ignore_skips_a_stale_log(self):
        ld = self.logs(a="--- a start 2026-12-02T08:00:00\n--- a cannot start: boom\n", b="--- b start 2026-11-30T08:00:00\n")
        self.assertEqual([n for n, _ in I.running_jobs(ld)], ["b"])
        self.assertEqual(I.restart_blockers(ld, [], self.now, ignore=("b",)), [])

    def test_a_calendar_job_within_two_minutes_blocks_the_restart(self):
        jobs = [{"name": "daily-x", "args": ["x"], "env": {}, "daily": [9, 1]}, {"name": "far", "args": ["x"], "env": {}, "daily": [4, 30]},
                {"name": "wk", "args": ["x"], "env": {}, "weekly": [2, 8, 59]}]
        why = I.restart_blockers(self.logs(), jobs, self.now)          # now = 09:00:00
        self.assertTrue(any("daily-x" in w for w in why)); self.assertTrue(any("wk" in w for w in why)); self.assertFalse(any("far" in w for w in why))

    def test_apply_deletes_the_old_result_and_phase1_marker_first(self):
        res = os.path.join(self.d, "R.txt"); mark = os.path.join(self.d, "M.txt")
        open(res, "w").write("RESULT: ALL PASS"); open(mark, "w").write("phase1 started old")
        I.apply(self.sched, self.now, result_files=(res, mark))
        self.assertFalse(os.path.exists(res)); self.assertFalse(os.path.exists(mark))

    def test_phase2_marker_check(self):
        import proof_hatstand as P
        m = os.path.join(self.d, "M.txt")
        self.assertFalse(P.phase1_ran(m))
        open(m, "w").write("phase1 started 2026-12-02T09:03:00\n")
        self.assertTrue(P.phase1_ran(m))

    def test_the_worker_outlives_phase_two(self):
        import proof_hatstand as P
        self.assertGreaterEqual(P.WORKER_SECONDS, 900)

    def test_phase2_accepts_exit_0_or_4_without_refused_text(self):
        import proof_hatstand as P
        self.assertTrue(P.resume_ok(0, "x: alive")); self.assertTrue(P.resume_ok(4, "x: UNKNOWN, skipped"))
        self.assertFalse(P.resume_ok(3, "REFUSED: blind")); self.assertFalse(P.resume_ok(0, "REFUSED: something"))

    def test_a_keepalive_job_is_always_running_and_never_blocks_the_restart(self):
        ld = self.logs(indexer="--- indexer start 2026-11-26T10:19:06\n")
        jobs = [{"name": "indexer", "args": ["x"], "env": {}, "keepalive": True}]
        self.assertEqual(I.restart_blockers(ld, jobs, self.now), [])
        self.assertTrue(I.restart_blockers(ld, [], self.now))          # with no schedule knowledge it would block: the rule needs the job list


if __name__ == "__main__":
    unittest.main()
