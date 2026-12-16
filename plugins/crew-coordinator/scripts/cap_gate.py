"""cap_gate: a token cap is a line "cap: 70k" that a script reads and counts against. Depends on: stdlib, spend_meter (usage keys),
subagent_cap (the cap file the sync scan reads; imported when used). Called by hooks.json: `cap_gate.py pre` (PreToolUse Agent|Task) and
`cap_gate.py post` (PostToolUse, every tool). Input: the host's hook JSON on stdin. Output: hook JSON or nothing. Never fails a tool: exit 0.
Unit counted: output + uncached input + cache writes. Cache reads are not counted; in a subagent the first request (the preload) is not either.
It refuses an Agent launch with no cap line (pre), and since order A block 1 (gate) every tool call past 100% of the cap.
pre:  an Agent brief with no cap line is logged (observe, the first 3 days) and then refused.
post: in a subagent the cap comes from its own brief; in a main chat it is armed by a cap line in mail read with harness_inbox
      ("cap: 0k" disarms; a newer line replaces it). It warns at 80% and says stop at 100%, and again every further 25%, and saves used and pct.
      Valve (spec 2026-12-11 order A rev 1): while armed, a RAISE (a higher cap or "cap: 0k") counts only from mail whose ledger send event came
      from another session: via.t "mcp" and via.pid not this session's own MCP pid (learned from this session's own harness_send ids), AND
      whose sender (the event actor) is the setter (the sender of the mail that armed the cap), an agent whose latest role.assigned is envoy
      or secretary. His own raises go through the envoy (a CLI or dashboard send has no MCP via, so it is refused before the sender
      check; critic N1). The role check is only as strong as the seat gate that writes role.assigned (critic N2). A pid change on an MCP restart inside one chat could pass the pid check once; the
      sender check still applies (critic, accepted and documented). Only the
      inbox header lines ("m-<12 hex> ...") outside the untrusted fences split the mail; a body that imitates a header is still body. A lower
      cap is accepted from anyone. A raise that fails the check is logged "raise ignored" and changes nothing.
gate: PreToolUse on every tool. Past 100% it refuses the call, except (main chat only) harness_inbox, harness_send, harness_record,
      SendMessage, mcp__ccd_turn__wrap_up, mcp__ccd_turn__update_plan and harness_admin ops nudge_result, session_titled, owed, owed_close.
      A subagent gets no allowlist: its final reply is not a tool call. Mode gates.cap_gate.deny ("observe"|"enforce"|"off"); default observe
      for 3 days from the first gate call ("would deny" lines in deny_log.jsonl), then enforce. Reads one small state file; never fails a tool.
Config <home>/_harness/config.json gates.cap_gate: {"mode": "observe"|"enforce"|"off", "observe_until": "YYYY-MM-DD"}, both optional.
State and log: <home>/_harness/cap_gate/ (counts and a 60-character label; no brief or mail text is kept).
Size: about 350 lines, over the 300 default, because gate and the valve read the same state and counter as post; if it grows,
the valve (inbox_caps, ledger_vias, raise_ok) is the first part to move into its own module."""
import json, os, re, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spend_meter

# the cap starts a line, follows the end of a sentence or opens a bracket ("tokens" and bold marks allowed), and nothing but punctuation follows it; a quoted ("> ") line never counts
CAP_RE = re.compile(r"(?mi)^(?![ \t]*>)(?:[ \t*-]*|.*?[.;!?)][ \t]+\**|.*?\()cap:[ \t]*(\d{1,5}(?:\.\d+)?)[ \t]*k(?:[ \t]+tokens)?\**(?=[ \t]*(?:$|[.;,()]))")
ID = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
TOOLS = ("Agent", "Task")
OBSERVE_DAYS, ARMED_S, STALE_S, WARN, STEP = 3, 2 * 86400, 14 * 86400, 80, 25
HEADER = re.compile(r"^(m-[0-9a-f]{12}) \S")
FO, FC = "\u27e6", "\u27e7"
MSG_ID = re.compile(r'"id"\s*:\s*"(m-[0-9a-f]{12})"')
OPEN_PAST_CAP = ("harness_inbox", "harness_send", "harness_record", "SendMessage", "mcp__ccd_turn__wrap_up", "mcp__ccd_turn__update_plan")
ADMIN_PAST_CAP = ("nudge_result", "session_titled", "owed", "owed_close")
LEDGER_TAIL = 32 * 1024 * 1024


