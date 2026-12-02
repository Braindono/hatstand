"""hatstand_schedule: when is a job due? Pure functions, stdlib only, no clock reads (callers pass `now`).
Interface: load(path) -> [job]; last_due(job, now) -> datetime|None (calendar jobs); next_run(job, last_run, now) -> datetime|None;
needs_run(job, last_run, now) -> bool. Job = {name, args, env, every | daily:[h,m] | weekly:[weekday,h,m] | once:'YYYY-MM-DDTHH:MM' (local, runs once) | keepalive, run_at_load}.
Weekday is launchd's: 0 or 7 = Sunday, 1 = Monday. Times are local. A missed calendar run (Mac asleep) runs once on wake."""
import datetime as dt, json


def load(path):
    with open(path) as f:
        return json.load(f)["jobs"]


def _wd(job_wd):                      # launchd Sunday=0 -> python Monday=0
    return (int(job_wd) - 1) % 7


def last_due(job, now):
    if "daily" in job:
        h, m = job["daily"]
        t = now.replace(hour=h, minute=m, second=0, microsecond=0)
        return t if t <= now else t - dt.timedelta(days=1)
    if "weekly" in job:
        wd, h, m = job["weekly"]
        t = now.replace(hour=h, minute=m, second=0, microsecond=0)
        t -= dt.timedelta(days=(now.weekday() - _wd(wd)) % 7)
        return t if t <= now else t - dt.timedelta(days=7)
    return None


def needs_run(job, last_run, now):
    if "keepalive" in job:
        return False                  # supervised, not scheduled
    if "every" in job:
        return last_run is None or (now - last_run).total_seconds() >= job["every"]
    if "once" in job:
        at = dt.datetime.fromisoformat(job["once"])
        return now >= at and (last_run is None or last_run < at)
    ld = last_due(job, now)
    return last_run is not None and last_run < ld


def next_run(job, last_run, now):
    if "keepalive" in job:
        return None
    if "every" in job:
        return now if last_run is None else last_run + dt.timedelta(seconds=job["every"])
    if "once" in job:
        at = dt.datetime.fromisoformat(job["once"])
        return None if (last_run is not None and last_run >= at) else max(at, now) if now < at else now
    ld = last_due(job, now)
    step = dt.timedelta(days=1 if "daily" in job else 7)
    return ld + step if (last_run is None or last_run >= ld) else now
