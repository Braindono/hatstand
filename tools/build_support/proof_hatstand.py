#!/usr/bin/env python3
"""proof_hatstand: the SECOND proof, run by HATSTAND as two throwaway `once:` jobs (draft entries in drafts/hatstand_proof_once.json, NOT installed).
Depends on: bs_runner.py, bs_board.py, bs_proc.py in this folder; stdlib. No model, no chat touched.
phase1 (job 1): fresh folder, starts the canary and one throwaway unit (`sleep 900`, so it outlives phase 2) through the runner, then EXITS (the HATSTAND job ends).
phase2 (job 2, a few minutes later): the runner must (a) see the canary left by the earlier job, (b) see the unit still running = a worker
outlived its HATSTAND job, (c) stop-all it with --apply, (d) clean up. Prints PASS or FAIL lines to the job's log. Folder: Exchange/projects/harness-ops/build_board/proof/.
Proves: a HATSTAND-run runner sees earlier processes; a worker started in its own session outlives the job. Not proven: any model session, claude auth, PATH for claude."""
import json, os, shutil, signal, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bs_board  # noqa: E402
RESULT = "/path/to/Exchange/projects/harness-ops/build_board/PROOF2-RESULT.txt"
MARKER = "/path/to/Exchange/projects/harness-ops/build_board/PROOF2-PHASE1.txt"     # outside ROOT: phase 1 wipes ROOT
WORKER_SECONDS = 900                                                                              # must outlive phase 2 (about 6 minutes after phase 1)
import time as _time

ROOT = os.path.expanduser("~/work/Projects/Exchange/projects/harness-ops/build_board/proof")
BOARD, STATE = os.path.join(ROOT, "board.jsonl"), os.path.join(ROOT, "state")


def runner(*args):
    p = subprocess.run([sys.executable, os.path.join(HERE, "bs_runner.py"), "--board", BOARD, "--state", STATE, "--canary-seconds", "1800"] + list(args),
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, timeout=120)
    return p.returncode, p.stdout.strip()


def phase1_ran(marker=MARKER):
    """True when phase 1 left its "phase1 started <time>" line (a missing line means phase 1 never ran this time)."""
    try:
        with open(marker) as fh:
            return fh.read().startswith("phase1 started ")
    except OSError:
        return False


def resume_ok(rc, out):
    """Phase 2 step 2b: the runner must have run (exit 0, or 4 for an unknown unit it skipped), never refused (exit 3 or REFUSED text)."""
    return rc in (0, 4) and "REFUSED" not in out


def phase1():
    shutil.rmtree(ROOT, ignore_errors=True)
    os.makedirs(os.path.dirname(MARKER), exist_ok=True)
    with open(MARKER, "w") as fh:
        fh.write("phase1 started %s\n" % _time.strftime("%Y-%m-%dT%H:%M:%S"))
    os.makedirs(STATE)
    rc, out = runner("--apply", "resume")
    print("phase1 canary created (expected exit 3): exit %s: %s" % (rc, out[:100]))
    bs_board.Board(BOARD).add({"id": "proof-h", "cmd": [sys.executable, "-c", "import time; time.sleep(%d)" % WORKER_SECONDS], "branch": "x", "repo": ROOT})
    rc, out = runner("--apply", "start", "proof-h")
    print("phase1 unit started (expected exit 0): exit %s: %s" % (rc, out[:100]))
    print("phase1 done; this job now exits, the worker must keep running")
    return 0 if rc == 0 else 1


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def phase2():
    ok = []

    def check(name, good, detail=""):
        ok.append(good)
        print("%s  %s  %s" % ("PASS" if good else "FAIL", name, detail))
    if not phase1_ran():
        print("FAILED: phase 1 never ran (no %s); nothing was checked" % MARKER)
        _finish([False])
        return 1
    row = (bs_board.Board(BOARD).get("proof-h") or {})
    pid = row.get("pid")
    check("2a the worker outlived the HATSTAND job that started it", bool(pid) and alive(pid), "pid %s" % pid)
    rc, out = runner("--apply", "resume")
    check("2b this HATSTAND-run runner sees the canary left by the earlier job (exit 0 or 4, no REFUSED text)", resume_ok(rc, out), "exit %s" % rc)
    rc, out = runner("--apply", "stop-all")
    check("2c stop-all --apply stopped the unit", (bs_board.Board(BOARD).get("proof-h") or {}).get("state") == "needs_look" and not (pid and alive(pid)), out[:100])
    subprocess.run([sys.executable, os.path.join(HERE, "bs_runner.py"), "--board", BOARD, "--state", STATE, "canary-stop"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
    return _finish(ok)


def _finish(ok):
    """Verdict line, result file, self-removal of the entries; a FAIL keeps the proof folder and prints its path."""
    if all(ok):
        shutil.rmtree(ROOT, ignore_errors=True)
    else:
        print("proof folder kept for inspection: %s" % ROOT)
    verdict = "RESULT: %s" % ("ALL PASS" if all(ok) else "FAILED")
    print(verdict)
    try:                                                   # the entry removes itself (a spent once: job never runs again; this just tidies the file)
        import install_proof2
        print("removed %d bs-proof entries from schedule.json" % install_proof2.remove(install_proof2.SCHED))
    except Exception as e:                                 # never let tidying hide the verdict
        print("could not remove the entries (%s): run install_proof2.py --remove" % type(e).__name__)
    try:
        os.makedirs(os.path.dirname(RESULT), exist_ok=True)
        with open(RESULT, "w") as fh:
            fh.write("%s  %s\n" % (verdict, "; ".join("PASS" if g else "FAIL" for g in ok)))
    except OSError:
        pass
    return 0 if all(ok) else 1


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("phase1", "phase2"):
        sys.exit("usage: proof_hatstand.py phase1|phase2")
    sys.exit(phase1() if sys.argv[1] == "phase1" else phase2())
