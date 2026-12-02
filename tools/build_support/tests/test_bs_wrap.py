"""Tests for bs_wrap (exit-status wrapper). Depends on bs_wrap, bs_proc; stdlib only."""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import bs_proc  # noqa: E402
import bs_wrap  # noqa: E402

WRAP = os.path.join(HERE, "bs_wrap.py")


def _load(path):
    with open(path) as f:
        return json.load(f)


class RunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.status = os.path.join(self.tmp.name, "s.json")
        self.token = bs_proc.new_token()

    def tearDown(self):
        self.tmp.cleanup()

    def _read(self):
        return _load(self.status)

    def test_exit_zero(self):
        rc = bs_wrap.run(self.token, self.status, [sys.executable, "-c", "pass"])
        self.assertEqual(rc, 0)
        d = self._read()
        self.assertEqual((d["token"], d["exit"]), (self.token, 0))
        self.assertIn("ended", d)

    def test_exit_three(self):
        rc = bs_wrap.run(self.token, self.status, [sys.executable, "-c", "import sys; sys.exit(3)"])
        self.assertEqual(rc, 3)
        self.assertEqual(self._read()["exit"], 3)

    def test_missing_command_127(self):
        rc = bs_wrap.run(self.token, self.status, ["/no/such/cmd-xyz"])
        self.assertEqual(rc, 127)
        d = self._read()
        self.assertEqual(d["exit"], 127)
        self.assertIn("error", d)

    def test_injected_popen_failure(self):
        def bad(*a, **k):
            raise OSError("boom")
        self.assertEqual(bs_wrap.run(self.token, self.status, ["x"], _popen=bad), 127)
        self.assertIn("boom", self._read()["error"])

    def test_no_temp_left(self):
        bs_wrap.run(self.token, self.status, [sys.executable, "-c", "pass"])
        self.assertEqual(sorted(os.listdir(self.tmp.name)), ["s.json", "s.json.worker"])   # the status file and the worker record, no temp files


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.status = os.path.join(self.tmp.name, "s.json")
        self.token = bs_proc.new_token()
        self.p = None

    def tearDown(self):
        if self.p and self.p.poll() is None:
            self.p.kill()
            self.p.wait()
        self.tmp.cleanup()

    def test_bad_token_exit_2(self):
        r = subprocess.run([sys.executable, WRAP, "nope", self.status, "--", "true"])
        self.assertEqual(r.returncode, 2)
        self.assertFalse(os.path.exists(self.status))

    def test_cli_passthrough(self):
        r = subprocess.run([sys.executable, WRAP, self.token, self.status, "--",
                            sys.executable, "-c", "import sys; sys.exit(3)"])
        self.assertEqual(r.returncode, 3)
        self.assertEqual(_load(self.status)["exit"], 3)

    def test_term_forwarding(self):
        self.p = subprocess.Popen([sys.executable, WRAP, self.token, self.status, "--",
                                   sys.executable, "-c", "import time; time.sleep(60)"])
        time.sleep(1.0)
        self.p.send_signal(signal.SIGTERM)
        rc = self.p.wait(timeout=20)
        self.assertIn(rc, (143, -15))
        d = _load(self.status)
        self.assertTrue(d["exit"] < 0 or d["exit"] == 143, d)
        self.assertEqual(d["token"], self.token)


class WorkerRecordTests(unittest.TestCase):
    def test_wrapper_records_worker_pid_start_and_group(self):
        import tempfile, json, os
        d = tempfile.mkdtemp()
        sf = os.path.join(d, "s.json")
        bs_wrap.run("BSTK-" + "b" * 32, sf, [sys.executable, "-c", "pass"])
        rec = json.load(open(sf + ".worker"))
        self.assertIsInstance(rec["worker_pid"], int)
        self.assertIn("worker_start_epoch", rec)
        self.assertEqual(rec["pgid"], os.getpgid(0))


if __name__ == "__main__":
    unittest.main()
