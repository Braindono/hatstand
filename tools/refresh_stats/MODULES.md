# refresh_stats: MODULES (owner ops-coder; envoy m-a50965f00a07, 12-01; stdlib only, read-only, no model)
Purpose: a table of how often agents sync soon after unread mail arrived for them, and what the wake ring did about that mail (offered, skipped, none, reported). Design input for the 0.28 Cowork-wake scope.
Run: `python3 refresh_stats.py [--since 2026-11-01] [--window-min 30] [--json]` (one streaming pass over _harness/events.jsonl, under a second). Tests: `python3 -m unittest discover tests` (3.9 and default).
| Module | Purpose | Interface | Depends on |
|---|---|---|---|
| refresh_stats.py | Streams the ledger once; resolves role-addressed mail to the role's holder at send time; counts per project | analyse(events, since_ts, window_s), table(stats), main(argv) | stdlib |
Limits: every harness_sync counts (the ledger cannot tell /refresh from /update); a message to a role goes to the holder when it was sent; ring state comes from nudge.* events keyed by message id.
