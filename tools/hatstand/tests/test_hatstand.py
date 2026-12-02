"""HATSTAND tests. Run: python3 -m unittest discover tests. Uses fake spawn and fixture plists; no job is really run."""
import datetime as dt, glob, json, os, plistlib, shutil, subprocess, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import hatstand_schedule as S, hatstand_gen_schedule as G, hatstand_runtime as R

D = dt.datetime


class FakeProc:
    def __init__(self, rc=None):
        self.pid = 1
        self.rc, self.terminated = rc, False
    def poll(self):
        return self.rc
    def terminate(self):
        self.terminated = True


class Sched(unittest.TestCase):
    def test_daily_catch_up_and_no_double_run(self):
        job = {"name": "j", "daily": [6, 10]}
        now = D(2026, 11, 20, 9, 0)
        self.assertTrue(S.needs_run(job, D(2026, 11, 19, 6, 10), now))          # missed today's 06:10 (asleep): run once
        self.assertFalse(S.needs_run(job, D(2026, 11, 20, 6, 11), now))         # already ran today
        self.assertFalse(S.needs_run(job, D(2026, 11, 19, 6, 10), D(2026, 11, 20, 6, 9)))   # not yet due today
        self.assertEqual(S.last_due(job, D(2026, 11, 20, 6, 9)), D(2026, 11, 19, 6, 10))

    def test_weekly_launchd_weekday_numbers(self):
        mon = {"weekly": [1, 7, 0]}
        sun = {"weekly": [0, 23, 0]}
        now = D(2026, 11, 20, 12, 0)                                            # a Friday
        self.assertEqual(S.last_due(mon, now), D(2026, 11, 16, 7, 0))           # Monday Nov 16, 2026
        self.assertEqual(S.last_due(sun, now), D(2026, 11, 15, 23, 0))          # Sunday Nov 15
        self.assertEqual(S.last_due({"weekly": [7, 23, 0]}, now), D(2026, 11, 15, 23, 0))   # 7 also means Sunday
        self.assertTrue(S.needs_run(mon, D(2026, 11, 9, 7, 0), now))
        self.assertFalse(S.needs_run(mon, D(2026, 11, 16, 7, 0), now))

    def test_interval(self):
        job = {"every": 600}
        self.assertTrue(S.needs_run(job, None, D(2026, 1, 1)))
        self.assertFalse(S.needs_run(job, D(2026, 1, 1, 0, 0), D(2026, 1, 1, 0, 9)))
        self.assertTrue(S.needs_run(job, D(2026, 1, 1, 0, 0), D(2026, 1, 1, 0, 10)))

    def test_next_run(self):
        now = D(2026, 11, 20, 9, 0)
        self.assertEqual(S.next_run({"daily": [23, 55]}, D(2026, 11, 20, 8, 0), now), D(2026, 11, 20, 23, 55))
        self.assertEqual(S.next_run({"daily": [6, 0]}, D(2026, 11, 20, 6, 1), now), D(2026, 11, 21, 6, 0))
        self.assertIsNone(S.next_run({"keepalive": True}, None, now))


