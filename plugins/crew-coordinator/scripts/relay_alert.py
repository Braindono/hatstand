"""relay_alert (0.27.7): a phone push for a relay nobody claimed. After 30 minutes with no claim, no result and the mail unread, one push
per relay offer names the chat to open. It is evaluated only when a chat calls a harness tool; no clock of its own.
Interface: attach(h, caller, result) -> result, with a PushNotification Do-line when one is due. Never raises.
Quiet hours, the daily cap and the dedupe window are notify's; a push they stop is not queued, a later call tries again.
Depends on: notify (decide, do_line), doorbell (the relay ledger events)."""
import time

import doorbell as D
import notify

AFTER_S = 1800
MAX_AGE_S = 86400       # an older offer is stale news; the delivery alarm and the secretary digest cover it


def _due(h, st, now):
    """Offers unclaimed for AFTER_S whose mail is still unread, oldest first: [(offer key, offer data)]."""
    evs = D._relay_events(h)
    offers = [e for e in evs if e.get("type") == "nudge.relay_offer" and (e.get("data") or {}).get("rewake") in (None, "extra")
              and AFTER_S <= now - float(e.get("t") or 0) < MAX_AGE_S]
    if not offers:
        return []
    claimed = {(e.get("data") or {}).get("key") or (e.get("data") or {}).get("msg_id")
               for e in evs if e.get("type") == "nudge.relay_claim"}
    done = D._results(h)
    pushed = {(e.get("data") or {}).get("ref") for e in D._tail(h, needle=b'"notify.queued"')
              if e.get("type") == "notify.queued" and (e.get("data") or {}).get("kind") == "relay"}
    out = []
    for e in offers:
        d = e.get("data") or {}
        mid, to = d.get("msg_id"), d.get("to")
        key = d.get("key") or mid
        m = st.messages.get(mid)
        if not m or key in claimed or key in pushed or D._done(done, set(), mid, to):
            continue
        if set(st.lineage(st.current(to) or to)) & set(m.get("read_by") or []):
            continue
        out.append((key, d))
    return out


def _push(h, caller, now):
    st = h.state()
    role = st.role_of(caller)
    if not role or role == "steward":       # the steward ignores Do-lines; a helper with no role may not push
        return None
    for key, d in _due(h, st, now):
        to = st.current(d.get("to")) or d.get("to")
        chat = st.expected_title(to) or d.get("to_role") or str(to)[:8]
        data = notify.decide(h, {"kind": "relay", "actor": caller, "thread": d.get("thread"), "ref": key, "chat": chat,
                                 "once": True, "defer": True}, now)
        if data:
            return data
    return None


def attach(h, caller, r, now=None):
    try:
        if not isinstance(r, dict) or "notify" in r:
            return r
        data = _push(h, caller, float(now if now is not None else time.time()))
        if not data:
            return r
        line = notify.do_line(data)
        if isinstance(r.get("text"), str):       # a text result drops other keys on the wire
            return dict(r, text=line + "\n" + r["text"])
        return dict(r, notify={"id": data["id"], "do": line})
    except Exception:
        return r
