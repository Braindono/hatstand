"""hub_feed_state: privacy: no mail subjects are kept; the one exception is `asks` (mail to the operator
that expects a reply: subject kept 24 h, shown as waiting_on_operator). Folds ledger events into one small state dict that the renderers read.
Interface: new_state(), fold(state, ev), role_of(state, agent_id). State is plain JSON.
Counts are approximate and labelled so in the feed. Depends on: stdlib only."""
import datetime as _dt


def new_state():
    return {"offset": 0, "agents": {}, "holders": {}, "leases": {}, "mail": {},
            "headline": {}, "closed_ids": [], "closed": {}, "handoffs": {}, "asks": {}, "last_t": {}, "roles": {}}


def _day(ev):
    return (ev.get("ts") or "")[:10]


def role_of(state, agent_id):
    return (state["agents"].get(agent_id) or {}).get("role")


def _touch(state, agent_id, ev):
    role = role_of(state, agent_id)
    if role:
        state["last_t"][role] = ev.get("t", 0)


def fold(state, ev):
    typ, d, t = ev.get("type", ""), ev.get("data") or {}, ev.get("t", 0)
    actor = ev.get("actor")
    if typ == "agent.registered":
        state["agents"][d["id"]] = {"sobriquet": d.get("sobriquet"), "project": d.get("project"),
                                    "model": d.get("model"), "role": (state["agents"].get(d["id"]) or {}).get("role"),
                                    "retired": False}
    elif typ == "role.defined" and d.get("role"):
        state.setdefault("roles", {})[d["role"]] = {"project": d.get("project"), "name": d.get("name")}
    elif typ == "role.assigned" and d.get("agent") in state["agents"]:
        state["agents"][d["agent"]]["role"] = d["role"]
        state["holders"][d["role"]] = d["agent"]
    elif typ == "agent.superseded":
        if d.get("id") in state["agents"]:
            state["agents"][d["id"]]["retired"] = True
    elif typ == "agent.retired":
        if d.get("id") in state["agents"]:
            state["agents"][d["id"]]["retired"] = True
    elif typ == "agent.updated" and d.get("id") in state["agents"]:
        state["agents"][d["id"]]["project"] = d.get("project", state["agents"][d["id"]]["project"])
    elif typ == "agent.handed_off" and d.get("role"):
        k = _day(ev)
        state["handoffs"].setdefault(k, {}).setdefault(d["role"], 0)
        state["handoffs"][k][d["role"]] += 1
    elif typ == "corpus.recorded" and d.get("tier") == "role-state" and d.get("role"):
        body = (d.get("body") or "")[:240]
        if len(body.split()) < 2:                 # bare id: say what it is
            body = ((d.get("title") or "state note") + " (" + body + ")")[:240]
        if body.startswith("pre-compaction auto-save") and state["headline"].get(d["role"]):
            pass                                  # keep the human-written headline
        else:
            state["headline"][d["role"]] = {"body": body, "t": t}
    elif typ == "lease.claimed":
        state["leases"][d["lease_id"]] = {"holder": actor, "path": d.get("path")}
    elif typ in ("lease.released", "lease.expired"):
        state["leases"].pop(d.get("lease_id"), None)
    elif typ == "task.updated" and d.get("state") == "completed":
        if d.get("task"):
            state["closed_ids"] = (state["closed_ids"] + [d["task"]])[-500:]
        role = role_of(state, actor)
        if role:
            k = _day(ev)
            state["closed"].setdefault(k, {}).setdefault(role, 0)
            state["closed"][k][role] += 1
    elif typ == "message.sent":
        mid, to = d.get("id"), d.get("to") or []
        to = [to] if isinstance(to, str) else to
        state["mail"][mid] = {"to": to, "from": d.get("from"), "t": t, "kind": d.get("kind"),
                              "ask": bool(d.get("expects_reply")), "read_by": []}
        if "operator" in to and d.get("expects_reply"):
            state["asks"][mid] = {"from": d.get("from"), "subject": (d.get("subject") or "")[:120], "t": t}
        if d.get("reply_to") in state["mail"]:
            state["mail"][d["reply_to"]]["replied"] = True
        _touch(state, d.get("from"), ev)
    elif typ == "message.read":
        for mid in d.get("ids", []):
            if mid in state["mail"]:
                state["mail"][mid]["read_by"].append(actor)
        _touch(state, actor, ev)
    if actor and typ.startswith(("agent.", "lease.", "task.", "restore.")):
        _touch(state, actor, ev)
    return state


def prune(state, now, keep_days=3, mail_days=14):
    """Bound the state size: drop old mail and day buckets."""
    cut = now - mail_days * 86400
    state["mail"] = {k: v for k, v in state["mail"].items() if v["t"] >= cut}
    state["asks"] = {k: v for k, v in state["asks"].items() if v["t"] >= now - 86400}
    for key in ("closed", "handoffs"):
        for day in sorted(state[key])[:-keep_days]:
            del state[key][day]
    return state
