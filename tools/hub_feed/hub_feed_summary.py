"""hub_feed_summary: per-role daily summary (tasks closed today + state-note headline) for the digest.
Interface: render(state, now) -> {"date": ..., "roles": {role: {...}}}. Depends on: hub_feed_state."""
import datetime as dt


def render(state, now):
    today = dt.datetime.fromtimestamp(now, dt.timezone.utc).strftime("%Y-%m-%d")
    roles = {}
    for role in state["holders"]:
        closed = state["closed"].get(today, {}).get(role, 0)
        head = (state["headline"].get(role) or {}).get("body", "")
        if closed or head:
            roles[role] = {"tasks_closed_today": closed, "headline": head}
    return {"date": today, "roles": roles}