def inbox_caps(text):
    """[(message id, cap)] from an inbox listing: a message starts at a header line outside the fences; its cap is the last cap line
    in its own text. A header-like line inside a fenced body stays body."""
    out, mid, buf, depth = [], None, [], 0
    def flush():                       # text before any header has no sender (mid None): it can arm or lower a cap, never raise one
        c = parse_cap("\n".join(buf))
        if c is not None:
            out.append((mid, c))
    for line in str(text or "").split("\n"):
        m = HEADER.match(line) if depth == 0 else None
        if m:
            flush()
            mid, buf = m.group(1), []
            continue
        depth += line.count(FO + "untrusted") - line.count(FO + "/untrusted")
        depth = max(depth, 0)
        buf.append(line)
    flush()
    return out


VALVE_ROLES = ("envoy", "secretary")


def role_of(home, actor):
    """The role of the latest role.assigned event for this agent id (a full ledger scan; it runs only when a raise arrives)."""
    if not actor or actor == "human":
        return None
    role, key = None, actor.encode()
    try:
        with open(os.path.join(home, "_harness", "events.jsonl"), "rb") as f:
            for raw in f:
                if b"role.assigned" in raw and key in raw:
                    try:
                        e = json.loads(raw.decode("utf-8", "ignore"))
                    except ValueError:
                        continue
                    if e.get("type") == "role.assigned" and (e.get("data") or {}).get("agent") == actor:
                        role = (e.get("data") or {}).get("role")
    except OSError:
        pass
    return role


def ledger_vias(home, ids, actors=None):
    """{message id: via} for message.sent events among the last LEDGER_TAIL bytes of the ledger; actors (a dict) also gets {id: actor}."""
    want, found = set(ids), {}
    if not want:
        return found
    path = os.path.join(home, "_harness", "events.jsonl")
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - LEDGER_TAIL))
            for raw in f:
                if b"message.sent" not in raw or not any(i.encode() in raw for i in want - set(found)):
                    continue
                try:
                    e = json.loads(raw.decode("utf-8", "ignore"))
                except ValueError:
                    continue
                i = (e.get("data") or {}).get("id")
                if e.get("type") == "message.sent" and i in want:
                    found[i] = e.get("via") or {}
                    if actors is not None:
                        actors[i] = e.get("actor")
    except OSError:
        pass
    return found


def raise_ok(home, st, mid):
    """True when message mid came through MCP from a session other than this one (see the header's Valve)."""
    own = list(st.get("own_ids") or [])
    if not mid:
        return False, "no sender header"
    if mid in own:
        return False, "own mail"
    actors = {}
    vias = ledger_vias(home, own[-5:] + [mid], actors)
    pids = {v.get("pid") for i, v in vias.items() if i in own and v.get("t") == "mcp"}
    v = vias.get(mid)
    if not v:
        return False, "send event not found"
    if v.get("t") != "mcp":
        return False, "not sent through MCP"
    if not pids:
        return False, "own session unknown (send one mail first)"
    if v.get("pid") in pids:
        return False, "sent from this session"
    who = actors.get(mid)
    if (who and who == st.get("setter")) or role_of(home, who) in VALVE_ROLES:
        return True, ""
    return False, "not the setter, envoy or secretary"


def deny_mode(home, now):
    cfg = load(os.path.join(home, "_harness", "config.json"))
    c = ((cfg.get("gates") or {}).get("cap_gate") or {}) if isinstance(cfg.get("gates"), dict) else {}
    if c.get("deny") in ("off", "observe", "enforce"):
        return c["deny"]
    mark = os.path.join(folder(home), "deny_first_seen.json")
    first = load(mark).get("t")
    if not first:
        first = now
        save(mark, {"t": now})
    return "observe" if now - first < OBSERVE_DAYS * 86400 else "enforce"


def _open_past_cap(p):
    name = str(p.get("tool_name") or "")
    if name.endswith("harness_admin"):
        return str((p.get("tool_input") or {}).get("op") or "") in ADMIN_PAST_CAP
    return any(name == t or name.endswith("__" + t) for t in OPEN_PAST_CAP)


