"""peer_idle (0.27.7): idle handoff for peer chats. A peer is a chat whose role is not envoy, guru, thinker, secretary or steward.
Interface: do_line(h, aid) -> the arming Do-line for a register or restore result ('' when it does not apply);
on_prompt(s, prompt, t, wrapper, mail_t) -> text to inject or None, and on_tool(s, name, text, t) -> changed, and unarmed_line(s, name, input) ->
(changed, text) (all used by ctx_hook on its idle state dict); report(h, aid, unarmed) -> sends the peer's spawner a notice (harness_admin op=peer_idle):
handing off, or (unarmed) the wake could not be scheduled.
The server cannot call tools and a wake reaches only the chat that scheduled it, so the peer arms its own wake from the Do-line.
Depends on: stdlib; harness (load_config, state, send) on the server side only."""
import math, os, re, secrets

LIFECYCLE = ("envoy", "guru", "thinker", "secretary")    # the operator talks to these: they keep the 55-minute opt-in wake
SKIP = LIFECYCLE + ("steward",)                          # the steward is ephemeral and ignores Do-lines
DEFAULT_MIN, BOUNDS = 58, (5, 720)
SKIP_DEFAULT = ("letters-manager", "resume-manager", "listings-manager")    # they pause while the operator reviews
REFUSED = "If the call is refused or there is no scheduler, call harness_admin op=peer_idle args={unarmed:true}; do not retry."
UNARMED_AFTER = 3        # tool calls without a scheduling call before the chat is told it is not armed
WAKE = "[idle-handoff]"
NOT_ACTIVITY = ("send_later", "update_trigger", "delete_trigger", "ReadNotifications", "ToolSearch", "peer_idle")
LINE_RE = re.compile(r"(?m)^Do: arm your peer idle wake \((\d+) min\)[^\n]*?\[idle-handoff\] ([0-9a-f]{6})")


def minutes(home):
    """config.json idle_wake_peer_min: whole minutes, 5 to 720, default 58; 0 turns peer arming off."""
    import harness as H
    v = H.load_config(home).get("idle_wake_peer_min", DEFAULT_MIN)
    if isinstance(v, int) and not isinstance(v, bool):
        if v == 0 or BOUNDS[0] <= v <= BOUNDS[1]:
            return v
    return DEFAULT_MIN


def _skipped(home, role):
    """Lifecycle roles and the steward, plus config.json idle_wake_peer_skip (a list; default the career roles)."""
    import harness as H
    extra = H.load_config(home).get("idle_wake_peer_skip", SKIP_DEFAULT)
    if not isinstance(extra, (list, tuple)):
        extra = SKIP_DEFAULT
    return role in SKIP or role in [str(x).lower() for x in extra]


def _safe(name):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", name or "") or "p"


def _arm_call(delay, project, nonce):
    return (f'call send_later(delay_minutes={delay}, name="idle-handoff {_safe(project)} {nonce}", '
            f'message="{WAKE} {nonce}")')


def do_line(h, aid):
    try:
        st = h.state()
        role = st.role_of(aid)
        n = minutes(h.home)
        if not role or not n or _skipped(h.home, role):
            return ""
        proj = (st.agents.get(aid) or {}).get("project")
        return (f"\nDo: arm your peer idle wake ({n} min): alongside your next tool call, "
                f"{_arm_call(n, proj, secrets.token_hex(3))} (no send_later tool: use this chat's own scheduler). {REFUSED}")
    except Exception:
        return ""


def _decide(s, t, mail_t, nonce):
    """The text for a fired wake: hand off when no prompt, mail or tool call for peer_min minutes, else arm again."""
    need = int(s["peer_min"]) * 60
    last = max(float(s.get("peer_active") or 0), float(mail_t or 0))
    if t - last >= need:
        return (f"Idle wake: no prompt, mail or tool call for {s['peer_min']} min. Call harness_admin op=peer_idle agent=<you> "
                "(it tells your spawner), then run /handoff and stop. Do not re-arm.")
    delay = max(5, int(math.ceil((last + need - t) / 60.0)))
    return (f'You were active since arming. Alongside your next tool call, {_arm_call(delay, s.get("project"), nonce)}. {REFUSED}')


