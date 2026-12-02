"""attach_state: which operation makes the next Hub attach a REAL publish. Depends on: stdlib.
Interface: next_op(state_path) -> {"op": "add"|"remove", "marker": "attach-noop.txt", "publish": {...arguments to give publish_files...}}; record(state_path, op) stores the
operation that actually succeeded. CLI: python3 attach_state.py next   (prints the JSON). State: <home>/_harness/attach_state.json {"present": bool, "at": iso}.
The marker toggles every restore (add when absent, remove when present) so each attach changes the artifact; a publish that returns unchanged:true is a failed step (attach_hook).
The state changes only through the hook's reading of a successful publish, never through the agent's say-so.
0.28 fix (ops-coder 11-26, design-system m-576298d903cb): the state is only a hint. The hook writes it only when config attach_messages is
true (0.27.2 log-only default) and never runs for cloud or Cowork publishes, so it went stale ("add" while the marker was live). The live
file list decides: `attach_state.py next --listed yes|no` (is attach-noop.txt in the Hub's published files?) gives the op from the artifact
itself; plain `next` returns the state's guess with basis "state" and a "check" line telling the agent to list the files first."""
import datetime, json, os, sys, tempfile

MARKER = "attach-noop.txt"
STATE = os.path.join(os.environ.get("HARNESS_HOME") or os.path.join(os.path.expanduser("~"), "Claude", "Projects", "Exchange"), "_harness", "attach_state.json")   # 0.27.2: the harness home wins


def present(state_path=STATE):
    try:
        return json.load(open(state_path)).get("present") is True
    except (OSError, ValueError, AttributeError):
        return False


def next_op(state_path=STATE, listed=None):
    """listed: True/False from the Hub's live file listing (authoritative); None falls back to the state file's guess."""
    op = _op(present(state_path) if listed is None else listed)
    if listed is None:
        op["basis"] = "state"
        op["check"] = ("unverified guess: list the Hub's published files first (Artifact action list, scope files) and run "
                       "`attach_state.py next --listed yes` if attach-noop.txt is listed, else `--listed no`")
    else:
        op["basis"] = "live listing"
    return op


def _op(is_present):
    if is_present:
        return {"op": "remove", "marker": MARKER, "publish": {"files": [], "remove": [MARKER]}}
    return {"op": "add", "marker": MARKER, "publish": {"files": [{"path": MARKER, "content": "attach %s\n" % datetime.datetime.now().isoformat(timespec="seconds")}], "remove": []}}


def record(state_path, op):
    if op not in ("add", "remove"):
        return
    os.makedirs(os.path.dirname(state_path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".w-", suffix=".tmp", dir=os.path.dirname(state_path))
    with os.fdopen(fd, "w") as f:
        json.dump({"present": op == "add", "at": datetime.datetime.now().isoformat(timespec="seconds")}, f)
    os.replace(tmp, state_path)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["next"]:
        print(json.dumps(next_op()))
    elif len(a) == 3 and a[:2] == ["next", "--listed"] and a[2] in ("yes", "no"):
        print(json.dumps(next_op(listed=a[2] == "yes")))
    else:
        print("usage: attach_state.py next [--listed yes|no]")
        sys.exit(2)
