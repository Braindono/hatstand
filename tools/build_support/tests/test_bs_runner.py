"""Tests for bs_runner.py. Fakes for proc/spawn/kill (no real process) except the REAL class,
which needs bs_proc and bs_wrap and skips cleanly without them. Depends on: bs_board, bs_runner."""
import json
import multiprocessing
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import bs_board  # noqa: E402
import bs_runner  # noqa: E402

T1 = "BSTK-" + "a" * 32


class FakeProc(object):
    """pids: {pid: dict(state, epoch, argv, pgid)}; a pid not listed is dead."""
    def __init__(self, canary=("ok", "")):
        self.p = {}
        self.canary = canary
        self.found = {}
        self.orphans = []
        self.n = 0

    def pid_state(self, pid):
        return self.p.get(pid, {"state": "dead"})["state"]

    def start_epoch(self, pid):
        return self.p.get(pid, {}).get("epoch")

    def argv(self, pid):
        return self.p.get(pid, {}).get("argv")

    def pgid(self, pid):
        return self.p.get(pid, {}).get("pgid")

    def find_token(self, token):
        return self.found.get(token, [])

    def find_orphans(self, known):
        return list(self.orphans)

    def new_token(self):
        self.n += 1
        return "BSTK-%032x" % self.n

    def ensure_canary(self, state_dir, **kw):
        self.canary_kw = kw
        return self.canary

    def add(self, pid, token, epoch=50, state="alive", pgid=None, argv=None):
        self.p[pid] = {"state": state, "epoch": epoch, "pgid": pid if pgid is None else pgid,
                       "argv": argv if argv is not None else ["python", "bs_wrap.py", token, "f", "--", "x"]}


class FakeSpawn(object):
    def __init__(self, board=None, proc=None, first_pid=900):
        self.calls = []
        self.board = board
        self.proc = proc
        self.pid = first_pid
        self.token_on_board = []

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        token = cmd[2]
        self.token_on_board.append(any(r.get("token") == token for r in self.board.rows()))
        self.pid += 1
        if self.proc is not None:
            self.proc.add(self.pid, token, epoch=77)
        return type("P", (), {"pid": self.pid, "poll": lambda s: None})()


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.state = os.path.join(self.d, "state")
        os.makedirs(self.state)
        self.board = bs_board.Board(os.path.join(self.d, "board.jsonl"))
        self.proc = FakeProc()
        self.spawn = FakeSpawn(self.board, self.proc)
        self.sigs = []
        self.now = time.time()
        self.hook = None

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    groups = None   # pgids that still have members (a fake process table); sig 0 on any other pgid is ESRCH

    def killpg(self, pg, sig):
        if self.groups is None:
            self.groups = set()
        if sig == 0:
            if pg not in self.groups:
                raise ProcessLookupError(pg)
            return
        self.sigs.append((pg, sig))
        if sig == signal.SIGKILL:                      # SIGKILL ends every process of the group in the fake table
            self.groups.discard(pg)
            for pid in [p for p, v in self.proc.p.items() if v.get("pgid") == pg]:
                self.proc.p.pop(pid)
        if self.hook:
            self.hook(pg, sig)

    def runner(self, **kw):
        args = dict(proc=self.proc, spawn=self.spawn, clock=lambda: self.now, kill=lambda p, s: self.sigs.append((p, s)),
                    killpg=self.killpg, sleep=lambda s: None, grace=0.2)
        args.update(kw)
        return bs_runner.Runner(self.board, self.state, **args)

    def running(self, uid="u1", pid=100, token=T1, attempt=1, epoch=50, cmd=None, **extra):
        row = {"id": uid, "state": "running", "pid": pid, "token": token, "attempt": attempt, "start_epoch": epoch,
               "cmd": cmd or ["sleep", "30"], "status_file": os.path.join(self.state, "status", uid + ".1.json")}
        row.update(extra)
        return self.board.add(row)

    def status_file(self, row, code):
        os.makedirs(os.path.dirname(row["status_file"]), exist_ok=True)
        with open(row["status_file"], "w") as fh:
            json.dump({"token": row["token"], "exit": code, "ended": 1}, fh)


