#!/usr/bin/env python3
"""bs_resume_dry: the permanent HATSTAND job (D-2edb7). Runs `bs_runner.py resume` as a DRY RUN and appends one status line per run.
It restarts nothing, signals nothing and changes no board row; it takes no arguments, so nothing can add the live switch from the schedule.
The one thing it may start is the runner's canary (a process that only sleeps, 7 days): a dry run cannot create it, and without it every
run would be REFUSED. So the first run, and one run each time the canary has expired, report REFUSED; the run after that sees.
Interface: command() -> argv, summarize(code, text) -> str, trim(path, keep), main(argv, run, canary, status, now, log) -> the runner's exit
code (2 = arguments given). The status file and the job log are cut to their last 1,000 lines, in place.
Status file: Exchange/projects/harness-ops/build_board/RESUME-STATUS.txt (appended). Full output goes to Exchange/_logs/hatstand/bs-resume.log
through HATSTAND. Depends on: bs_runner.py (run as a child), bs_proc.ensure_canary, stdlib."""
import datetime as dt
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import bs_proc  # noqa: E402

BOARD_DIR = "/path/to/Exchange/projects/harness-ops/build_board"
BOARD = os.path.join(BOARD_DIR, "board.jsonl")
STATE = os.path.join(BOARD_DIR, "state")
STATUS = os.path.join(BOARD_DIR, "RESUME-STATUS.txt")
LOG = "/path/to/Exchange/_logs/hatstand/bs-resume.log"
KEEP = 1000
CANARY_SECONDS = 7 * 24 * 3600
TIMEOUT = 120


def command():
    return [sys.executable, "-I", "-B", os.path.join(HERE, "bs_runner.py"), "--board", BOARD, "--state", STATE, "resume"]


def summarize(code, text):
    lines = text.splitlines()
    counts = (("alive", sum(": alive (" in l for l in lines)), ("dead", sum(": DEAD (" in l for l in lines)),
              ("would_restart", sum("would restart" in l for l in lines)), ("unknown", sum(": UNKNOWN," in l for l in lines)),
              ("orphans", sum(l.startswith("orphan:") for l in lines)))
    out = "DRY-RUN exit=%d %s" % (code, " ".join("%s=%d" % c for c in counts))
    note = next((l for l in lines if l.startswith(("REFUSED", "paused", "Traceback"))), "")
    if code not in (0, 3, 4) and not note and lines:
        note = lines[-1]
    return out + (" | " + note[:200] if note else "")


def trim(path, keep=KEEP):
    """Cut a file to its last `keep` lines IN PLACE: HATSTAND holds the job log open, so a replaced file would lose its exit line."""
    try:
        with open(path, "rb+") as fh:
            lines = fh.readlines()
            if len(lines) > keep:
                fh.seek(0)
                fh.writelines(lines[-keep:])
                fh.truncate()
    except OSError:
        pass


def main(argv, run=subprocess.run, canary=None, status=STATUS, now=None, log=LOG):
    if argv:
        print("bs_resume_dry takes no arguments (it is a dry run only); got: %s" % " ".join(argv))
        return 2
    canary = canary or bs_proc.ensure_canary
    trim(log)
    stamp = (now or dt.datetime.now()).isoformat(timespec="seconds")
    try:
        r = run(command(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, timeout=TIMEOUT)
        code, text = r.returncode, r.stdout or ""
        line = summarize(code, text)
    except (OSError, subprocess.SubprocessError) as exc:
        code, text = 1, ""
        line = "DRY-RUN exit=1 runner did not run: %s" % str(exc)[:200]
    try:                                       # after the run, so this run's verdict is about an EARLIER canary
        state, _detail = canary(STATE, seconds=CANARY_SECONDS)
    except Exception as exc:                   # a canary fault must not hide the run's own result
        state = "error:%s" % str(exc)[:80]
    head, sep, note = line.partition(" | ")
    line = "%s %s canary=%s%s%s" % (stamp, head, state, sep, note)
    os.makedirs(os.path.dirname(status), exist_ok=True)
    with open(status, "a") as fh:
        fh.write(line + "\n")
    trim(status)
    if text:
        print(text.rstrip("\n"))
    print(line)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
