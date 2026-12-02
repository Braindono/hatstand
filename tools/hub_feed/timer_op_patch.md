# harness_admin op=timer: patch for the curator (plugin tree; not applied by ops-coder)
In harness.py admin dispatch add: `elif op == "timer": return hub_feed_timers.set_timer(os.path.join(HOME, "_harness/hub_feed/timers.json"), args, time.time())`
with the module importable from HARNESS_OPS_ROOT/projects/orchestration/tools/hub_feed. About 20 lines; fits a patch. Auto-close runs in hub_feed_run (sweep). Args: {id,label,ends_at|extend_by(seconds),visible,state,style?,owner_role,kind,link,note}.