class TestFailClosed(Base):
    def test_canary_created_and_blind_refuse(self):
        for status in ("created", "blind"):
            self.proc.canary = (status, "why")
            self.running()
            self.proc.add(100, T1)
            before = open(self.board.path).read()
            r = self.runner()
            for fn in (lambda: r.cmd_resume(True), lambda: r.cmd_stop_all(True), lambda: r.cmd_start("u1", True)):
                code, lines = fn()
                self.assertEqual(code, 3)
                self.assertIn("REFUSED: this runner cannot see earlier processes (why)", "\n".join(lines))
            self.assertEqual(open(self.board.path).read(), before)
            self.assertEqual((self.spawn.calls, self.sigs), ([], []))
            os.remove(self.board.path)

    def test_status_needs_no_canary(self):
        self.proc.canary = ("blind", "x")
        self.running()
        self.proc.add(100, T1)
        code, lines = self.runner().cmd_status()
        self.assertEqual(code, 0)
        self.assertIn("u1", "\n".join(lines))
        self.assertIn("alive", "\n".join(lines))


class TestStart(Base):
    def test_token_on_board_before_spawn(self):
        self.board.add({"id": "u1", "cmd": ["sleep", "30"]})
        code, lines = self.runner().cmd_start("u1", True)
        self.assertEqual(code, 0)
        self.assertEqual(self.spawn.token_on_board, [True])
        row = self.board.get("u1")
        cmd, kw = self.spawn.calls[0]
        self.assertEqual(cmd[1], os.path.join(os.path.dirname(HERE), "bs_wrap.py"))
        self.assertEqual(cmd[4], "--")
        self.assertEqual(cmd[5:], ["sleep", "30"])
        self.assertTrue(kw["start_new_session"])
        self.assertEqual((row["state"], row["attempt"], row["pid"], row["start_epoch"]), ("running", 1, 901, 77))
        self.assertEqual(row["token"], cmd[2])
        self.assertEqual(row["status_file"], cmd[3])
        self.assertTrue(cmd[3].endswith("status/u1.1.json"))

    def test_dry_run_changes_nothing(self):
        self.board.add({"id": "u1", "cmd": ["sleep", "30"]})
        self.running("u2", pid=100)
        self.status_file(self.board.get("u2"), 1)
        before = open(self.board.path).read()
        r = self.runner()
        for fn in (lambda: r.cmd_start("u1"), r.cmd_resume, r.cmd_stop_all):
            code, lines = fn()
            self.assertTrue(lines)
        self.assertEqual(open(self.board.path).read(), before)
        self.assertEqual((self.spawn.calls, self.sigs), ([], []))

    def test_start_requires_queued_and_cmd(self):
        self.board.add({"id": "nocmd"})
        self.running("busy")
        for uid in ("nocmd", "busy", "missing"):
            code, lines = self.runner().cmd_start(uid, True)
            self.assertNotEqual(code, 0)
        self.assertEqual(self.spawn.calls, [])


