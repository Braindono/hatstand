#!/usr/bin/env python3
"""restore_gate: after a fresh start, a role session cannot edit files or send mail until it has done the start-up steps CORE.md names
(order A block 2; spec 2026-12-11_order-A-blocks-1-2-5-SPEC.md rev 1). Depends on: stdlib only. Never fails a tool: exit 0, prints hook JSON
or nothing.
Commands (hooks.json): `start` (SessionStart), `post` (PostToolUse, every tool), `pre` (PreToolUse, every tool).
Steps, checked in this order:
  0. registered: a harness_register or harness_restore result in this session carried the harness banner ("pass agent=").
  1. read rules/CORE.md, rules/INTENT.md and KNOWLEDGE-MAP.md (by the Read tool, or a Bash command naming the file).
  2. the Hub attach confirmed for THIS session: a line in <home>/_harness/attach_ok.jsonl (written only by attach_hook, from a successful
     publish result) with this session id and a time after the session started.
Who is gated: only a session that started fresh (SessionStart source "startup" or "clear"), in a harness project (cwd under the harness home, its sibling
Code/harness-ops and Code/lucid folders, or config gates.restore_gate.projects), whose first prompt does not start "[scheduled]". Subagents (agent_id) and compacted or resumed
sessions are never gated.
While closed it refuses: Write, Edit, MultiEdit, NotebookEdit; harness_send to anyone but the envoy; harness_record unless kind=note with the
tag "mistake" (so a role can always record its own error). Everything else stays open, so a blocked role can read, register, attach and
tell the envoy. The refusal names exactly what is missing.
Known limits: (a) Bash is not gated (reads and writes can't be told apart reliably); each Bash call while closed is counted, and one that
names attach_state, attach_ok or restore_gate is counted separately as a possible forgery for the weekly review. (b) This guards against
honest forgetting, not a deliberately lying agent: a role that writes attach_ok.jsonl itself through Bash opens its own gate. (c) SendMessage
stays open, so a closed role can still pass content to another session. (d) A Bash command counts as a start-up read only when its first
word is cat, head, tail, sed, less or grep. (e) If the SessionStart hook fails, the session is not gated; pre() logs "no gate state" for an
in-project session with no record, so a broken hook shows (start() records compact and resume starts as skipped, so they are not counted).
Mode: config gates.restore_gate.mode "observe"|"enforce"|"off"; default observe for 3 days from the first gated session, then enforce.
State and log: <home>/_harness/restore_gate/<session>.json and log.jsonl (step names, tool names, counts and times; never file text)."""
import json
import os
import re
import sys
import time

ID = re.compile(r"^[A-Za-z0-9_-]{4,64}\Z")
FILES = ("rules/CORE.md", "rules/INTENT.md", "KNOWLEDGE-MAP.md")
EDIT_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
ENVOY = ("role:envoy", "envoy")
FORGERY = re.compile(r"attach_state|attach_ok|restore_gate")
READERS = ("cat", "head", "tail", "sed", "less", "grep")
OK_TAIL = 256 * 1024
OBSERVE_DAYS = 3


def folder(home):
    d = os.path.join(home, "_harness", "restore_gate")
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


