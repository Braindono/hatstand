"""Tests for hatstand_lib.sh (wait_unloaded) with a fake launchctl. Run: python3 -m unittest discover tests"""
import os, subprocess, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, "..", "hatstand_lib.sh")


class Wait(unittest.TestCase):
    def _fake(self, d, still_loaded_times):
        cnt = os.path.join(d, "n")
        open(cnt, "w").write("0")
        p = os.path.join(d, "fake_launchctl")
        with open(p, "w") as f:
            f.write('#!/bin/sh\nn=$(cat "%s"); echo $((n+1)) > "%s"\n[ "$1" = print ] && [ "$n" -lt %d ] && exit 0\nexit 1\n' % (cnt, cnt, still_loaded_times))
        os.chmod(p, 0o755)
        return p, cnt

    def _run(self, d, fake, steps):
        env = dict(os.environ, LAUNCHCTL=fake, HATSTAND_WAIT_STEPS=str(steps), HATSTAND_WAIT_SLEEP="0.01")
        return subprocess.run(["bash", "-c", 'UID_=501; . "%s"; wait_unloaded com.harness.indexer' % LIB], env=env).returncode

    def test_waits_through_two_still_loaded_then_ok(self):          # the failing input from his Mac: bootout is async
        with tempfile.TemporaryDirectory() as d:
            fake, cnt = self._fake(d, 2)
            self.assertEqual(self._run(d, fake, 20), 0)
            self.assertEqual(int(open(cnt).read()), 3)                # polled 3 times: loaded, loaded, gone

    def test_gives_up_when_it_never_unloads(self):
        with tempfile.TemporaryDirectory() as d:
            fake, _ = self._fake(d, 10 ** 6)
            self.assertEqual(self._run(d, fake, 5), 1)

    def test_already_gone_returns_at_once(self):
        with tempfile.TemporaryDirectory() as d:
            fake, cnt = self._fake(d, 0)
            self.assertEqual(self._run(d, fake, 20), 0)
            self.assertEqual(int(open(cnt).read()), 1)


if __name__ == "__main__":
    unittest.main()