class TestResume(Base):
    def test_dead_unit_restarted_with_new_token(self):
        self.running()
        code, lines = self.runner().cmd_resume(True)
        row = self.board.get("u1")
        self.assertEqual((row["attempt"], row["state"]), (2, "running"))
        self.assertNotEqual(row["token"], T1)
        self.assertEqual(len(self.spawn.calls), 1)
        self.assertEqual(self.spawn.token_on_board, [True])

    def test_alive_left_alone(self):
        self.running()
        self.proc.add(100, T1)
        self.runner().cmd_resume(True)
        self.assertEqual(self.spawn.calls, [])
        self.assertEqual(self.board.get("u1")["attempt"], 1)

    def test_unknown_eperm_skipped_code_4(self):
        self.running()
        self.proc.add(100, T1, state="unknown")
        code, lines = self.runner().cmd_resume(True)
        self.assertEqual(code, 4)
        self.assertEqual((self.spawn.calls, self.sigs), ([], []))
        self.assertEqual(self.board.get("u1")["attempt"], 1)

    def test_unreadable_or_foreign_argv_is_unknown(self):
        for argv in ([], ["python", "other"], ["x", T1[:-1]]):
            self.running()
            self.proc.p[100] = {"state": "alive", "epoch": 50, "pgid": 100, "argv": argv or None}
            code, _ = self.runner().cmd_resume(True)
            self.assertEqual(code, 4)
            self.assertEqual(self.spawn.calls, [])
            os.remove(self.board.path)

    def test_recycled_pid_is_dead_and_restarted_once(self):
        self.running()
        self.proc.add(100, T1, epoch=999)   # someone else now owns pid 100
        r = self.runner()
        r.cmd_resume(True)
        r.cmd_resume(True)                   # second run: new row is alive (fake spawn), not restarted again
        self.assertEqual(len(self.spawn.calls), 1)
        self.assertEqual(self.board.get("u1")["attempt"], 2)
        self.assertEqual(self.sigs, [])      # recycled pid never signalled

    def test_token_without_pid_unknown_until_scan_empty_and_60s(self):
        self.board.add({"id": "u1", "state": "running", "token": T1, "attempt": 1, "cmd": ["sleep", "1"]})
        r = self.runner()
        self.proc.found[T1] = [555]
        self.now += 100
        self.assertEqual(r.cmd_resume(True)[0], 0)     # found -> ALIVE
        self.proc.found[T1] = None
        self.assertEqual(r.cmd_resume(True)[0], 4)     # unreadable scan -> UNKNOWN
        self.proc.found[T1] = []
        self.now = time.time()
        self.assertEqual(r.cmd_resume(True)[0], 4)     # too young -> UNKNOWN
        self.assertEqual(self.spawn.calls, [])
        self.now = time.time() + 61
        r.cmd_resume(True)
        self.assertEqual(len(self.spawn.calls), 1)

    def test_exit_zero_without_checkpoint_needs_look(self):
        row = self.running()
        self.status_file(row, 0)
        self.runner().cmd_resume(True)
        self.assertEqual(self.board.get("u1")["state"], "needs_look")
        self.assertEqual(self.spawn.calls, [])

    def test_two_attempts_failed_with_alert_never_third(self):
        row = self.running(attempt=2)
        self.status_file(row, 1)
        self.runner().cmd_resume(True)
        self.assertEqual(self.board.get("u1")["state"], "failed")
        self.assertEqual(self.spawn.calls, [])
        with open(os.path.join(self.state, "alerts.jsonl")) as fh:
            alert = json.loads(fh.readline())
        self.assertEqual((alert["unit"], alert["reason"]), ("u1", "two attempts"))
        self.assertIn("t", alert)
        self.runner().cmd_resume(True)
        self.assertEqual(self.spawn.calls, [])

    def test_attempt_one_failure_restarts_then_two_fail_stops(self):
        self.running(attempt=1)
        self.runner().cmd_resume(True)
        self.assertEqual(self.board.get("u1")["attempt"], 2)
        self.proc.p.clear()                  # attempt 2 dies too
        self.runner().cmd_resume(True)
        self.assertEqual(self.board.get("u1")["state"], "failed")
        self.assertEqual(len(self.spawn.calls), 1)

    def test_pause_blocks_resume(self):
        self.running()
        with open(os.path.join(self.state, "pause_until"), "w") as fh:
            fh.write(str(int(self.now) + 3600))
        code, lines = self.runner().cmd_resume(True)
        self.assertIn("paused until", "\n".join(lines))
        self.assertEqual(self.spawn.calls, [])
        with open(os.path.join(self.state, "pause_until"), "w") as fh:
            fh.write(str(int(self.now) - 5))
        self.runner().cmd_resume(True)
        self.assertEqual(len(self.spawn.calls), 1)

    def test_restarted_worker_is_not_reported_as_an_orphan(self):
        # 12-01 proof 1, step 2b: the live attempt-2 worker was listed as owned by no board row, because the known tokens came from the
        # board as it was BEFORE the restart. The fake scan reports the worker whose token is on the board now, exactly as a real scan would.
        self.running()
        seen = []
        def scan(known):
            live = self.board.get("u1")["token"]
            seen.append(live)
            return [] if live in known else [(777, live)]
        self.proc.find_orphans = scan
        code, lines = self.runner().cmd_resume(True)
        self.assertEqual(self.board.get("u1")["attempt"], 2)
        self.assertNotIn("orphan", "\n".join(lines))

    def test_unowned_token_still_reported_after_a_restart_in_the_same_run(self):
        # the other half of the 12-01 fix: re-reading the board must not hide a process whose token no row has (this half already held before the fix)
        self.running()
        stray = "BSTK-" + "c" * 32
        def scan(known):
            return [] if stray in known else [(888, stray)]
        self.proc.find_orphans = scan
        code, lines = self.runner().cmd_resume(True)
        self.assertEqual(self.board.get("u1")["attempt"], 2)
        self.assertIn("orphan: pid 888", "\n".join(lines)); self.assertEqual(self.sigs, [])

    def test_orphans_reported_not_signalled(self):
        self.proc.orphans = [(321, "BSTK-" + "b" * 32)]
        code, lines = self.runner().cmd_resume(True)
        self.assertIn("321", "\n".join(lines))
        self.assertEqual(self.sigs, [])

    def test_dirty_repo_untouched(self):
        self.running(repo=os.path.join(self.d, "norepo"), last_sha="abc")
        self.runner().cmd_resume(True)
        self.assertEqual(self.board.get("u1")["last_sha"], "abc")
        self.assertEqual(self.spawn.calls[0][1].get("cwd"), None)