def log(home, rec):
    fd = os.open(os.path.join(folder(home), "log.jsonl"), os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")


def config(home):
    c = load(os.path.join(home, "_harness", "config.json")).get("gates") or {}
    return (c.get("restore_gate") or {}) if isinstance(c, dict) else {}


def default_projects(home):
    """The harness home and the Code/harness-ops and Code/lucid folders beside its Projects folder (no machine path is written here)."""
    ws = os.path.dirname(os.path.dirname(os.path.realpath(home)))
    return [home, os.path.join(ws, "Code", "harness-ops"), os.path.join(ws, "Code", "lucid")]


def in_project(cwd, home):
    roots = config(home).get("projects") or default_projects(home)
    real = os.path.realpath(str(cwd or ""))
    return any(real == r or real.startswith(r + os.sep) for r in (os.path.realpath(os.path.expanduser(x)) for x in roots))


def first_prompt(path):
    try:
        with open(path, "rb") as f:
            for raw in f:
                try:
                    m = json.loads(raw.decode("utf-8", "ignore")).get("message") or {}
                except (ValueError, AttributeError):
                    continue
                if m.get("role") == "user":
                    c = m.get("content")
                    return c if isinstance(c, str) else "\n".join(str(b.get("text", "")) for b in c or [] if isinstance(b, dict))
    except OSError:
        pass
    return ""


def mode(home, now):
    m = config(home).get("mode")
    if m in ("off", "observe", "enforce"):
        return m
    mark = os.path.join(folder(home), "first_seen.json")
    first = load(mark).get("t")
    if not first:
        first = now
        save(mark, {"t": now})
    return "observe" if now - first < OBSERVE_DAYS * 86400 else "enforce"


def _state_path(home, sid):
    return os.path.join(folder(home), sid + ".json")


def start(p, home, now):
    sid = str(p.get("session_id") or "")
    if not ID.match(sid) or p.get("agent_id") or not in_project(p.get("cwd"), home):
        return None
    if p.get("source") not in ("startup", "clear"):
        save(_state_path(home, sid), {"t": now, "skip": str(p.get("source"))[:20]})
        return None
    save(_state_path(home, sid), {"t": now, "reads": [], "registered": False, "transcript": str(p.get("transcript_path") or "")})
    return None


def _strings(v):
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for x in v.values():
            yield from _strings(x)
    elif isinstance(v, list):
        for x in v:
            yield from _strings(x)


def post(p, home, now):
    sid = str(p.get("session_id") or "")
    if not ID.match(sid) or p.get("agent_id"):
        return None
    sp = _state_path(home, sid)
    st = load(sp)
    if not st or st.get("open") or st.get("skip"):
        return None
    name, ti = str(p.get("tool_name") or ""), p.get("tool_input") or {}
    changed = False
    if name == "Bash" and str(ti.get("command") or "").split()[:1] and str(ti.get("command")).split()[0] not in READERS:
        name = "Bash-other"
    if name == "Read" or name == "Bash":
        text = str(ti.get("file_path") or "") if name == "Read" else str(ti.get("command") or "")
        for f in FILES:
            if f not in st["reads"] and (text.endswith("/" + f) if name == "Read" else ("/" + f) in text):
                st["reads"].append(f)
                changed = True
    if re.search(r"harness_(register|restore)\Z", name) and "pass agent=" in "\n".join(_strings(p.get("tool_response"))):
        st["registered"], changed = True, True
    if changed:
        save(sp, st)
    return None


def attached(home, sid, since):
    try:
        with open(os.path.join(home, "_harness", "attach_ok.jsonl"), "rb") as fb:
            fb.seek(0, 2)
            fb.seek(max(0, fb.tell() - OK_TAIL))
            for line in fb.read().decode("utf-8", "ignore").splitlines():
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("session_id") == sid and float(r.get("t") or 0) >= since:
                    return True
    except OSError:
        pass
    return False


def missing(home, sid, st):
    out = [] if st.get("registered") else ["register (harness_register, or /restore)"]
    out += ["read " + f for f in FILES if f not in st.get("reads", [])]
    if not attached(home, sid, float(st.get("t") or 0)):
        out.append("attach the Hub (run `python3 attach_state.py next` and publish exactly that)")
    return out


def refused_kind(name, ti):
    """None when the call stays open while the gate is closed; else a short label of what it is."""
    if name in EDIT_TOOLS:
        return "edit"
    if name.endswith("harness_send"):
        return None if str(ti.get("to") or "").strip().lower() in ENVOY else "send"
    if name.endswith("harness_record"):
        tags = ti.get("tags") or []
        tags = [t.strip() for t in tags.split(",")] if isinstance(tags, str) else tags if isinstance(tags, list) else []
        return None if ti.get("kind") == "note" and "mistake" in tags else "record"
    return None


def pre(p, home, now):
    sid = str(p.get("session_id") or "")
    if not ID.match(sid) or p.get("agent_id"):
        return None
    sp = _state_path(home, sid)
    st = load(sp)
    if not st and in_project(p.get("cwd"), home) and not os.path.exists(sp + ".nolog"):
        log(home, {"t": int(now), "session": sid, "no_gate_state": True})
        open(sp + ".nolog", "w").close()
    if not st or st.get("open") or st.get("exempt") or st.get("skip"):
        return None
    if "scheduled" not in st:
        st["scheduled"] = first_prompt(st.get("transcript") or p.get("transcript_path") or "").lstrip().startswith("[scheduled]")
        if st["scheduled"]:
            st["exempt"] = True
            save(sp, st)
            return None
    need = missing(home, sid, st)
    if not need:
        st["open"] = now
        save(sp, st)
        log(home, {"t": int(now), "session": sid, "opened": True})
        return None
    name, ti = str(p.get("tool_name") or ""), p.get("tool_input") or {}
    if name == "Bash":
        st["bash_closed"] = st.get("bash_closed", 0) + 1
        if FORGERY.search(str(ti.get("command") or "")):
            st["forgery_suspect"] = st.get("forgery_suspect", 0) + 1
            log(home, {"t": int(now), "session": sid, "forgery_suspect": True})
        save(sp, st)
        return None
    kind = refused_kind(name, ti)
    if not kind:
        return None
    m = mode(home, now)
    if m == "off":
        return None
    log(home, {"t": int(now), "session": sid, "tool": name[:60], "kind": kind, "missing": len(need), "refused": m == "enforce"})
    if m != "enforce":
        return None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason":
            "Restore gate: finish the start-up steps first. Missing: " + "; ".join(need) + ". Reading, registering, the Hub attach, "
            "mail to the envoy and mistake notes stay open."}}


def main(argv):
    try:
        payload = json.load(sys.stdin)
        home = os.environ.get("HARNESS_HOME") or os.path.join(os.path.expanduser("~"), "Claude", "Projects", "Exchange")
        if isinstance(payload, dict) and os.path.isdir(os.path.join(home, "_harness")):
            out = {"start": start, "post": post, "pre": pre}[argv[0]](payload, home, time.time())
            if out:
                print(json.dumps(out))
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