def on_prompt(s, prompt, t, wrapper, mail_t=0):
    nonce = s.get("peer_nonce") or ""
    if prompt.startswith(WAKE):
        parts = prompt.split()
        if not nonce or len(parts) < 2 or parts[1].strip("[]") != nonce:
            return 'Stale idle wake. Reply "·" and stop. Do not re-arm.'
        s["trig_id"], s["fires_at"] = "", 0        # the one-shot fired
        s["peer_nonce"] = secrets.token_hex(3)
        msg = _decide(s, t, mail_t, s["peer_nonce"])
        if "Do not re-arm" in msg:
            s["peer_nonce"] = ""
        else:
            s["peer_wait"] = 0
        return msg
    msg = None
    if wrapper and nonce:       # the wake may arrive as a notification: judge the clock as it stood before this prompt
        msg = (f'Call ReadNotifications. Only if a body is "{WAKE} {nonce}": {_decide(s, t, mail_t, nonce)} '
               "Handle any other notification normally.")
    s["peer_active"] = t
    return msg


def unarmed_line(s, name, tool_input):
    """-> (changed, text or None): after a Do-line or re-arm, tell the chat when no scheduler call carrying the nonce follows."""
    if "peer_wait" not in s or name == "ToolSearch" or name.endswith(("harness_register", "harness_restore")):
        return False, None
    if name == "peer_idle" or "%s %s" % (WAKE, s.get("peer_nonce")) in str(tool_input):    # any scheduler tool
        del s["peer_wait"]
        return True, None
    s["peer_wait"] += 1
    if s["peer_wait"] < UNARMED_AFTER:
        return True, None
    del s["peer_wait"]
    return True, "Your idle wake is not armed: call harness_admin op=peer_idle args={unarmed:true}."


def on_tool(s, name, text, t):
    if name.endswith(("harness_register", "harness_restore")):
        m = LINE_RE.search(text or "")
        if m:
            s.update(peer_min=int(m.group(1)), peer_nonce=m.group(2), peer_active=t, peer_wait=0)
            return True
        if "◆" in (text or "") and s.pop("peer_min", None) is not None:     # a new identity that is not a peer
            s.pop("peer_nonce", None)
            return True
    if s.get("peer_min") and not name.endswith(NOT_ACTIVITY):
        s["peer_active"] = t
        return True
    return False


def _spawner(st, aid):
    """Where the notice goes: the sender of the first task mail this chat (or a predecessor) got; else role:envoy.
    Mail to its role counts when this chat read it or nobody has yet (an earlier holder's old task does not)."""
    mine = set(st.lineage(aid))
    to_role = "role:%s" % st.role_of(aid)
    for mid in st.order:
        m = st.messages[mid]
        read = set(m.get("read_by") or [])
        by_role = to_role in (m.get("to") or []) and (mine & read or not read)
        if m.get("kind") != "task" or not (mine & set(m.get("to_resolved") or []) or by_role):
            continue
        sender = m.get("from")
        if sender not in st.agents or sender in mine:
            break
        cur = st.current(sender)
        role = st.role_of(cur)
        return "role:" + role if role else cur
    return "role:envoy"


def report(h, aid, unarmed=False):
    import harness as H
    st = h.state()
    role = st.role_of(aid)
    if not role or _skipped(h.home, role):
        raise H.HarnessError("peer_idle: only a peer chat reports an idle handoff")
    name = st.expected_title(aid) or role
    to = _spawner(st, aid)
    if unarmed:      # the schedule was refused (a desktop Code chat in auto mode refuses it): say so, never fail silently
        body = f"{name} could not arm its idle wake, so it will NOT hand off by itself. Ring or sweep it when it should be done."
        title = f"Idle wake not armed: {name}"
    else:
        body = f"{name} was idle and is handing off. It will not re-arm; restore the role if work remains."
        title = f"Idle handoff: {name}"
    r = h.send(aid, to, body, title, "notice")
    return {"notified": to, "id": r.get("id")}