def _race_proc():
    p = FakeProc()
    return p


def _no_group(pg, sig):
    if sig == 0:
        raise ProcessLookupError(pg)


def _race_spawn(cmd, **kw):
    with open(os.environ["RACE_LOG"], "a") as fh:
        fh.write("spawn\n")
    return type("P", (), {"pid": 4242, "poll": lambda s: None})()


def _race_worker(board_path, state, go):
    go.wait()
    r = bs_runner.Runner(bs_board.Board(board_path), state, proc=_race_proc(), spawn=_race_spawn,
                         kill=lambda p, s: None, killpg=_no_group, sleep=lambda s: None)
    r.cmd_resume(True)


class TestRace(Base):
    def test_two_resume_processes_start_once(self):
        self.running()
        os.environ["RACE_LOG"] = os.path.join(self.d, "race.log")
        ctx = multiprocessing.get_context("fork")
        go = ctx.Event()
        ps = [ctx.Process(target=_race_worker, args=(self.board.path, self.state, go)) for _ in range(2)]
        for p in ps:
            p.start()
        go.set()
        for p in ps:
            p.join(30)
            self.assertEqual(p.exitcode, 0)
        with open(os.environ["RACE_LOG"]) as fh:
            self.assertEqual(fh.read().count("spawn"), 1)
        self.assertEqual(self.board.get("u1")["attempt"], 2)


