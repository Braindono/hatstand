#!/usr/bin/env python3
"""proof_terminal: ONE command he runs in a Terminal (outside the sandbox) to prove the build runner there. No model, no chat touched, no HATSTAND.
Depends on: bs_runner.py, bs_board.py, bs_proc.py, bs_wrap.py in this folder; stdlib. Works in a fresh temp folder and removes it.
Steps (each runner call is its own process): 1 canary: first run is refused, a later run sees the canary; 2 a throwaway unit (`sleep 60`) is started,
its wrapper killed with -9, `resume --apply` restarts it as attempt 2; 3 a bystander `sleep 61` survives `stop-all`, the unit's group is stopped.
Prints PASS or FAIL per step and exits 0 only if all pass. NOT proven here: HATSTAND, a worker outliving a HATSTAND job, any model session."""
import json, os, shutil, signal, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bs_board  # noqa: E402

results = []


def check(name, ok, detail=""):
    results.append(ok)
    print("%s  %s%s" % ("PASS" if ok else "FAIL", name, ("  (" + detail + ")") if detail else ""))


def runner(board, state, *args):
    p = subprocess.run([sys.executable, os.path.join(HERE, "bs_runner.py"), "--board", board, "--state", state, "--canary-seconds", "600"] + list(args),
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, timeout=120)
    return p.returncode, p.stdout


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def main():
    tmp = tempfile.mkdtemp(prefix="bs-proof-")
    board, state = os.path.join(tmp, "board.jsonl"), os.path.join(tmp, "state")
    os.makedirs(state)
    print("temp folder (deleted at the end; this exact path is the whole undo if the script is killed): %s" % tmp, flush=True)
    bystander = None
    try:
        rc0, out0 = runner(board, state, "resume")
        check("1a a dry run is read-only: refused with 'canary missing', nothing started", rc0 == 3 and "canary missing" in out0, "exit %s" % rc0)
        rc1, out1 = runner(board, state, "--apply", "resume")
        check("1b the first --apply run creates the canary and is refused (it cannot prove anything yet)", rc1 == 3 and "REFUSED" in out1, "exit %s" % rc1)
        rc2, out2 = runner(board, state, "--apply", "resume")
        check("1c a LATER run sees the earlier canary process", rc2 != 3, "exit %s: %s" % (rc2, out2.strip()[:80]))
        b = bs_board.Board(board)
        b.add({"id": "proof-1", "cmd": [sys.executable, "-c", "import time; time.sleep(60)"], "branch": "x", "repo": tmp})
        rc, out = runner(board, state, "--apply", "start", "proof-1")
        row = b.get("proof-1")
        check("2a start --apply runs the unit", rc == 0 and row.get("state") == "running" and row.get("pid"), out.strip()[:80])
        first_pid = row.get("pid")
        if first_pid:
            os.kill(first_pid, signal.SIGKILL)
            time.sleep(1.0)
        rc, out = runner(board, state, "--apply", "resume")
        row = b.get("proof-1")
        try:
            os.killpg(first_pid, 0)
            old_gone = False
        except ProcessLookupError:
            old_gone = True
        except (PermissionError, TypeError):
            old_gone = False
        check("2b after kill -9 of the wrapper, resume --apply restarts it as attempt 2 AND the old worker is gone (no double worker)",
              "orphan" not in out and row.get("attempt") == 2 and row.get("pid") and row.get("pid") != first_pid and alive(row["pid"]) and old_gone, out.strip()[:100])
        bystander = subprocess.Popen(["sleep", "61"], start_new_session=True)
        rc, out = runner(board, state, "stop-all")
        check("3a stop-all dry run lists the unit, not the bystander", "proof-1" in out and str(bystander.pid) not in out)
        unit_pid = row.get("pid")
        rc, out = runner(board, state, "--apply", "stop-all")
        time.sleep(0.5)
        row = b.get("proof-1")
        check("3b stop-all --apply stopped the unit", row.get("state") == "needs_look" and not alive(unit_pid), out.strip()[:100])
        check("3c the bystander is still running", bystander.poll() is None)
    finally:
        if bystander and bystander.poll() is None:
            bystander.kill()
            bystander.wait()
        try:                      # the runner's own checks (pid, start time, token) decide what is stopped; no raw kill here
            runner(board, state, "--apply", "stop-all")
            subprocess.run([sys.executable, os.path.join(HERE, "bs_runner.py"), "--board", board, "--state", state, "canary-stop"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)
    print("RESULT: %s" % ("ALL PASS" if all(results) else "FAILED"))
    print("Not proven here: HATSTAND, a worker outliving a HATSTAND job, any model session.")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
