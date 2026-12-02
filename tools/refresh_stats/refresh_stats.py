#!/usr/bin/env python3
"""refresh_stats: how often agents sync (the /refresh and /update calls) soon after unread mail arrived for them, and what the wake ring did
about that mail. No model, no network, read-only (envoy m-a50965f00a07, 12-01; design input for the 0.28 Cowork-wake scope).
Usage: python3 refresh_stats.py [--since 2026-11-01] [--window-min 30] [--events PATH] [--json]
Reads <HARNESS_HOME>/_harness/events.jsonl in ONE streaming pass (never loaded whole). Counts per project:
  syncs      agent.synced events (the ledger cannot tell /refresh from /update: every harness_sync counts, stated as the limit);
  with_mail  syncs made while mail addressed to that agent (directly, or to its role: the role's holder when sent), sent under WINDOW minutes before, was still unread (no message.read by it yet);
  then, for each such message (counted once): ring state from the ledger: offered (nudge.offered or nudge.relay_offer), skipped
  (nudge.skipped or nudge.miss), none (no nudge event at all); and reported (a nudge.result exists, whoever sent it).
Interface: analyse(events_iter, since_ts, window_s) -> {project: counters}; main(argv). Depends on: stdlib."""
import argparse, collections, datetime, json, os, sys

HOME = os.environ.get("HARNESS_HOME", os.path.expanduser("~/work/Projects/Exchange"))
WANT = (b'"agent.synced"', b'"agent.registered"', b'"message.sent"', b'"message.read"', b'"nudge.', b'"role.assigned"')


def iter_events(path):
    with open(path, "rb") as fh:
        for raw in fh:
            if any(w in raw for w in WANT):
                try:
                    yield json.loads(raw)
                except ValueError:
                    continue


def analyse(events, since_ts, window_s):
    proj, holders = {}, collections.defaultdict(list)         # holders[role] = [(t, agent)] in ledger order
    msgs, reads, syncs = {}, collections.defaultdict(list), collections.defaultdict(list)
    ring = collections.defaultdict(set)                       # msg id -> {"offered", "skipped", "reported"}
    for e in events:
        t, d, typ = e.get("t") or 0, e.get("data") or {}, e.get("type") or ""
        if typ == "agent.registered":
            proj[d.get("id")] = d.get("project") or "(none)"
        elif typ == "role.assigned":
            holders[d.get("role")].append((t, d.get("agent")))
        elif typ == "message.sent":
            msgs[d.get("id")] = (t, [x for x in (d.get("to") or []) if isinstance(x, str)], d.get("to_resolved") or [])
        elif typ == "message.read":
            reads[e.get("actor")].append((t, set(d.get("ids") or [])))
        elif typ == "agent.synced":
            syncs[e.get("actor")].append(t)
        elif typ.startswith("nudge."):
            m = d.get("msg_id") or d.get("msg")
            if not m:
                continue
            if typ in ("nudge.offered", "nudge.relay_offer"):
                ring[m].add("offered")
            elif typ in ("nudge.skipped", "nudge.miss"):
                ring[m].add("skipped")
            elif typ == "nudge.result":
                ring[m].add("reported")
    inbox = collections.defaultdict(list)                     # agent -> [(sent t, msg id)]
    def holder_at(role, t):                                    # mail to "role:x" goes to the role's holder when it was sent
        prior = [a for ts, a in holders.get(role, []) if ts <= t]
        return prior[-1] if prior else None

    for mid, (t, to, resolved) in msgs.items():
        recipients = set(x for x in resolved if isinstance(x, str))
        for x in to:
            if x.startswith("role:"):
                h = holder_at(x[5:], t)
                if h:
                    recipients.add(h)
            elif len(x) == 64:
                recipients.add(x)                              # a plain agent id; "human", group: and * are not agents
        for a in recipients:
            inbox[a].append((t, mid))
    out = collections.defaultdict(lambda: collections.Counter())
    for agent, times in syncs.items():
        p = proj.get(agent, "(unknown)")
        read_at = {}
        for t, ids in sorted(reads.get(agent, [])):
            for i in ids:
                read_at.setdefault(i, t)
        counted = set()
        for ts in times:
            if ts < since_ts:
                continue
            out[p]["syncs"] += 1
            fresh = [mid for t, mid in inbox.get(agent, []) if ts - window_s <= t <= ts and read_at.get(mid, float("inf")) > ts]
            if not fresh:
                continue
            out[p]["with_mail"] += 1
            for mid in fresh:
                if mid in counted:
                    continue
                counted.add(mid)
                r = ring.get(mid, set())
                out[p]["msgs"] += 1
                out[p]["offered" if "offered" in r else "skipped" if "skipped" in r else "no_ring"] += 1
                out[p]["reported"] += "reported" in r
    return out


COLS = ("syncs", "with_mail", "msgs", "offered", "skipped", "no_ring", "reported")


def table(stats):
    rows = sorted(stats.items(), key=lambda kv: -kv[1]["syncs"])
    tot = collections.Counter()
    for _, c in rows:
        tot.update(c)
    lines = ["| project | " + " | ".join(COLS) + " |", "|---|" + "---|" * len(COLS)]
    lines += ["| %s | %s |" % (p, " | ".join(str(c[k]) for k in COLS)) for p, c in rows + [("ALL", tot)]]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--since", default="2026-11-01"); ap.add_argument("--window-min", type=int, default=30)
    ap.add_argument("--events", default=os.path.join(HOME, "_harness", "events.jsonl")); ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    since = datetime.datetime.strptime(a.since, "%Y-%m-%d").replace(tzinfo=datetime.timezone.utc).timestamp()
    stats = analyse(iter_events(a.events), since, a.window_min * 60)
    print(json.dumps({p: dict(c) for p, c in stats.items()}, indent=1) if a.json else table(stats))
    print("\nsyncs = every harness_sync (/refresh and /update are not separable in the ledger); with_mail = a sync made while mail sent to that agent "
          "in the last %d min was unread; msgs = those messages; offered / skipped / no_ring = ring state of each; reported = a nudge.result exists." % a.window_min)
    return 0


if __name__ == "__main__":
    sys.exit(main())
