# hub_feed: MODULES (owner ops-coder)
Local, no-model job: folds the event ledger into five JSON feeds (agents, workload, roles, summary, timers) in Exchange/_harness/hub_feed/. Run `python3 -m unittest discover tests`.
| Module | Purpose | Interface | Depends on |
|---|---|---|---|
| hub_feed_ledger.py | Incremental ledger reader | read_new(path, offset) | stdlib |
| hub_feed_state.py | Folds events into state | new_state, fold, prune, role_of | stdlib |
| hub_feed_agents.py | agents feed (Hub row shape) | render(state, now, idle_hours) | state |
| hub_feed_workload.py | per-role workload | render(state, now) | state |
| hub_feed_roles.py | roles feed for the Hub control plane (holder + last_seen/unread/owed per defined role) | render(state, now) | state, workload |
| hub_feed_summary.py | daily summary | render(state, now) | state |
| hub_feed_timers.py | timers feed + op=timer logic | set_timer, sweep | stdlib |
| hub_feed_run.py | orchestrator, lock, atomic writes | --once [--dry-run] | all above |
| com.harness.hub-feed.plist | 10-minute launchd tick (not installed; install in ~/Library/LaunchAgents only, never LaunchDaemons) | launchctl bootstrap | run |
Trigger: schedule only. harness.py has no ledger-append hook point (hook_agent serves Claude Code hooks), so no hook was added.
Timer op: `harness_admin op=timer` is a thin wrapper over hub_feed_timers.set_timer (patch in timer_op_patch.md; the curator applies it in the plugin).
