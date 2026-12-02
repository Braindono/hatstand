#!/usr/bin/env python3
"""install_proof2: puts the two one-time HATSTAND proof jobs (bs-proof-1, bs-proof-2) into schedule.json, and takes them out again. Depends on: stdlib.
Usage: python3 install_proof2.py                dry run: prints what would change and whether a restart is safe now; writes nothing, restarts nothing
       python3 install_proof2.py --apply        refuses if a restart is unsafe; else deletes the old result and phase-1 marker files, backs up schedule.json,
                                                adds the two `once:` jobs (about 3 and 9 minutes from now), restarts HATSTAND (launchctl kickstart -k, which sends
                                                SIGKILL to the launcher) because the runtime reads schedule.json only at its start
       python3 install_proof2.py --remove       takes both entries out by name (proof_hatstand.py phase2 also does this when it ends); no restart needed
       --ignore JOB                             (repeatable) do not let JOB's log or time block the restart; use only after looking at why it blocks
Unsafe restart = a HATSTAND job log whose last start has no exit after it, or a daily, weekly or once job due within 2 minutes.
Never adds bs-resume, any live switch, or any other job. A spent `once:` job never runs again even if it is left in the file.
Interface: running_jobs(log_dir), restart_blockers(log_dir, jobs, now, ignore), plan(path, now), apply(path, now, result_files), remove(path) -> count, main(argv)."""
import datetime as dt, json, os, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
RESULT = "/path/to/Exchange/projects/harness-ops/build_board/PROOF2-RESULT.txt"
MARKER = "/path/to/Exchange/projects/harness-ops/build_board/PROOF2-PHASE1.txt"
SCHED = "/path/to/hatstand/tools/hatstand/schedule.json"
LOG_DIR = "/path/to/Exchange/_logs/hatstand"
NAMES = ("bs-proof-1", "bs-proof-2")
OFFSETS = (3, 9)       # minutes from now: phase1 starts the worker, phase2 checks it after phase1's job has ended
WINDOW_MIN = 2         # refuse a restart within this many minutes of a calendar job's minute


def _jobs(now):
    out = []
    for name, ph, off in zip(NAMES, ("phase1", "phase2"), OFFSETS):
        at = (now + dt.timedelta(minutes=off)).strftime("%Y-%m-%dT%H:%M")
        out.append({"name": name, "args": ["/usr/bin/python3", "-I", "-B", os.path.join(HERE, "proof_hatstand.py"), ph],
                    "env": {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}, "run_at_load": False, "once": at, "nice": 10})
    return out


def _load(path):
    with open(path) as fh:
        return json.load(fh)


def _save(path, data):
    tmp = path + ".tmp.%d" % os.getpid()
    with open(tmp, "w") as fh:
        json.dump(data, fh, indent=1)
    os.replace(tmp, path)


def running_jobs(log_dir):
    """HATSTAND job logs whose last "--- <job> start <time>" has no "exit" or "cannot start" line after it -> [(job, start time)]. A killed job never writes its
    exit, so an old stale log shows up here too: name it with --ignore only after looking."""
    busy = []
    for f in sorted(os.listdir(log_dir)) if os.path.isdir(log_dir) else []:
        if not f.endswith(".log"):
            continue
        last = None
        try:
            with open(os.path.join(log_dir, f), errors="replace") as fh:
                for line in fh:
                    if line.startswith("--- ") and " start " in line:
                        name, _, when = line[4:].rstrip("\n").partition(" start ")
                        if name and " " not in name and not when.startswith("failed"):
                            last = (name, when)
                    elif last and (line.startswith("--- %s exit " % last[0]) or line.startswith("--- %s cannot start" % last[0])):
                        last = None
        except OSError:
            continue
        if last:
            busy.append(last)
    return busy


def _near(job, now):
    """True when a daily, weekly or once job's minute is within WINDOW_MIN of now (before or after, also across midnight)."""
    cand = []
    if "daily" in job:
        cand.append(dt.datetime.combine(now.date(), dt.time(int(job["daily"][0]), int(job["daily"][1]))))
    if "weekly" in job and len(job["weekly"]) == 3:
        cand.append(dt.datetime.combine(now.date(), dt.time(int(job["weekly"][1]), int(job["weekly"][2]))))
    if "once" in job:
        try:
            cand.append(dt.datetime.fromisoformat(job["once"]))
        except ValueError:
            pass
    for c in cand:
        for shift in (-1, 0, 1):
            if abs((c + dt.timedelta(days=shift) - now).total_seconds()) <= WINDOW_MIN * 60:
                return True
    return False


