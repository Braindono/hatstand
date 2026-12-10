"""hub_data_op: `harness_admin op=data`, the agent write path for Hub data (D-4dae1 step 3).
Interface: run(h, state, agent_id, args, host_sid) -> the data library's dict; refusals are {"ok": False, "error": ...}.
The role is the caller's live registration, never an argument. NOT per-chat authentication: agent= is self-declared; the one
extra check is that a chat whose host session has live role agents may only name one of them.
Depends on: scripts/hubdata_vendor (vendored: the server never runs code from the agent-writable Exchange tree), and
harness.live_role_agents_for_host. Data files stay in <HARNESS_HOME>/hub_data."""
import os
import sys

import harness as H

VENDOR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hubdata_vendor")
OPS = ("get", "list", "put", "replace", "archive", "changes", "sweep")


def _no(msg):
    return {"ok": False, "error": msg}


def _role(st, aid, host_sid):
    """(role, None) for a live role holder, else (None, why)."""
    a = st.agents.get(aid) or {}
    if not a or a.get("status") in ("superseded", "retired") or not st.role_of(aid):
        return None, "not a live registered agent with a role"
    mine = H.live_role_agents_for_host(st, host_sid)
    if mine and aid not in mine:
        return None, "agent=%s is not this chat's agent (%s)" % (aid[:8], ", ".join(m[:8] for m in mine))
    return st.role_of(aid), None


def _dispatch(hub, regedit, a, caller):
    op, c = a.get("op"), a.get("collection")
    if op == "get":
        return hub.get(c, a.get("id"), caller)
    if op == "list":
        return hub.list(c, caller, a.get("where"), a.get("fields"), a.get("limit"), bool(a.get("archived")))
    if op == "put" and c == regedit.NAME:
        return regedit.put(hub.root, hub.reg_path, a.get("rows") or [], caller)
    if op in ("put", "replace"):
        return getattr(hub, op)(c, a.get("rows") or [], caller)
    if op == "archive":
        return hub.archive(c, a.get("ids") or [], caller)
    if op == "changes":
        return hub.changes(c, a.get("since") or 0, caller)
    return hub.sweep(c, caller)


def run(h, st, aid, args, host_sid):
    role, why = _role(st, aid, host_sid)
    if not role:
        return _no(why)
    a = args or {}
    if a.get("op") not in OPS:
        return _no("op must be one of " + ", ".join(OPS))
    if not isinstance(a.get("collection"), str) or not a.get("collection"):
        return _no("collection required")
    if not sys.path or sys.path[0] != VENDOR:
        sys.path.insert(0, VENDOR)    # first, so nothing earlier on the path can stand in for the vendored modules (critic 2)
    import hd_lock
    import hd_regedit
    import hubdata
    try:
        hub = hubdata.Hub(root=os.path.join(h.home, "hub_data"))
        return _dispatch(hub, hd_regedit, a, hubdata.Caller.mcp(role, agent=aid[:8]))
    except (hubdata.Refused, hd_lock.Busy, PermissionError, ValueError, TypeError, KeyError, OSError) as e:
        return _no(str(e) or type(e).__name__)
