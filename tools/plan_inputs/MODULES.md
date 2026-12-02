# plan_inputs: MODULES (owner ops-coder; envoy m-d69e24c4d314 step 1, 12-01; D-19d89 B and D; stdlib only, read-only, no model)
Purpose: the candidate list for the 0.28 plan, and a daily check of what is new since the plan was written. Extends research/backlog/backlog_scan.py (imports its TRIGGER and DONE patterns).
Run: `python3 plan_inputs.py [--since 2026-10-15] [--plan FILE]... [--out DIR]` (scan: JSON + table to Exchange/projects/harness-ops/plan_inputs/); `python3 plan_inputs.py --daily` (only candidates newer than the plan's cutoff and not named in it, plus the weekly unsorted count). Tests: `python3 -m unittest discover tests` (3.9 and default).
| Module | Purpose | Interface | Depends on |
|---|---|---|---|
| plan_inputs.py | One streaming pass over events.jsonl; candidates with done? and named_in (NEXT-VERSIONS.md, the 0.28 plan); daily and weekly modes | scan(events, since_ts), named(cands, files), cutoff(text), main(argv) | stdlib, backlog_scan.py |
The plan must carry one line `inputs read up to: <YYYY-MM-DD HH:MM>` (UTC); --daily exits 2 and says so until it does.
Limit: "named in" is a plain search for the record id in the file; NEXT-VERSIONS.md often cites the source message or decision id instead, so unnamed means "not found by id", not "not sorted".
Schedule: DRAFT only, not added (envoy): {"name": "plan-inputs-daily", "args": ["/usr/bin/python3", "-I", "-B", "/path/to/hatstand/tools/plan_inputs/plan_inputs.py", "--daily"], "env": {"PATH": "/usr/bin:/bin"}, "run_at_load": false, "daily": [7, 30], "nice": 10}. When something is new, the job writes plan-inputs-new-<date>.md next to the scan files and sends ONE notice to role:curator (count and path); silent otherwise. Output also goes to the job log; the weekly line is the last line.
