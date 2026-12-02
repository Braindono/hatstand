"""Tests for bs_proc (process inspection). Depends on bs_proc; stdlib only."""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bs_proc  # noqa: E402


def _raiser(exc):
    def k(pid, sig):
        raise exc
    return k


def _load(path):
    with open(path) as f:
        return json.load(f)


class PidStateTests(unittest.TestCase):
    def test_alive(self):
        self.assertEqual(bs_proc.pid_state(1, _kill=lambda p, s: None), "alive")

    def test_dead_on_esrch(self):
        self.assertEqual(bs_proc.pid_state(1, _kill=_raiser(ProcessLookupError())), "dead")

    def test_unknown_on_eperm(self):
        self.assertEqual(bs_proc.pid_state(1, _kill=_raiser(PermissionError())), "unknown")

    def test_unknown_on_other_oserror(self):
        self.assertEqual(bs_proc.pid_state(1, _kill=_raiser(OSError(5, "io"))), "unknown")

    def test_real_self_alive(self):
        self.assertEqual(bs_proc.pid_state(os.getpid()), "alive")


class TokenTests(unittest.TestCase):
    def test_new_token_shape(self):
        t = bs_proc.new_token()
        self.assertTrue(bs_proc.TOKEN_RE.match(t))
        self.assertEqual(len(t), 37)
        self.assertNotEqual(t, bs_proc.new_token())

    def test_bad_tokens(self):
        for bad in ("BSTK-xyz", "bstk-" + "0" * 32, "BSTK-" + "0" * 31, "BSTK-" + "A" * 32, "BSTK-" + "0" * 32 + "\n"):
            self.assertFalse(bs_proc.TOKEN_RE.match(bad), bad)


class RealChildTests(unittest.TestCase):
    def setUp(self):
        self.token = bs_proc.new_token()
        self.child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)", self.token],
            start_new_session=True)
        time.sleep(0.3)

    def tearDown(self):
        self.child.kill()
        self.child.wait()

    def test_start_epoch_recent(self):
        e = bs_proc.start_epoch(self.child.pid)
        self.assertIsInstance(e, int)
        self.assertLess(abs(e - time.time()), 30)

    def test_start_epoch_missing_none(self):
        self.assertIsNone(bs_proc.start_epoch(99999999))

    def test_start_epoch_pid1_none_or_int(self):
        r = bs_proc.start_epoch(1)
        self.assertTrue(r is None or isinstance(r, int))

    def test_argv_of_child(self):
        a = bs_proc.argv(self.child.pid)
        self.assertIsNotNone(a)
        self.assertEqual(a[-1], self.token)
        self.assertEqual(a[-2], "import time; time.sleep(60)")

    def test_argv_missing_none(self):
        self.assertIsNone(bs_proc.argv(99999999))

    def test_pgid_is_pid_for_new_session(self):
        self.assertEqual(bs_proc.pgid(self.child.pid), self.child.pid)
        self.assertIsNone(bs_proc.pgid(99999999))

    def test_list_pids_contains_child(self):
        pids = bs_proc.list_pids()
        self.assertIsNotNone(pids)
        self.assertIn(self.child.pid, pids)
        self.assertIn(os.getpid(), pids)

    def test_find_token_real(self):
        self.assertEqual(bs_proc.find_token(self.token), [self.child.pid])

    def test_find_token_absent(self):
        self.assertEqual(bs_proc.find_token(bs_proc.new_token()), [])

    def test_find_orphans_real(self):
        got = bs_proc.find_orphans(set())
        self.assertIn((self.child.pid, self.token), got)
        self.assertNotIn((self.child.pid, self.token), bs_proc.find_orphans({self.token}))


class FindFakeTests(unittest.TestCase):
    def test_find_token_unreadable_table(self):
        self.assertIsNone(bs_proc.find_token("BSTK-" + "0" * 32, _list=lambda: None))

    def test_find_token_equal_element_only(self):
        t = "BSTK-" + "a" * 32
        argvs = {10: ["x", t], 11: ["x", t + "z"], 12: ["x " + t], 13: None}
        got = bs_proc.find_token(t, _list=lambda: [10, 11, 12, 13], _argv=lambda p: argvs[p])
        self.assertEqual(got, [10])

    def test_find_orphans_fake(self):
        t1, t2 = "BSTK-" + "1" * 32, "BSTK-" + "2" * 32
        argvs = {10: ["a", t1], 11: ["a", t2], 12: ["a", "other"], 13: None}
        got = bs_proc.find_orphans({t1}, _list=lambda: [10, 11, 12, 13], _argv=lambda p: argvs[p])
        self.assertEqual(got, [(11, t2)])

    def test_find_orphans_unreadable_table(self):
        self.assertIsNone(bs_proc.find_orphans(set(), _list=lambda: None))


class CanaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.spawned = []

    def tearDown(self):
        for p in self.spawned:
            p.kill()
            p.wait()
        self.tmp.cleanup()

    def _write(self, pid, epoch, token):
        with open(os.path.join(self.dir, "canary.json"), "w") as f:
            json.dump({"pid": pid, "start_epoch": epoch, "token": token}, f)

    def test_real_created_then_ok(self):
        def spawn(*a, **k):
            p = subprocess.Popen(*a, **k)
            self.spawned.append(p)
            return p
        st, detail = bs_proc.ensure_canary(self.dir, spawn=spawn)
        self.assertEqual(st, "created", detail)
        data = _load(os.path.join(self.dir, "canary.json"))
        self.assertEqual(data["pid"], self.spawned[0].pid)
        self.assertTrue(bs_proc.TOKEN_RE.match(data["token"]))
        time.sleep(0.3)
        st2, detail2 = bs_proc.ensure_canary(self.dir, spawn=spawn)
        self.assertEqual(st2, "ok", detail2)
        self.assertEqual(len(self.spawned), 1)

    def test_old_canary_dead_creates(self):
        self._write(99999999, 1, "BSTK-" + "0" * 32)
        made = []

        class FakeP:
            pid = 4242
        st, _ = bs_proc.ensure_canary(self.dir, spawn=lambda *a, **k: (made.append((a, k)), FakeP())[1])
        self.assertEqual(st, "created")
        self.assertEqual(len(made), 1)
        self.assertTrue(made[0][1].get("start_new_session"))
        self.assertEqual(_load(os.path.join(self.dir, "canary.json"))["pid"], 4242)

    def test_blind_when_unknown(self):
        self._write(1, 5, "BSTK-" + "0" * 32)
        st, why = bs_proc.ensure_canary(self.dir, _kill=_raiser(PermissionError()))
        self.assertEqual(st, "blind")
        self.assertTrue(why)

    def test_blind_when_alive_but_unreadable_epoch(self):
        self._write(1, 5, "BSTK-" + "0" * 32)
        st, _ = bs_proc.ensure_canary(self.dir, _kill=lambda p, s: None,
                                      _start_epoch=lambda p: None, _argv=lambda p: ["x"])
        self.assertEqual(st, "blind")

    def test_blind_when_epoch_differs(self):
        t = "BSTK-" + "0" * 32
        self._write(1, 5, t)
        st, _ = bs_proc.ensure_canary(self.dir, _kill=lambda p, s: None,
                                      _start_epoch=lambda p: 6, _argv=lambda p: ["x", t])
        self.assertEqual(st, "blind")

    def test_blind_when_argv_lacks_token(self):
        t = "BSTK-" + "0" * 32
        self._write(1, 5, t)
        st, _ = bs_proc.ensure_canary(self.dir, _kill=lambda p, s: None,
                                      _start_epoch=lambda p: 5, _argv=lambda p: ["x"])
        self.assertEqual(st, "blind")

    def test_ok_with_fakes(self):
        t = "BSTK-" + "0" * 32
        self._write(1, 5, t)
        st, _ = bs_proc.ensure_canary(self.dir, _kill=lambda p, s: None,
                                      _start_epoch=lambda p: 5, _argv=lambda p: ["x", t])
        self.assertEqual(st, "ok")


class FindTokenUnknownTests(unittest.TestCase):
    """An unreadable argv of a process we own makes the scan unknown (not 'none found'); unreadable ones owned by others are skipped."""
    def test_own_unreadable_process_makes_it_unknown(self):
        r = bs_proc.find_token("BSTK-" + "c" * 32, _list=lambda: [10, 11], _argv=lambda p: None if p == 11 else ["x"], _uid=lambda p: os.getuid())
        self.assertIsNone(r)

    def test_other_users_unreadable_process_is_skipped(self):
        r = bs_proc.find_token("BSTK-" + "c" * 32, _list=lambda: [10, 11], _argv=lambda p: None if p == 11 else ["x"], _uid=lambda p: 0 if p == 11 else os.getuid())
        self.assertEqual(r, [])


if __name__ == "__main__":
    unittest.main()