def restart_blockers(log_dir, jobs, now, ignore=()):
    always_on = {j.get("name") for j in jobs if "keepalive" in j}          # supervised jobs (the indexer) never exit; HATSTAND restarts them itself
    why = ["%s is running (start %s, no exit after it)" % (n, t) for n, t in running_jobs(log_dir) if n not in ignore and n not in always_on]
    why += ["%s is due within %d minutes (a calendar job)" % (j["name"], WINDOW_MIN)
            for j in jobs if j.get("name") not in NAMES and j.get("name") not in ignore and _near(j, now)]
    return why


def plan(path, now):
    names = [j["name"] for j in _load(path)["jobs"]]
    lines = ["schedule file: %s (%d jobs now)" % (path, len(names))]
    if any(n in names for n in NAMES):
        lines.append("REFUSED when applied: a bs-proof entry is already there; run --remove first")
    for j in _jobs(now):
        lines.append("would add %s: once %s, runs: %s" % (j["name"], j["once"], " ".join(j["args"][1:])))
    lines.append("would delete the old %s and %s, back up to %s, then restart HATSTAND: launchctl kickstart -k gui/%d/com.harness.hatstand (SIGKILL to the launcher)"
                 % (os.path.basename(RESULT), os.path.basename(MARKER), path + ".pre-bs-proof2", os.getuid()))
    lines.append("DRY RUN: nothing written, nothing restarted.")
    return "\n".join(lines)


def apply(path, now, result_files=None):
    data = _load(path)
    if any(j.get("name") in NAMES for j in data["jobs"]):
        raise SystemExit("REFUSED: a bs-proof entry is already in %s; run --remove first" % path)
    for f in (result_files if result_files is not None else (RESULT, MARKER)):       # no stale PASS or old phase-1 marker can survive into this run
        try:
            os.remove(f)
        except OSError:
            pass
    shutil.copyfile(path, path + ".pre-bs-proof2")
    data["jobs"] = data["jobs"] + _jobs(now)
    _save(path, data)


def remove(path):
    data = _load(path)
    keep = [j for j in data["jobs"] if j.get("name") not in NAMES]
    n = len(data["jobs"]) - len(keep)
    if n:
        data["jobs"] = keep
        _save(path, data)
    return n


def main(argv):
    now = dt.datetime.now().replace(second=0, microsecond=0)
    if "--remove" in argv:
        print("removed %d bs-proof entries from %s" % (remove(SCHED), SCHED)); return 0
    ignore = tuple(argv[i + 1] for i, a in enumerate(argv) if a == "--ignore" and i + 1 < len(argv))
    why = restart_blockers(LOG_DIR, _load(SCHED)["jobs"], now, ignore)
    if "--apply" not in argv:
        print(plan(SCHED, now))
        print("restart check: " + ("OK to restart now" if not why else "WOULD REFUSE: " + "; ".join(why)))
        return 0
    if why:
        print("REFUSED (nothing changed, nothing restarted): " + "; ".join(why))
        print("Run it again in a few minutes. A stale log of a killed job: look at it, then add --ignore <job>.")
        return 1
    apply(SCHED, now)
    print("added bs-proof-1 and bs-proof-2 to %s (backup: %s.pre-bs-proof2); old result and phase-1 marker deleted" % (SCHED, SCHED))
    print("(kickstart -k sends SIGKILL to the HATSTAND launcher, so it cannot run its own clean stop; whether launchd then also ends the job processes is not proven)")
    r = subprocess.run(["launchctl", "kickstart", "-k", "gui/%d/com.harness.hatstand" % os.getuid()],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    print("restart HATSTAND: exit %d %s" % (r.returncode, r.stdout.strip()[:100]))
    print("phase1 runs at about %s, phase2 at about %s; result: cat %s (a file modified after %s is this run's)"
          % ((now + dt.timedelta(minutes=OFFSETS[0])).strftime("%H:%M"), (now + dt.timedelta(minutes=OFFSETS[1])).strftime("%H:%M"), RESULT, now.strftime("%H:%M")))
    return r.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