class Gen(unittest.TestCase):
    def setUp(self):
        self._old = os.environ.get("HATSTAND_EXTRA")
        os.environ["HATSTAND_EXTRA"] = "/nonexistent/extra.json"      # plist-only tests: no extra jobs

    def tearDown(self):
        os.environ.pop("HATSTAND_EXTRA", None)
        if self._old is not None:
            os.environ["HATSTAND_EXTRA"] = self._old

    def test_extra_jobs_are_appended_from_schedule_extra(self):
        d = tempfile.mkdtemp(prefix="hsg-")
        ex = os.path.join(d, "e.json")
        json.dump({"jobs": [{"name": "hub-backup", "args": ["/x"], "env": {}, "every": 3600}]}, open(ex, "w"))
        os.environ["HATSTAND_EXTRA"] = ex
        self._plist(d, "com.harness.a", ProgramArguments=["/bin/a"], StartInterval=600)
        self.assertEqual([j["name"] for j in G.build(d)["jobs"]], ["a", "hub-backup"])
        shutil.rmtree(d, ignore_errors=True)

    def _plist(self, d, label, **kw):
        base = {"Label": label, "ProgramArguments": ["/usr/bin/python3", "-I", "x.py", "--apply"]}
        base.update(kw)
        with open(os.path.join(d, label + ".plist"), "wb") as f:
            plistlib.dump(base, f)

    def test_exact_args_env_schedule_kept(self):
        with tempfile.TemporaryDirectory() as d:
            self._plist(d, "com.harness.a", StartInterval=600, EnvironmentVariables={"K": "V"})
            self._plist(d, "com.harness.b", StartCalendarInterval={"Hour": 6, "Minute": 10})
            self._plist(d, "com.harness.c", StartCalendarInterval={"Weekday": 0, "Hour": 23, "Minute": 0})
            self._plist(d, "com.harness.d", KeepAlive=True, RunAtLoad=True)
            self._plist(d, "com.harness.hatstand", KeepAlive=True)               # the runtime itself is skipped
            jobs = {j["name"]: j for j in G.build(d)["jobs"]}
            self.assertEqual(set(jobs), {"a", "b", "c", "d"})
            self.assertEqual(jobs["a"]["args"], ["/usr/bin/python3", "-I", "x.py", "--apply"])
            self.assertEqual((jobs["a"]["env"], jobs["a"]["every"]), ({"K": "V"}, 600))
            self.assertEqual(jobs["b"]["daily"], [6, 10])
            self.assertEqual(jobs["c"]["weekly"], [0, 23, 0])
            self.assertTrue(jobs["d"]["keepalive"] and jobs["d"]["run_at_load"])

    def test_checked_in_schedule_matches_live_plists(self):
        live = glob.glob(os.path.expanduser("~/Library/LaunchAgents/com.harness.*.plist"))
        if len(live) != 13 or any(p.endswith("hatstand.plist") for p in live):
            self.skipTest("live plists are not the full set of 13 (partial install state, or HATSTAND installed)")
        os.environ.pop("HATSTAND_EXTRA", None)
        want = G.build(os.path.expanduser("~/Library/LaunchAgents"))
        have = json.load(open(os.path.join(os.path.dirname(__file__), "..", "schedule.json")))
        self.assertEqual(want, have)
        self.assertEqual(len(have["jobs"]), 13 + len(json.load(open(os.path.join(os.path.dirname(__file__), "..", "schedule_extra.json")))["jobs"]))


