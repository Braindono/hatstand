#!/usr/bin/env python3
"""install_resume: puts the permanent dry-run job `bs-resume` into HATSTAND (D-2edb7), or takes it out. The OPERATOR runs --apply.
Usage: python3 install_resume.py                    dry run: prints what would change and whether a restart is safe now
       python3 install_resume.py --apply            backs up, adds the job to schedule.json AND schedule_extra.json (so a HATSTAND reinstall
                                                    keeps it), restarts HATSTAND. Run twice: the second says it is already installed.
       python3 install_resume.py --remove           dry run of the removal
       python3 install_resume.py --remove --apply   takes it out of both files and restarts HATSTAND
       --ignore JOB                                 (repeatable) do not let JOB block the restart; only after looking at why it does
The job is drafts/hatstand_entry_bs_resume.json: every 600 s, bs_resume_dry.py, no arguments. The draft must equal JOB below exactly, else it is refused. --remove --apply also stops the runner's canary. The first backup of each file is never overwritten.
Interface: entry(), check(job), main(argv, sched, extra, log_dir, restart, now, stop_canary) -> exit code. Depends on: install_proof2 (file load
and save, restart gate), bs_proc.stop_canary, bs_resume_dry.STATE, launchctl, stdlib."""
import datetime as dt
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import bs_proc  # noqa: E402
import bs_resume_dry  # noqa: E402
import install_proof2 as P  # noqa: E402

DRAFT = os.path.join(HERE, "drafts", "hatstand_entry_bs_resume.json")
EXTRA = os.path.join(os.path.dirname(P.SCHED), "schedule_extra.json")
NAME = "bs-resume"
BACKUP = ".pre-bs-resume"
JOB = {"name": NAME,
       "args": ["/usr/bin/python3", "-I", "-B", "/path/to/hatstand/tools/build_support/bs_resume_dry.py"],
       "env": {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}, "run_at_load": False, "every": 600, "nice": 10}


def check(job):
    if json.dumps(job, sort_keys=True) != json.dumps(JOB, sort_keys=True):      # as text, so 0 does not pass for false
        raise SystemExit("REFUSED: the job in %s is not the dry-run bs-resume job" % DRAFT)
    return job


def entry():
    return check(P._load(DRAFT))


def _restart():
    r = subprocess.run(["launchctl", "kickstart", "-k", "gui/%d/com.harness.hatstand" % os.getuid()],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    print("restart HATSTAND: exit %d %s" % (r.returncode, r.stdout.strip()[:100]))
    return r.returncode


def _args(argv):
    """-> (apply, remove, ignored jobs) or None for anything unknown."""
    apply, remove, ignore, i = False, False, [], 0
    while i < len(argv):
        if argv[i] == "--apply":
            apply = True
        elif argv[i] == "--remove":
            remove = True
        elif argv[i] == "--ignore" and i + 1 < len(argv):
            ignore.append(argv[i + 1]); i += 1
        else:
            return None
        i += 1
    return apply, remove, tuple(ignore)


def main(argv, sched=P.SCHED, extra=EXTRA, log_dir=P.LOG_DIR, restart=_restart, now=None, stop_canary=bs_proc.stop_canary):
    parsed = _args(argv)
    if parsed is None:
        print("usage: install_resume.py [--remove] [--apply] [--ignore JOB]"); return 2
    apply, remove, ignore = parsed
    now = now or dt.datetime.now().replace(second=0, microsecond=0)
    job = entry()
    changes = []                                       # (path, new data)
    for path in (sched, extra):
        data = P._load(path)
        mine = [j for j in data["jobs"] if j.get("name") == NAME]
        want = [] if remove else [job]
        if mine != want:
            data["jobs"] = [j for j in data["jobs"] if j.get("name") != NAME] + want
            changes.append((path, data))
    if not changes:
        print("nothing to do: bs-resume is %s" % ("not installed" if remove else "already installed")); return 0
    why = P.restart_blockers(log_dir, P._load(sched)["jobs"], now, ignore)
    verb = "remove bs-resume from" if remove else "add bs-resume (every %d s, dry run only) to" % job["every"]
    if not apply:
        for path, _data in changes:
            print("would %s %s (backup %s)" % (verb, path, path + BACKUP))
        if not remove:
            print("it would run: %s" % " ".join(job["args"]))
        if remove:
            print("would then stop the runner's canary (the helper process that only sleeps)")
        print("would then restart HATSTAND (launchctl kickstart -k): it reads the schedule only at its start")
        print("restart check: " + ("OK to restart now" if not why else "WOULD REFUSE: " + "; ".join(why)))
        print("DRY RUN: nothing written, nothing restarted.")
        return 0
    if why:
        print("REFUSED (nothing changed, nothing restarted): " + "; ".join(why))
        print("Run it again in a few minutes. A stale log of a killed job: look at it, then add --ignore <job>.")
        return 1
    for path, data in changes:
        if not os.path.exists(path + BACKUP):
            shutil.copyfile(path, path + BACKUP)
        P._save(path, data)
        print("done: %s %s (backup %s)" % (verb, path, path + BACKUP))
    code = restart()
    if code:
        print("The files are changed but HATSTAND did not restart; restart it or log out and in for the change to take effect.")
    elif remove:                       # only after the restart: a still-loaded job would start a new canary
        print(stop_canary(bs_resume_dry.STATE))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
