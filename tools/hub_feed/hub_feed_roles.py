"""hub_feed_roles: one row per defined role with holder and live stats, for the Hub control plane (Roles tab).
Interface: render(state, now) -> {role: {id, project, holder{name,status}, stats{last_seen,unread,owed}}}.
Missing data is null (the Hub shows "-", never 0). holder.status: live = a holder who is not retired;
handed_off = the last holder retired; none = never assigned. Counts reuse hub_feed_workload (same
approximate meaning: owed = asks with no reply seen, 14 d; unread = unread mail, 3 d).
Depends on: hub_feed_state (state shape), hub_feed_workload."""
import datetime as dt
import hub_feed_workload as W


def _iso(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def render(state, now):
    load = W.render(state, now)
    out = {}
    for role, meta in (state.get("roles") or {}).items():
        aid = state["holders"].get(role)
        ag = state["agents"].get(aid) or {}
        if not aid:
            holder = {"name": None, "status": "none"}
        elif ag.get("retired"):
            holder = {"name": ag.get("sobriquet"), "status": "handed_off"}
        else:
            holder = {"name": ag.get("sobriquet"), "status": "live"}
        last = state["last_t"].get(role)
        w = load.get(role)
        stats = {"last_seen": _iso(last) if last else None,
                 "unread": w["mail_queued"] if w else None,
                 "owed": w["owed_replies"] if w else None}
        out[role] = {"id": role, "project": meta.get("project"), "holder": holder, "stats": stats,
                     "stats_basis": "approximate: ledger; owed = asks with no reply seen (14 d), unread = 3 d"}
    return out
