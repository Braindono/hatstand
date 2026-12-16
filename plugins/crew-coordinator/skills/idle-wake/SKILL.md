---
name: idle-wake
description: "Use for /idle-wake on|off|status: opt-in 55-minute idle handoff."
---

# /idle-wake on|off|status

Opt-in per project. When on, the hook arms a 55-minute send_later after an operator prompt; if no operator prompt follows, the wake runs /handoff. A handoff disarms the wake. A fire skipped because the operator was active re-arms itself for another 55 minutes (fresh id, one per fire); a fire on an idle chat hands off and does not re-arm.

- on: `harness_admin op=idle_wake args={project, on:true}`.
- off: `update_trigger(trigger_id=<armed id>, enabled=false)` if armed, then `harness_admin op=idle_wake args={project, on:false}`.
- status: read `$TMP/harness-idle-<session>.json` and config `idle_wake_projects`; report on/off and next fire time.

## Peer chats

A chat whose role is not envoy, guru, thinker, secretary, steward or in config `idle_wake_peer_skip` (default the letters, resume and listings managers) gets a `Do: arm your peer idle wake` line at register and restore, whatever the project setting. Follow it. If scheduling is refused (desktop Code chats in auto mode refuse it) or there is no scheduler, call `harness_admin op=peer_idle args={unarmed:true}` so the spawner knows, and do not retry. Minutes: config `idle_wake_peer_min` (default 58, 0 off). When the wake finds no prompt, mail or tool call for that long, call `harness_admin op=peer_idle` (tells your spawner), run /handoff and do not re-arm; otherwise arm again as told.

The armed id is in the state file; use only that id. Never delete scheduled tasks: the Idle-handoff cleanup runner removes fired ones.
