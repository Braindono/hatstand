"""hatstand_gen_schedule: builds schedule.json (data) from the com.harness.*.plist files, keeping each job's exact
arguments, environment and schedule. Usage: python3 hatstand_gen_schedule.py <LaunchAgents dir> <out schedule.json>
Skips the HATSTAND plist itself; appends the jobs in schedule_extra.json (no old plist, e.g. hub-backup). Interface: build(dir) -> {"jobs": [...]}. Depends on: stdlib."""
import glob, json, os, plistlib, sys

SELF = "com.harness.hatstand"


def _sched(d):
    if d.get("KeepAlive"):
        return {"keepalive": True}
    if isinstance(d.get("StartInterval"), int):
        return {"every": d["StartInterval"]}
    c = d.get("StartCalendarInterval")
    if isinstance(c, list) or not isinstance(c, dict):
        raise ValueError("unsupported schedule")
    if "Weekday" in c:
        return {"weekly": [c["Weekday"], c.get("Hour", 0), c.get("Minute", 0)]}
    return {"daily": [c.get("Hour", 0), c.get("Minute", 0)]}


def build(plist_dir):
    jobs = []
    for f in sorted(glob.glob(os.path.join(plist_dir, "com.harness.*.plist"))):
        with open(f, "rb") as fh:
            d = plistlib.load(fh)
        if d["Label"] == SELF:
            continue
        j = {"name": d["Label"].replace("com.harness.", ""), "args": list(d["ProgramArguments"]),
             "env": dict(d.get("EnvironmentVariables", {})), "run_at_load": bool(d.get("RunAtLoad")),
             "source_plist": os.path.basename(f)}
        if d.get("Nice"):
            j["nice"] = d["Nice"]                      # LowPriorityIO and ThrottleInterval are not carried (booked)
        if d.get("WorkingDirectory"):
            j["cwd"] = d["WorkingDirectory"]
        j.update(_sched(d))
        jobs.append(j)
    extra = os.environ.get("HATSTAND_EXTRA") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "schedule_extra.json")   # jobs that have no old plist
    if os.path.isfile(extra):
        with open(extra) as fh:
            jobs.extend(json.load(fh)["jobs"])
    return {"jobs": jobs}


if __name__ == "__main__":
    out = build(sys.argv[1])
    with open(sys.argv[2], "w") as f:
        json.dump(out, f, indent=1)
    print("%d jobs written to %s" % (len(out["jobs"]), sys.argv[2]))
