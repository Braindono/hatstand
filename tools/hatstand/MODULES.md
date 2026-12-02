# HATSTAND runtime: MODULES (owner ops-coder)
One LaunchAgent (com.harness.hatstand) replaces the 13 com.harness.* agents; Login Items shows the launcher's name, HATSTAND.
Tests: `python3 -m unittest discover tests` (3.14 and /usr/bin/python3 3.9). Logs: Exchange/_logs/hatstand/<job>.log; state: Exchange/_harness/hatstand/state.json.
| Module | Purpose | Interface | Depends on |
|---|---|---|---|
| HATSTAND.swift | Launcher binary named HATSTAND; starts the python runtime as a child, forwards SIGTERM | HATSTAND <runtime.py> | swiftc, /usr/bin/python3 |
| hatstand_runtime.py | Loop: due jobs as subprocesses (exact args/env), catch-up, indexer supervision, one flock, per-job logs, `--next` | Runtime.tick(now), main() | hatstand_schedule |
| hatstand_schedule.py | Due-time math (interval, daily, weekly launchd weekdays) | needs_run, last_due, next_run | stdlib |
| hatstand_gen_schedule.py | Builds schedule.json from the plists, exact args/env | build(dir) | stdlib |
| schedule.json | Data: the 13 jobs (generated 11-20; add a job here, not in code) | | |
| install_hatstand.sh | Dry run, --apply, --undo; archives old plists | | swiftc, codesign, launchctl |
Install: bootout is asynchronous, so the installer polls `launchctl print` up to 10 s per job (hatstand_lib.sh, tested with a fake launchctl); a re-run after a partial apply stages the archived originals plus any live plists and requires 13 jobs.
Notes: a job's own StandardOutPath log is replaced by HATSTAND's per-job log. Whether System Settings shows "HATSTAND" for an ad-hoc-signed launcher must be checked by eye after install.
Booked, not done: optional per-job timeout; LowPriorityIO and ThrottleInterval (Nice IS carried); log-consumer check (rumination.log, ~/.cache/harness-*/log paths are replaced by _logs/hatstand/<job>.log: check health and digest readers before install).
Note: install_hatstand.sh regenerates schedule.json from the archived originals on every re-run, so a job added to schedule.json by hand is overwritten by a re-run; add new jobs after the install and do not re-run the installer (undo then install again would also reset the table).
| schedule_extra.json | Extra jobs merged into schedule.json (empty example here) | JSON | hatstand_gen_schedule.py |
Job type `once:'YYYY-MM-DDTHH:MM'` (local) runs one time at or after that moment (also after a sleep), then never again.