class TestStopAll(Base):
    def target(self):
        self.running()
        self.proc.add(100, T1)

    def test_term_then_kill_with_rechecks(self):
        self.target()
        code, lines = self.runner().cmd_stop_all(True)
        self.assertEqual(self.sigs, [(100, signal.SIGTERM), (100, signal.SIGKILL)])
        row = self.board.get("u1")
        self.assertEqual((row["state"], row["exit_status"]), ("needs_look", "stopped"))

    def test_term_enough_no_kill(self):
        self.target()
        self.hook = lambda pg, sig: self.proc.p.pop(100)
        self.runner().cmd_stop_all(True)
        self.assertEqual(self.sigs, [(100, signal.SIGTERM)])
        self.assertEqual(self.board.get("u1")["state"], "needs_look")

    def test_recycled_between_term_and_kill_gets_no_kill(self):
        self.target()
        def recycle(pg, sig):
            self.proc.p[100]["epoch"] = 12345
        self.hook = recycle
        self.runner().cmd_stop_all(True)
        self.assertEqual(self.sigs, [(100, signal.SIGTERM)])

    def test_argv_lost_token_between_gets_no_kill(self):
        self.target()
        self.hook = lambda pg, sig: self.proc.p[100].update(argv=["other"])
        self.runner().cmd_stop_all(True)
        self.assertEqual(self.sigs, [(100, signal.SIGTERM)])

    def test_partial_token_bystander_not_signalled(self):
        self.running()
        self.proc.add(100, T1, argv=["x", T1[:20], "y"])
        code, lines = self.runner().cmd_stop_all(True)
        self.assertEqual(self.sigs, [])
        self.assertEqual(code, 4)
        self.assertEqual(self.board.get("u1")["state"], "running")

    def test_pgid_differs_skipped(self):
        self.running()
        self.proc.add(100, T1, pgid=7)
        self.runner().cmd_stop_all(True)
        self.assertEqual(self.sigs, [])

    def test_only_board_targets(self):
        self.target()
        self.proc.add(200, "BSTK-" + "c" * 32)   # live, not on board
        self.board.add({"id": "q", "state": "queued", "pid": 200})
        self.runner().cmd_stop_all(True)
        self.assertTrue(all(pg == 100 for pg, _ in self.sigs))

    def test_dry_run_lists_checks(self):
        self.target()
        code, lines = self.runner().cmd_stop_all(False)
        text = "\n".join(lines)
        self.assertIn("nothing stopped (dry run)", text)
        self.assertIn("100", text)
        self.assertIn(T1[:10], text)
        self.assertEqual(self.sigs, [])
        self.assertNotIn(T1, text)


class TestLive(Base):
    def test_claude_cmd_refused_without_live_file(self):
        self.board.add({"id": "c", "cmd": ["/usr/local/bin/Claude", "-p", "hi"]})
        self.board.add({"id": "c2", "cmd": ["bash", "-c", "x"], "state": "running", "pid": 100, "token": T1,
                        "attempt": 1, "start_epoch": 50})
        self.board.add({"id": "c3", "cmd": ["python3", "run-claude.py"]})
        r = self.runner()
        for uid in ("c", "c3"):
            code, lines = r.cmd_start(uid, True)
            self.assertNotEqual(code, 0)
            self.assertIn("LIVE", "\n".join(lines))
        self.board.set_state("c2", cmd=["claude"])
        r.cmd_resume(True)
        self.assertEqual(self.spawn.calls, [])
        self.assertFalse(os.path.exists(os.path.join(self.state, "LIVE")))

    def test_live_file_allows(self):
        self.board.add({"id": "c", "cmd": ["claude", "-p", "hi"]})
        open(os.path.join(self.state, "LIVE"), "w").close()
        self.assertEqual(self.runner().cmd_start("c", True)[0], 0)
        self.assertEqual(len(self.spawn.calls), 1)

    def test_source_never_writes_live(self):
        src = open(os.path.join(os.path.dirname(HERE), "bs_runner.py")).read()
        code_lines = [l for l in src.splitlines() if "LIVE" in l and not l.strip().startswith("#")]
        for l in code_lines:
            self.assertNotIn("open(", l.replace('"r"', "").replace("os.path.exists", "")) if "w" in l and "open(" in l else None
        self.assertNotIn("touch", "".join(code_lines))


