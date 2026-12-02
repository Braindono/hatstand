"""hub_feed_run: orchestrator. Reads new ledger events, folds them, writes four local JSON feeds
(agents, workload, summary, timers) atomically under one lock. Usage:
  python3 hub_feed_run.py --once [--dry-run] [--idle-hours 6]
Env: HARNESS_HOME (Exchange dir). Output: $HARNESS_HOME/_harness/hub_feed/. No model, no network.
The Hub page reads these files through its local host bridge (page side is design-coder's).
Depends on: hub_feed_ledger, hub_feed_state, hub_feed_agents, hub_feed_workload, hub_feed_summary, hub_feed_timers."""
import argparse, fcntl, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hub_feed_ledger as L, hub_feed_state as S, hub_feed_agents as A
import hub_feed_roles as R, hub_feed_workload as W, hub_feed_summary as M, hub_feed_timers as T


def _write(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1, sort_keys=True)
    os.replace(tmp, path)


def run(home, now=None, idle_hours=6, dry=False):
    now = now or time.time()
    out = os.path.join(home, "_harness", "hub_feed")
    os.makedirs(out, exist_ok=True)
    lock = open(os.path.join(out, ".lock"), "w")
    fcntl.flock(lock, fcntl.LOCK_EX)
    try:
        sp = os.path.join(out, "_state.json")
        try:
            state = json.load(open(sp))
        except (OSError, ValueError):
            state = S.new_state()
        ledger = os.path.join(home, "_harness", "events.jsonl")
        sig = L.signature(ledger)
        if state.get("sig") not in (None, sig) or not L.anchor_ok(ledger, state["offset"], state.get("anchor")):
            state = S.new_state()                     # replaced, shrunk or edited in place: refold from the top
        if "roles" not in state:
            state = S.new_state()                 # state written before the roles feed: refold once
        state["sig"] = sig
        events, state["offset"] = L.read_new(ledger, state["offset"])
        state["anchor"] = L.anchor(ledger, state["offset"])
        for ev in events:
            typ, seq = ev.get("type"), ev.get("seq")      # events are dicts (read_new guarantees it)
            try:
                S.fold(state, ev)
            except Exception as e:                    # one bad event must not stall the feed
                state["errors"] = state.get("errors", 0) + 1
                state["last_error"] = "%s seq=%s %s" % (typ, seq, type(e).__name__)
        S.prune(state, now)
        feeds = {"agents": A.render(state, now, idle_hours), "workload": W.render(state, now), "roles": R.render(state, now),
                 "summary": M.render(state, now),
                 "health": {"fold_errors": state.get("errors", 0), "last_error": state.get("last_error")}}
        if dry:
            return {"events": len(events), "agents": len(feeds["agents"]), "feeds": feeds}
        T.sweep(os.path.join(out, "timers.json"), set(state["closed_ids"]), now)
        for name, obj in feeds.items():
            _write(os.path.join(out, name + ".json"), {"generated": now, "rows": obj})
        _write(sp, state)
        return {"events": len(events), "agents": len(feeds["agents"]), "fold_errors": state.get("errors", 0)}
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--idle-hours", type=float, default=6)
    a = ap.parse_args()
    home = os.environ.get("HARNESS_HOME", "/path/to/Exchange")
    r = run(home, idle_hours=a.idle_hours, dry=a.dry_run)
    print(json.dumps({k: v for k, v in r.items() if k != "feeds"}))
