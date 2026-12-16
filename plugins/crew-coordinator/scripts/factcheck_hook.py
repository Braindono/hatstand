"""factcheck_hook.py: the hook-facing side of the pre-send fact check (spec 2026-12-11_presend-fact-check-SPEC.md rev 1).
The curator wires evaluate() into harness.py's hook dispatcher (beside idcheck), which already knows the session's role and logs events.
Rules:
- harness_send to the operator: hold once per session and thread.
- Stop of an operator-facing role: ask for one correction step; row 6 is observe-only there.
- Sends to peers: observe only.
- URGENT, priority high, or stop_hook_active: never held, only logged.
- Any checker exception: allow, and count a checker error.
Interface:
- evaluate(event, text, role, to, priority, thread, session, state_dir, view, cfg=None) -> {"action", "lines", "counts"}.
  action is "allow" | "hold" | "warn" | "log".
- render(event, result) -> hook JSON string or "".
- load_cfg(path) -> dict.
- error_tally(state_dir, day) -> True exactly when the 6th error of the day is counted (the dispatcher then mails role:curator once).
CLI, a dry run on stdin text: python3 factcheck_hook.py check --events PATH.
Depends on: factcheck, ledger_view; stdlib."""
import argparse
import datetime
import hashlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import factcheck  # noqa: E402
import ledger_view  # noqa: E402

DEFAULTS = {"roles": ["envoy", "guru", "secretary"], "mode": "warn", "number_list_max": 5, "errors_per_day_mail": 5}
EVENTS = None                       # the caller passes the ledger path; no machine path in shipped files (curator 0.27.7)


def load_cfg(path=None, section=None):
    """DEFAULTS overlaid by `section` (the harness config's "factcheck" dict), else by the "factcheck" key of the JSON file at
    `path`; a missing or bad source gives DEFAULTS."""
    cfg = dict(DEFAULTS)
    if isinstance(section, dict):
        cfg.update(section)
        return cfg
    if path:
        try:
            with open(path, encoding="utf-8") as f:
                cfg.update((json.load(f) or {}).get("factcheck") or {})
        except (OSError, ValueError, AttributeError):
            pass
    return cfg


def _urgent(text, priority):
    first = str(text or "").lstrip().split("\n", 1)[0]
    return priority == "high" or first.upper().startswith("URGENT") or "[urgent]" in str(text or "").lower()


HOLD_TTL = 3600


def _hold_key(thread, text):
    """critic N2: a new-thread send is keyed on its first line, so two different new messages never share a mark."""
    return thread or "new:" + hashlib.sha256(str(text or "").lstrip().split("\n", 1)[0].encode()).hexdigest()[:12]


def _hold_path(state_dir, session, thread):
    return os.path.join(state_dir, "factcheck-held-%s" % hashlib.sha256(("%s|%s" % (session, thread)).encode()).hexdigest()[:16])


def _clear_hold(state_dir, session, thread):
    try:
        os.remove(_hold_path(state_dir, session, thread))
    except OSError:
        pass


def _held_before(state_dir, session, thread):
    """True when this session already held a send on this thread; the mark is then cleared (one hold, then the next send passes)."""
    path = _hold_path(state_dir, session, thread)
    if os.path.exists(path) and time.time() - os.path.getmtime(path) > HOLD_TTL:
        os.remove(path)                                          # a held message never resent: the stale mark expires
    if os.path.exists(path):
        os.remove(path)
        return True
    with open(path, "w") as f:
        f.write(datetime.datetime.utcnow().isoformat())
    return False


def error_tally(state_dir, day=None):
    day = day or datetime.date.today().isoformat()
    path = os.path.join(state_dir, "factcheck-errors-%s" % day)
    n = 0
    try:
        with open(path) as f:
            n = int(f.read().strip() or 0)
    except (OSError, ValueError):
        pass
    n += 1
    with open(path, "w") as f:
        f.write(str(n))
    return n == DEFAULTS["errors_per_day_mail"] + 1


def _counts(cl, lines):
    c = {"claims": len(cl), "listed": len(lines)}
    for row, _ in lines:
        c["row%d" % row] = c.get("row%d" % row, 0) + 1
    return c


def evaluate(event, text, role, to, priority, thread, session, state_dir, view, cfg=None, stop_hook_active=False):
    """event: "pre" (harness_send) or "stop" (final reply). The result's lines are only for the agent; logs take counts."""
    cfg = cfg or DEFAULTS
    try:
        operator_send = event == "pre" and "operator" in ([to] if isinstance(to, str) else list(to or []))
        if event == "stop" and role not in cfg["roles"]:
            return {"action": "allow", "lines": [], "counts": {}}
        thread = _hold_key(thread, text)
        cl = factcheck.claims(text)
        lines = factcheck.check(cl, view)
        counts = _counts(cl, lines)
        if event == "stop":
            lines = [x for x in lines if x[0] != 6]              # critic N3: row 6 is observe-only in chat
        if not lines:
            if event == "pre":
                _clear_hold(state_dir, session, thread)          # a clean send ends the hold cycle for the thread
            return {"action": "allow", "lines": [], "counts": counts}
        if cfg.get("mode") == "observe" or (event == "pre" and not operator_send) or _urgent(text, priority) or stop_hook_active:
            return {"action": "log", "lines": [], "counts": counts}
        if event == "pre":
            if _held_before(state_dir, session, thread):
                counts["sent_unfixed"] = 1
                return {"action": "log", "lines": [], "counts": counts}
            return {"action": "hold", "lines": [l for _, l in lines], "counts": counts}
        return {"action": "warn", "lines": [l for _, l in lines], "counts": counts}
    except Exception:
        try:
            counts = {"checker_error": 1, "mail_curator": error_tally(state_dir)}
        except OSError:
            counts = {"checker_error": 1}
        return {"action": "allow", "lines": [], "counts": counts}


HEAD = "Fact check (%d item%s) before this reaches him. Fix each, or mark it (unchecked); the next send goes through as it is:\n"


def render(event, result):
    if result["action"] not in ("hold", "warn") or not result["lines"]:
        return ""
    reason = HEAD % (len(result["lines"]), "" if len(result["lines"]) == 1 else "s") + "\n".join("- " + l for l in result["lines"])
    if event == "pre":
        return json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}})
    return json.dumps({"decision": "block", "reason": reason.replace("before this reaches him", "in the reply he just saw") +
                       "\nPost one short correction line if anything was wrong; otherwise say nothing more."})


def main(argv=None):
    ap = argparse.ArgumentParser(description="dry run of the fact check on stdin text (no hook, no hold state)")
    ap.add_argument("cmd", choices=["check"])
    ap.add_argument("--events", required=True)
    a = ap.parse_args(argv)
    view = ledger_view.load(a.events)
    for row, line in factcheck.check(factcheck.claims(sys.stdin.read()), view):
        print("row %d: %s" % (row, line))
    return 0


if __name__ == "__main__":
    sys.exit(main())