class Run(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="hatstand-")
        self.calls = []

        def spawn(args, env=None, cwd=None, stdout=None, stderr=None, stdin=None, preexec_fn=None):
            if args[0] == "/nonexistent":
                raise FileNotFoundError(args[0])
            self.calls.append((args, env))
            return FakeProc(self.rcs.pop(0) if self.rcs else None)
        self.rcs = []
        self.spawn = spawn
        self.jobs = [{"name": "ev", "args": ["/bin/a"], "env": {"X": "1"}, "every": 600},
                     {"name": "dy", "args": ["/bin/b"], "env": {}, "daily": [6, 10], "run_at_load": False},
                     {"name": "ix", "args": ["/bin/i"], "env": {"INDEXER_ROOT": "r"}, "keepalive": True, "run_at_load": True}]

    def rt(self):
        return R.Runtime(self.jobs, self.d + "/st", self.d + "/log", spawn=self.spawn)

    def test_first_start_runs_interval_and_keepalive_not_calendar_past(self):
        rt = self.rt()
        started = rt.tick(D(2026, 11, 20, 9, 0))
        self.assertEqual(sorted(started), ["ev", "ix"])                          # dy: baseline only, no catch-up of the past
        env = dict(self.calls)[ "/bin/a"] if False else [e for a, e in self.calls if a == ["/bin/a"]][0]
        self.assertEqual(env["X"], "1")                                          # exact env passed through
        self.assertEqual(rt.tick(D(2026, 11, 20, 9, 1)), [])                    # nothing due, nothing doubled

    def test_catch_up_after_sleep_runs_once(self):
        rt = self.rt()
        rt.tick(D(2026, 11, 20, 9, 0))
        rt2 = self.rt()                                                          # restart (state on disk)
        self.assertIn("dy", rt2.tick(D(2026, 11, 21, 9, 0)))                     # slept through 06:10 on Nov 21
        self.assertNotIn("dy", rt2.tick(D(2026, 11, 21, 9, 1)))

    def test_no_overlap_and_logs(self):
        rt = self.rt()
        rt.tick(D(2026, 11, 20, 9, 0))
        n = len(self.calls)
        rt.tick(D(2026, 11, 20, 9, 11))                                          # ev is still running (poll None): not started again
        self.assertEqual(len(self.calls), n)
        self.assertTrue(os.path.exists(self.d + "/log/ev.log"))

    def test_indexer_restart_with_backoff(self):
        self.rcs = [None, 1]                                                     # ev runs, ix exits at once
        rt = self.rt()
        rt.tick(D(2026, 11, 20, 9, 0))
        n = len([c for c in self.calls if c[0] == ["/bin/i"]])
        rt.tick(D(2026, 11, 20, 9, 0, 5))                                        # reaped; backoff 10 s not elapsed
        self.assertEqual(len([c for c in self.calls if c[0] == ["/bin/i"]]), n)
        self.assertGreater(rt.retry_at["ix"], 0)
        rt.retry_at["ix"] = 0
        rt.tick(D(2026, 11, 20, 9, 0, 40))
        self.assertEqual(len([c for c in self.calls if c[0] == ["/bin/i"]]), n + 1)

    def test_B1_bad_job_does_not_stop_the_others_or_rerun_after_restart(self):
        self.jobs.insert(0, {"name": "bad", "args": ["/nonexistent"], "env": {}, "every": 600})
        self.jobs.append({"name": "cwdbad", "args": ["/bin/c"], "env": {}, "every": 600})
        os.makedirs(self.d + "/st")
        json.dump({"dy": "not-a-date"}, open(self.d + "/st/state.json", "w"))              # unreadable state value
        rt = self.rt()
        started = rt.tick(D(2026, 11, 20, 9, 0))                                          # must not raise
        self.assertIn("ev", started)
        self.assertNotIn("bad", started)
        self.assertIn("cannot start", open(self.d + "/log/bad.log").read())
        self.assertGreater(rt.retry_at["bad"], 0)
        self.calls.clear()
        rt2 = self.rt()                                                                   # crash-restart: state was saved per start
        self.assertNotIn("ev", rt2.tick(D(2026, 11, 20, 9, 1)))

    def test_S1_failed_state_save_does_not_kill_or_unstart(self):
        rt = self.rt()
        def boom(*a, **k):
            raise OSError(28, "No space left on device")
        import builtins
        real_open = builtins.open
        def fake_open(path, mode="r", *a, **k):
            if str(path).startswith(self.d + "/st/state.json") and "w" in mode:
                boom()
            return real_open(path, mode, *a, **k)
        builtins.open = fake_open
        try:
            started = rt.tick(D(2026, 11, 20, 9, 0))                                       # must not raise
        finally:
            builtins.open = real_open
        self.assertEqual(sorted(started), ["ev", "ix"])                                    # started jobs stay started
        self.assertIn("ev", rt.state)                                                      # in-memory state is the truth
        self.assertIn("state not saved", open(self.d + "/log/runtime.err").read())

    def test_nice_is_passed(self):
        got = []
        def spawn(args, **kw):
            got.append(kw.get("preexec_fn"))
            return FakeProc()
        rt = R.Runtime([{"name": "n", "args": ["/bin/n"], "env": {}, "every": 600, "nice": 10}], self.d + "/st", self.d + "/log", spawn=spawn)
        rt.tick(D(2026, 11, 20, 9, 0))
        self.assertTrue(callable(got[0]))

    def test_stop_terminates_children(self):
        rt = self.rt()
        rt.tick(D(2026, 11, 20, 9, 0))
        procs = [p for p, _l, _t in rt.running.values()]
        rt.stop(wait=0)
        self.assertTrue(all(p.terminated for p in procs))

    def test_one_lock(self):
        sched = os.path.join(self.d, "s.json")
        json.dump({"jobs": []}, open(sched, "w"))
        import fcntl
        os.makedirs(self.d + "/st", exist_ok=True)
        held = open(self.d + "/st/.lock", "w")
        fcntl.flock(held, fcntl.LOCK_EX)
        self.assertEqual(R.main(["--schedule", sched, "--state-dir", self.d + "/st", "--log-dir", self.d + "/log"]), 2)

    def test_next_listing(self):
        sched = os.path.join(self.d, "s.json")
        json.dump({"jobs": self.jobs}, open(sched, "w"))
        self.assertEqual(R.main(["--schedule", sched, "--state-dir", self.d + "/st", "--log-dir", self.d + "/log", "--next"]), 0)


if __name__ == "__main__":
    unittest.main()


class TestOnce(unittest.TestCase):
    def test_once_runs_one_time(self):
        import datetime as dt, hatstand_schedule as S
        j = {"once": "2026-12-02T07:00"}
        n = dt.datetime
        self.assertFalse(S.needs_run(j, None, n(2026, 12, 1, 9)))
        self.assertTrue(S.needs_run(j, None, n(2026, 12, 2, 8)))
        self.assertTrue(S.needs_run(j, n(2026, 11, 1), n(2026, 12, 2, 8)))
        self.assertFalse(S.needs_run(j, n(2026, 12, 2, 8), n(2026, 12, 3)))
        self.assertIsNone(S.next_run(j, n(2026, 12, 2, 8), n(2026, 12, 3)))
        self.assertEqual(S.next_run(j, None, n(2026, 12, 1)), n(2026, 12, 2, 7))
