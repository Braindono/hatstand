"""hub_feed_agents: renders one `agents` doc per live role holder, in the row shape The Hub reads.
Interface: render(state, now, idle_hours=6) -> {role: doc}. status is approximate: working = activity in
the last 60 min; waiting = unread mail 2 h+ old and no activity (a guess, not proof it is blocked); idle = older; dropped after idle_hours.
role_icon is a placeholder until design-system package B. Depends on: hub_feed_state."""
import datetime as dt
from hub_feed_state import role_of


def _iso(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _oldest_unread(state, role, holder):
    ts = [m["t"] for m in state["mail"].values()
          if (("role:" + role) in m["to"] or holder in m["to"]) and holder not in m["read_by"]]
    return min(ts) if ts else None


def render(state, now, idle_hours=6):
    out = {}
    for role, aid in state["holders"].items():
        ag = state["agents"].get(aid) or {}
        if ag.get("retired") or role == "operator":
            continue
        last = state["last_t"].get(role, 0)
        age = now - last
        if not last or age > idle_hours * 3600:
            continue
        old = _oldest_unread(state, role, aid)
        if age <= 3600:
            status = "working"
        elif old and now - old >= 7200:
            status = "waiting"
        else:
            status = "idle"
        asks = [a["subject"] for a in state["asks"].values() if a["from"] == aid][:3]
        out[role] = {"role": role, "role_title": role.replace("-", " ").title(),
                     "agent": ag.get("sobriquet"), "project": ag.get("project"), "status": status,
                     "current_work": (state["headline"].get(role) or {}).get("body", ""),
                     "step": None, "of_steps": None, "last_update": _iso(last),
                     "waiting_on_operator": asks, "pending_commands": [], "role_icon": "placeholder",
                     "status_basis": "approximate: ledger activity; waiting = unread mail 2 h+, no activity"}
    return out