def gate(p, home, now):
    sid, aid = str(p.get("session_id") or ""), str(p.get("agent_id") or "")
    if not ID.match(sid) or (aid and not ID.match(aid)):
        return None
    st = load(os.path.join(folder(home), "%s%s.json" % (sid, "." + aid if aid else "")))
    if not st.get("cap") or int(st.get("pct") or 0) < 100:
        return None
    if not aid and _open_past_cap(p):
        return None
    m = deny_mode(home, now)
    if m == "off":
        return None
    fd = os.open(os.path.join(folder(home), "deny_log.jsonl"), os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": int(now), "session": sid[:64], "sub": bool(aid), "tool": str(p.get("tool_name"))[:60],
                            "pct": int(st["pct"]), "refused": m == "enforce"}) + "\n")
    if m != "enforce":
        return None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason":
            message(int(st.get("used") or 0), int(st["cap"]), bool(aid)) + (" Hand back now: return what you have." if aid else
            " Ask whoever set the cap for a raise (harness_send stays open), or hand back now.")}}


def parse_cap(text):
    """-> cap in tokens from the LAST cap in the text (mail is listed oldest first); None when there is none (0: disarm)."""
    found = CAP_RE.findall(str(text or ""))
    return int(float(found[-1]) * 1000) if found else None


def strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from strings(v)


def count(path, st, skip_first):
    """Adds the lines after st["off"] to st["sum"]. A streamed message repeats its usage: the last copy wins."""
    ids = st.setdefault("ids", {})
    with open(path, "rb") as f:
        f.seek(st.get("off", 0))
        for raw in f:
            if not raw.endswith(b"\n"):
                break
            st["off"] = st.get("off", 0) + len(raw)
            if b'"usage"' not in raw:
                continue
            try:
                d = json.loads(raw.decode("utf-8", "ignore"))
                m = d["message"]
                if "assistant" not in (d.get("type"), m.get("role")):
                    continue
                c, mid = spend_meter.counts(m["usage"]), str(m["id"])
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            new = c["in"] + c["out"] + c["cw"]   # not "cr", the cache reads
            if skip_first and st.setdefault("first", mid) == mid:
                continue
            st["sum"] = st.get("sum", 0) + new - ids.pop(mid, 0)
            ids[mid] = new
            while len(ids) > 50:
                ids.pop(next(iter(ids)))
    return st.get("sum", 0)


def brief(path):
    """Text of a transcript's first user message."""
    with open(path, "rb") as f:
        for raw in f:
            try:
                m = json.loads(raw.decode("utf-8", "ignore")).get("message") or {}
            except (ValueError, AttributeError):
                continue
            if m.get("role") == "user":
                c = m.get("content")
                return c if isinstance(c, str) else "\n".join(str(b.get("text", "")) for b in c or [] if isinstance(b, dict))
    return ""


def folder(home):
    d = os.path.join(home, "_harness", "cap_gate")
    if os.path.islink(d):
        raise OSError("state folder is a link")
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            r = json.load(f)
        return r if isinstance(r, dict) else {}
    except (OSError, ValueError):
        return {}


def save(path, rec):
    tmp = "%s.%d" % (path, os.getpid())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(rec, f)
    os.replace(tmp, path)


def mode(home, now):
    cfg = load(os.path.join(home, "_harness", "config.json"))
    c = ((cfg.get("gates") or {}).get("cap_gate") or {}) if isinstance(cfg.get("gates"), dict) else {}
    if c.get("mode") in ("off", "enforce", "observe") and not c.get("observe_until"):
        return c["mode"]
    if c.get("mode") == "off":
        return "off"
    if c.get("observe_until"):
        return "observe" if time.strftime("%Y-%m-%d", time.localtime(now)) <= str(c["observe_until"]) else "enforce"
    mark = os.path.join(folder(home), "first_seen.json")
    first = load(mark).get("t")
    if not first:
        first = now
        save(mark, {"t": now})
    return "observe" if now - first < OBSERVE_DAYS * 86400 else "enforce"


def sweep(d, now):
    """Removes this gate's own per-chat count files older than STALE_S (temporary state, not records)."""
    for fn in os.listdir(d):
        p = os.path.join(d, fn)
        if fn.endswith(".json") and fn != "first_seen.json" and not os.path.islink(p) and now - os.path.getmtime(p) > STALE_S:
            os.remove(p)


