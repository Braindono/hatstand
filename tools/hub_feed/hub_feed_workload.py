"""hub_feed_workload: per-role workload from the folded ledger state.
Interface: render(state, now) -> {role: {...}}. Counts say what they count (lesson N-2dd7b):
owed_replies = mail to the role that asks a reply and has no reply seen (read or not); mail_queued =
unread mail to the role. Approximate. Depends on: hub_feed_state (state shape)."""
import datetime as dt
from hub_feed_state import role_of


def render(state, now):
    today = dt.datetime.fromtimestamp(now, dt.timezone.utc).strftime("%Y-%m-%d")
    out = {}
    for role, aid in state["holders"].items():
        if (state["agents"].get(aid) or {}).get("retired") or role == "operator":
            continue
        mine = [m for m in state["mail"].values()
                if ("role:" + role) in m["to"] or aid in m["to"]]
        # read by any holder of the role counts as read (a successor does not re-inherit mail)
        unread = [m for m in mine if m["t"] >= now - 3 * 86400
                  and not any(role_of(state, r) == role for r in m["read_by"])]
        owed = [m for m in mine if m["ask"] and not m.get("replied")]   # read or not, like the harness
        out[role] = {"role": role, "owed_replies": len(owed), "mail_queued": len(unread),
                     "leases_held": sum(1 for l in state["leases"].values() if l["holder"] == aid),
                     "last_activity": state["last_t"].get(role), "handoffs_today": state["handoffs"].get(today, {}).get(role, 0),
                     "counts_basis": "approximate: ledger; owed = asks with no reply seen (14 days), mail_queued = unread, 3 days"}
    return out