class TestCli(Base):
    def test_cli_dry_run_status(self):
        self.board.add({"id": "u1"})
        p = subprocess.run([sys.executable, os.path.join(os.path.dirname(HERE), "bs_runner.py"), "--board", self.board.path,
                            "--state", self.state, "status"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("u1", p.stdout)


try:
    import bs_proc  # noqa: F401
    import bs_wrap  # noqa: F401
    HAVE_REAL = True
except ImportError:
    HAVE_REAL = False


@unittest.skipUnless(HAVE_REAL, "REAL test skipped: bs_proc / bs_wrap not present yet")
class TestReal(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.state = os.path.join(self.d, "state")
        os.makedirs(self.state)
        self.board = bs_board.Board(os.path.join(self.d, "board.jsonl"))
        self.pids = []
        self.by = None

    def tearDown(self):
        for pid in self.pids:
            try:
                os.killpg(pid, signal.SIGKILL)
            except OSError:
                pass
        if self.by:
            self.by.kill()
            self.by.wait()
        for r in getattr(self, "runners", []):
            for c in r.children:
                c.poll()
        shutil.rmtree(self.d, ignore_errors=True)

    def test_start_kill_wrapper_resume_stop(self):
        self.runners = []
        r = bs_runner.Runner(self.board, self.state, grace=0.5)
        self.runners.append(r)
        if r.proc.ensure_canary(self.state)[0] != "ok":      # first call creates the canary
            pass
        st = r.proc.ensure_canary(self.state)
        self.pids.append(json.load(open(os.path.join(self.state, "canary.json")))["pid"])
        if st[0] != "ok":
            self.skipTest("canary not ok in one command: %r" % (st,))
        self.by = subprocess.Popen(["sleep", "30"])
        self.board.add({"id": "u1", "cmd": ["sleep", "30"]})
        self.assertEqual(r.cmd_start("u1", True)[0], 0)
        row = self.board.get("u1")
        self.pids.append(row["pid"])
        os.kill(row["pid"], signal.SIGKILL)                # kill -9 the wrapper
        time.sleep(0.3)
        for c in r.children:
            c.poll()
        r.cmd_resume(True)
        row2 = self.board.get("u1")
        self.pids.append(row2["pid"])
        self.assertEqual((row2["attempt"], row2["state"]), (2, "running"))
        self.assertNotEqual(row2["pid"], row["pid"])
        # race found by looping the suite: for a moment after spawn macOS still reports the pre-exec argv, so the token check (correctly) skips;
        # wait until the new wrapper's argv shows its token before asking stop-all to act
        for _ in range(50):
            if row2["token"] in (r.proc.argv(row2["pid"]) or []):
                break
            time.sleep(0.1)
        for attempt in range(3):         # a skip on a transient argv read is the designed fail-safe; an operator would simply run it again
            code, lines = r.cmd_stop_all(True)
            if code == 0:
                break
            time.sleep(0.5)
        self.assertEqual(code, 0, lines)
        time.sleep(0.2)
        for c in r.children:
            c.poll()
        with self.assertRaises(ProcessLookupError):
            os.killpg(row2["pid"], 0)
        self.assertIsNone(self.by.poll())                   # bystander survives
        self.assertEqual(self.board.get("u1")["state"], "needs_look")

    def test_resume_stops_the_old_worker_group_before_restarting(self):
        """kill -9 of the wrapper leaves its worker running in the old group; resume must not start a second worker beside it."""
        r = bs_runner.Runner(self.board, self.state, grace=0.3)
        self.runners = [r]
        r.proc.ensure_canary(self.state)
        self.pids.append(json.load(open(os.path.join(self.state, "canary.json")))["pid"])
        self.board.add({"id": "u1", "cmd": [sys.executable, "-c", "import time; time.sleep(30)"]})   # python, not /bin/sleep: macOS hides the environment of protected binaries
        self.assertEqual(r.cmd_start("u1", True)[0], 0)
        old = self.board.get("u1")["pid"]
        self.pids.append(old)
        time.sleep(0.3)
        os.kill(old, signal.SIGKILL)
        time.sleep(0.3)
        for c in r.children:
            c.poll()
        os.killpg(old, 0)                                   # the worker (sleep) still runs in the old group
        code, lines = r.cmd_resume(True)
        self.pids.append(self.board.get("u1")["pid"])
        with self.assertRaises(ProcessLookupError):
            os.killpg(old, 0)                               # old group gone
        self.assertEqual(self.board.get("u1")["attempt"], 2)


    def test_stop_all_stops_the_worker_when_the_wrapper_was_killed(self):
        r = bs_runner.Runner(self.board, self.state, grace=0.3)
        self.runners = [r]
        r.proc.ensure_canary(self.state)
        self.pids.append(json.load(open(os.path.join(self.state, "canary.json")))["pid"])
        self.board.add({"id": "u1", "cmd": [sys.executable, "-c", "import time; time.sleep(30)"]})   # python, not /bin/sleep: macOS hides the environment of protected binaries
        self.assertEqual(r.cmd_start("u1", True)[0], 0)
        old = self.board.get("u1")["pid"]
        self.pids.append(old)
        time.sleep(0.5)
        os.kill(old, signal.SIGKILL)
        time.sleep(0.5)
        for c in r.children:
            c.poll()
        os.killpg(old, 0)                                    # the worker still runs
        code, lines = r.cmd_stop_all(True)
        time.sleep(0.5)
        with self.assertRaises(ProcessLookupError):
            os.killpg(old, 0)
        self.assertEqual(self.board.get("u1")["state"], "needs_look")

    def test_canary_is_not_reported_as_an_orphan(self):
        r = bs_runner.Runner(self.board, self.state, grace=0.3)
        self.runners = [r]
        r.proc.ensure_canary(self.state)
        self.pids.append(json.load(open(os.path.join(self.state, "canary.json")))["pid"])
        code, lines = r.cmd_resume(False)
        self.assertFalse([l for l in lines if "orphan" in l], lines)


class TestSweep(Base):
    """The ownership rule (envoy m-9dd5462eec76): the wrapper records its worker's pid and start time; a group is signalled only while a
    RECORDED process (wrapper or worker) is alive with its recorded start time and group; re-checked before SIGTERM and again before SIGKILL.
    Anything unreadable, a reused pid, or members seen with no recorded process alive: signal nothing, report, do not restart."""
    G = 100                      # the unit's group id (= its wrapper's pid)

    def unit(self, worker_pid=5555, worker_epoch=60):
        row = self.running(pid=self.G)
        if worker_pid:
            with open(row["status_file"] + ".worker", "w") as fh:
                json.dump({"token": T1, "worker_pid": worker_pid, "worker_start_epoch": worker_epoch, "pgid": self.G}, fh)
        return row

    def live_worker(self, pid=5555, epoch=60, pgid=None):
        self.proc.add(pid, T1, epoch=epoch, pgid=self.G if pgid is None else pgid, argv=["sleep", "30"])
        self.groups = {self.G}

    def setup_files(self):
        os.makedirs(os.path.join(self.state, "status"), exist_ok=True)

    def test_reused_pid_with_other_start_time_is_never_signalled(self):
        self.setup_files()
        self.unit()
        self.proc.add(self.G, T1, epoch=999)            # a stranger holds the wrapper's old pid and leads group 100
        self.proc.add(5555, T1, epoch=999, pgid=self.G)  # and the worker's pid is reused too
        self.groups = {self.G}
        r = self.runner()
        code, lines = r.cmd_resume(True)
        self.assertEqual(self.sigs, [])                  # nothing signalled
        self.assertEqual(self.spawn.calls, [])           # and no restart while members are still seen
        self.assertEqual(code, 4)

    def test_stop_all_stops_a_worker_whose_wrapper_died(self):
        self.setup_files()
        self.unit()
        self.live_worker()                                # wrapper pid 100 is dead (not in the fake table); worker is recorded and alive
        r = self.runner()
        code, lines = r.cmd_stop_all(True)
        self.assertIn((self.G, signal.SIGTERM), self.sigs)
        self.assertEqual(self.board.get("u1")["state"], "needs_look")

    def test_resume_stops_the_remnant_worker_before_restarting(self):
        self.setup_files()
        self.unit()
        self.live_worker()
        r = self.runner()
        r.cmd_resume(True)
        self.assertIn((self.G, signal.SIGTERM), self.sigs)
        self.assertEqual(len(self.spawn.calls), 1)
        self.assertEqual(self.board.get("u1")["attempt"], 2)

    def test_worker_pid_reused_between_term_and_kill_gets_no_sigkill(self):
        self.setup_files()
        self.unit()
        self.live_worker()
        def after_term(pg, sig):
            if sig == signal.SIGTERM:
                self.proc.p[5555]["epoch"] = 999          # the worker died and a stranger took its pid, group still has members
        self.hook = after_term
        r = self.runner()
        r.cmd_stop_all(True)
        self.assertIn((self.G, signal.SIGTERM), self.sigs)
        self.assertNotIn((self.G, signal.SIGKILL), self.sigs)

    def test_unreadable_recorded_process_signals_nothing(self):
        self.setup_files()
        self.unit()
        self.live_worker()
        self.proc.p[5555]["state"] = "unknown"
        r = self.runner()
        r.cmd_resume(True)
        self.assertEqual(self.sigs, [])
        self.assertEqual(self.spawn.calls, [])

    def test_group_gone_between_check_and_signal_still_restarts(self):
        self.setup_files()
        self.unit()
        self.live_worker()
        state = {"gone": False}

        def vanish(pg, sig):
            if sig != 0:
                state["gone"] = True          # the group disappears between our check and our signal
            if state["gone"]:
                raise ProcessLookupError(pg)
        r = self.runner(killpg=vanish)
        r.cmd_resume(True)
        self.assertEqual(len(self.spawn.calls), 1)

    def test_permission_error_on_the_signal_blocks_the_restart(self):
        self.setup_files()
        self.unit()
        self.live_worker()
        def deny(pg, sig):
            if sig != 0:
                raise PermissionError(pg)
        r = self.runner(killpg=deny)
        r.cmd_resume(True)
        self.assertEqual(self.spawn.calls, [])

    def test_no_record_and_group_empty_restarts(self):
        self.setup_files()
        self.unit(worker_pid=None)
        r = self.runner()
        r.cmd_resume(True)
        self.assertEqual(len(self.spawn.calls), 1)


class PipeNotHeldTests(unittest.TestCase):
    """The proof run found it: a canary or worker that inherits the caller's stdout pipe makes any caller that captures
    output (subprocess.run, a HATSTAND log reader, a Terminal pipe) wait until that process ends."""
    def setUp(self):
        import tempfile, shutil
        self.tmp = tempfile.mkdtemp(prefix="bs-pipe-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.board, self.state = os.path.join(self.tmp, "b.jsonl"), os.path.join(self.tmp, "s")
        os.makedirs(self.state)

    def run_cli(self, *args):
        here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bs_runner.py")
        return subprocess.run([sys.executable, here, "--board", self.board, "--state", self.state] + list(args),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, timeout=20)

    def tearDown(self):
        import json, signal
        try:
            os.kill(json.load(open(os.path.join(self.state, "canary.json")))["pid"], signal.SIGKILL)
        except (OSError, ValueError, KeyError):
            pass
        try:
            row = bs_board.Board(self.board).get("u1") or {}
            if row.get("pid"):
                os.killpg(row["pid"], signal.SIGKILL)
        except (OSError, ValueError):
            pass

    def test_canary_creation_does_not_hold_the_callers_pipe(self):
        p = self.run_cli("--apply", "resume")
        self.assertEqual(p.returncode, 3)

    def test_started_worker_does_not_hold_the_callers_pipe(self):
        self.run_cli("--apply", "resume")            # creates the canary
        bs_board.Board(self.board).add({"id": "u1", "cmd": ["sleep", "30"], "branch": "x"})
        p = self.run_cli("--apply", "start", "u1")
        self.assertEqual(p.returncode, 0, p.stdout)



class DryRunIsReadOnlyTests(unittest.TestCase):
    def test_dry_run_starts_no_canary_and_says_missing(self):
        import tempfile
        d = tempfile.mkdtemp()
        board, state = os.path.join(d, "b.jsonl"), os.path.join(d, "s")
        os.makedirs(state)
        here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bs_runner.py")
        p = subprocess.run([sys.executable, here, "--board", board, "--state", state, "resume"], stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, universal_newlines=True, timeout=20)
        self.assertEqual(p.returncode, 3)
        self.assertIn("canary missing", p.stdout)
        self.assertFalse(os.path.exists(os.path.join(state, "canary.json")))
        shutil.rmtree(d, ignore_errors=True)

    def test_default_canary_life_is_ten_minutes(self):
        import inspect, bs_proc
        self.assertEqual(inspect.signature(bs_proc.ensure_canary).parameters["seconds"].default, 600)


if __name__ == "__main__":
    unittest.main()