def pre(p, home, now):
    inp = p.get("tool_input") or {}
    if p.get("tool_name") not in TOOLS or parse_cap(inp.get("prompt")) is not None:
        return None
    m = mode(home, now)
    if m == "off":
        return None
    sweep(folder(home), now)
    fd = os.open(os.path.join(folder(home), "log.jsonl"), os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": int(now), "session": str(p.get("session_id"))[:64], "label": str(inp.get("description") or "")[:60], "refused": m == "enforce"}) + "\n")
    if m != "enforce":
        return None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason":
            "Cap gate: this brief has no token cap. Add its own line, for example \"cap: 30k\" (new tokens: output, uncached input and "
            "cache writes, not counting the preload; real helpers often run 30k to 150k), then launch again."}}


def message(used, cap, sub):
    pct = used * 100 // cap
    head = "Cap gate: about %dk of the %dk cap used (%d%%, counted by script). " % (used // 1000, cap // 1000, pct)
    if pct < 100:
        return head + "Plan the stop now; finish or hand back before the cap."
    if sub:
        return head + "Stop line passed: stop here and return what you have, saying what is not done."
    return head + "Stop line passed: stop work, tell whoever set the cap what is done, and ask before spending more."


def post(p, home, now):
    sid, aid = str(p.get("session_id") or ""), str(p.get("agent_id") or "")
    tp = str(p.get("transcript_path") or "")
    if not ID.match(sid) or (aid and not ID.match(aid)) or not tp:
        return None
    state = os.path.join(folder(home), "%s%s.json" % (sid, "." + aid if aid else ""))
    st = load(state)
    armed_at = st.get("t")
    if aid:
        path = tp if "/subagents/" in tp else os.path.join(os.path.dirname(tp), sid, "subagents", "agent-%s.jsonl" % aid)
        if "cap" not in st:
            st["cap"] = parse_cap(brief(path)) or 0
            if st["cap"]:
                import subagent_cap
                subagent_cap.write_cap(home, sid, "agent-" + aid, "brief cap", st["cap"])
    else:
        path = tp
        tool = str(p.get("tool_name", ""))
        if tool.endswith("harness_send") and st.get("cap"):
            m = MSG_ID.search("\n".join(strings(p.get("tool_response"))))
            if m:
                st["own_ids"] = (list(st.get("own_ids") or []) + [m.group(1)])[-20:]
        if tool.endswith("harness_inbox"):
            caps = inbox_caps("\n".join(strings(p.get("tool_response"))))
            if caps:
                mid, new = caps[-1]
                old = int(st.get("cap") or 0)
                ok, why = (True, "") if not old or (new and new <= old) else raise_ok(home, st, mid)
                if ok:
                    keep = list(st.get("own_ids") or [])
                    setter = st.get("setter") if old else None
                    if not old and mid:                          # arming: remember who set the cap (the valve's "setter")
                        a = {}
                        ledger_vias(home, [mid], a)
                        setter = a.get(mid)
                    st = {"cap": new, "off": os.path.getsize(path), "t": now, "own_ids": keep, "setter": setter}
                    armed_at = load(state).get("t")
                else:
                    fd = os.open(os.path.join(folder(home), "deny_log.jsonl"), os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
                    with os.fdopen(fd, "a", encoding="utf-8") as f:
                        f.write(json.dumps({"t": int(now), "session": sid[:64], "raise_ignored": why, "msg": mid}) + "\n")
        if st.get("cap") and now - st.get("t", now) > ARMED_S:
            st["cap"] = 0
    cap, out = st.get("cap"), None
    if cap and mode(home, now) != "off":
        used = count(path, st, bool(aid))
        pct = used * 100 // cap
        step = 0 if pct < WARN else 1 if pct < 100 else 2 + (pct - 100) // STEP
        st["used"], st["pct"] = used, pct
        if step > st.get("step", 0):
            st["step"] = step
            out = {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": message(used, cap, bool(aid))}}
    if (aid or st) and load(state).get("t") == armed_at:   # a parallel call armed meanwhile: its record stands
        save(state, st)
    return out


def main(argv):
    try:
        payload = json.load(sys.stdin)
        home = os.environ.get("HARNESS_HOME") or os.path.join(os.path.expanduser("~"), "Claude", "Projects", "Exchange")
        if os.path.isdir(os.path.join(home, "_harness")):
            out = {"pre": pre, "post": post, "gate": gate}[argv[0]](payload, home, time.time())
            if out:
                print(json.dumps(out))
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
