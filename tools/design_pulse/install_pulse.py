#!/usr/bin/env python3
"""install_pulse: adds the weekly `design-pulse` job (Mondays 03:15) to HATSTAND, or removes it. The OPERATOR runs --apply.
Usage: install_pulse.py [--remove] [--apply] [--ignore JOB]   (without --apply: dry run)
Writes schedule.json and schedule_extra.json (first backups kept), then restarts HATSTAND, refusing while a job runs or is due.
Interface: main(argv, sched, extra, log_dir, restart, now) -> exit code. Depends on: build_support install_proof2 and install_resume (file
helpers, restart gate, restart), stdlib."""
import datetime as dt, os, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "build_support"))
import install_proof2 as P  # noqa: E402
import install_resume as R  # noqa: E402

JOB = {"name": "design-pulse",
       "args": ["/usr/bin/python3", "-I", "-B", "/path/to/hatstand/tools/design_pulse/design_pulse.py"],
       "env": {"PATH": "/usr/bin:/bin"}, "run_at_load": False, "weekly": [1, 3, 15], "nice": 10}


def main(argv, sched=P.SCHED, extra=R.EXTRA, log_dir=P.LOG_DIR, restart=R._restart, now=None):
    parsed = R._args(argv)
    if parsed is None:
        print("usage: install_pulse.py [--remove] [--apply] [--ignore JOB]"); return 2
    apply, remove, ignore = parsed
    changes = []
    for path in (sched, extra):
        data = P._load(path)
        want = [] if remove else [JOB]
        if [j for j in data["jobs"] if j.get("name") == JOB["name"]] != want:
            data["jobs"] = [j for j in data["jobs"] if j.get("name") != JOB["name"]] + want
            changes.append((path, data))
    if not changes:
        print("nothing to do"); return 0
    why = P.restart_blockers(log_dir, P._load(sched)["jobs"], now or dt.datetime.now(), ignore)
    verb = "remove design-pulse from" if remove else "add design-pulse (Mondays 03:15) to"
    if not apply:
        for path, _d in changes:
            print("would %s %s" % (verb, path))
        print("would then restart HATSTAND. restart check: " + ("OK" if not why else "WOULD REFUSE: " + "; ".join(why)))
        print("DRY RUN: nothing written, nothing restarted."); return 0
    if why:
        print("REFUSED (nothing changed): " + "; ".join(why)); return 1
    for path, data in changes:
        if not os.path.exists(path + ".pre-design-pulse"):
            shutil.copyfile(path, path + ".pre-design-pulse")
        P._save(path, data)
        print("done: %s %s" % (verb, path))
    return restart()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
