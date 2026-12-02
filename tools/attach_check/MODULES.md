# attach_check modules (restore Hub-attach check, secretary lesson N-7a437; operator 11-23 "Build it")
| Module | Purpose | Interface | Depends on | Owner |
|---|---|---|---|---|
| attach_state.py | Which operation (add or remove attach-noop.txt) makes the next attach a real publish; CLI `attach_state.py next` prints it | next_op, record | stdlib | ops-coder |
| attach_hook.py | PostToolUse hook script on the Hub publish tool: unchanged:true on the marker publish = failed step (agent told, line to attach_failures.jsonl); a real publish records the toggle | run, main | attach_state | ops-coder |
Wiring (curator, next plugin release): hooks.json PostToolUse entry, matcher for the Hub publish tool (`.*publish_files.*`), command `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/attach_hook.py"`; copy both modules to scripts/; the restore text tells the agent to run `attach_state.py next` for the publish arguments. The hook cannot stop an agent that never calls the tool.
Note 11-26: this folder was re-synced to the live harness copy (crew-coordinator 0.27.x, older copies in _archive/2026-11-26), then attach_state gained `next --listed yes|no` (the live file listing decides; plain `next` is a flagged guess). Shipped by the curator in crew-coordinator, not from here.
