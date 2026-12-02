#!/usr/bin/env python3
"""correction_hook: item 1 of the 0.27.1 hotfix. UserPromptSubmit hook script: when his message corrects the agent, files a CANDIDATE mistake record
(spool line) pointing at the agent's previous turn, his words quoted, found_by operator, and tells the agent to add one description line.
Standalone, stdlib only, never takes the ledger lock, never fails the prompt: any error exits 0 with no output. Depends on: correction_cues.
Input (stdin JSON from the host): {session_id, transcript_path, prompt}. Spool: <home>/_harness/mistake_spool.jsonl, one JSON line per candidate:
{ts, session_id, transcript_path, line (1-based line of the agent's previous assistant turn, or null), turn_first_line (where that turn began), kind (code if that turn used a tool that edits or runs, else claim),
act (the first 300 characters of that turn's text, or its tool name), quote, cue, found_by: operator}. The harness turns spool lines into records (mistake_ingest).
Output: {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "..."}} on a hit, nothing otherwise.
One candidate per session and prompt text (hash) so a repeated hook run never files twice."""
import hashlib, json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import correction_cues, mistake_verify

EDITS = {"Bash", "Edit", "Write", "MultiEdit", "NotebookEdit"}
TAIL = 4 << 20


def home():
    e = (os.environ.get("HARNESS_HOME") or "").strip()
    if e:
        return e
    for c in ("~/work/Projects/Exchange", "~/work/Exchange"):
        if os.path.isdir(os.path.expanduser(c)):
            return os.path.expanduser(c)
    return os.path.expanduser("~/work/Projects/Exchange")


def _is_prompt(r):
    """A real user prompt (text), not a tool result."""
    c = (r.get("message") or {}).get("content")
    if isinstance(c, str):
        return True
    return isinstance(c, list) and any(isinstance(x, dict) and x.get("type") == "text" for x in c) and not any(isinstance(x, dict) and x.get("type") == "tool_result" for x in c)


def previous_turn(path):
    """-> (last assistant line, kind, act, first assistant line of that turn), 1-based, or None. One snapshot of the file size is used for both the
    newline count and the 4 MB tail, and a last line without a trailing newline still counts as a line."""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        total = 0
        left = size
        while left > 0:
            chunk = f.read(min(1 << 20, left))
            if not chunk:
                break
            total += chunk.count(b"\n")
            left -= len(chunk)
        f.seek(max(0, size - TAIL))
        data = f.read(min(TAIL, size))
    if not data.endswith(b"\n"):
        total += 1
    lines = data.split(b"\n")
    if lines and lines[-1] == b"":
        lines.pop()
    if size > TAIL:
        lines = lines[1:]
    first_no = total - len(lines) + 1
    last = first = None
    for i in range(len(lines) - 1, -1, -1):
        try:
            r = json.loads(lines[i])
        except ValueError:
            continue
        if not isinstance(r, dict) or r.get("isSidechain"):
            continue
        if r.get("type") == "user" and _is_prompt(r) and last is not None:
            break                                              # the previous turn started after this prompt
        if r.get("type") == "assistant":
            if last is None:
                blocks = ((r.get("message") or {}).get("content")) or []
                tools = [b.get("name", "") for b in blocks if isinstance(b, dict) and b.get("type") == "tool_use"]
                last = (first_no + i, "code" if any(t in EDITS or t.startswith("mcp__") for t in tools) else "claim", mistake_verify.assistant_act(r))
            first = first_no + i
    return (last[0], last[1], last[2], first) if last else None


def run(payload, out_home=None):
    prompt = payload.get("prompt")
    hit = correction_cues.match(prompt)
    sid, path = payload.get("session_id"), payload.get("transcript_path")
    if not hit or not isinstance(sid, str) or not isinstance(path, str) or not os.path.isfile(path):
        return None
    prev = previous_turn(path)
    if not prev:
        return None
    ln, kind, act, first_ln = prev
    key = hashlib.sha256((sid + "|" + str(ln) + "|" + str(prompt)).encode("utf-8", "replace")).hexdigest()[:16]     # the line number lets a repeated correction count
    base = os.path.join(out_home or home(), "_harness")
    seen = os.path.join(base, "mistake_seen")
    if os.path.islink(base) or os.path.islink(seen):
        return None                                           # never write through a symlinked folder
    os.makedirs(seen, exist_ok=True)
    mark = os.path.join(seen, key)
    if os.path.lexists(mark):
        return None
    line = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "session_id": sid, "transcript_path": path, "line": ln, "turn_first_line": first_ln, "kind": kind, "act": act,
            "quote": hit["quote"], "cue": hit["cue"], "found_by": "operator", "key": key}
    sp = os.path.join(base, "mistake_spool.jsonl")
    if os.path.exists(sp) and os.path.getsize(sp) > (2 << 20):
        return None                                           # a flooded spool takes no more until the harness drains it
    fd = os.open(sp, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    try:
        os.write(fd, (json.dumps(line) + "\n").encode("utf-8"))
    finally:
        os.close(fd)
    os.close(os.open(mark, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600))
    return ("A correction candidate was filed for your previous turn (%s line %d), his words quoted: \"%s\". The harness made the record; you add one line: "
            "what you did, quoting your own words or command, then whether the rule or fact was in front of you (visible) or not (hindsight). "
            "Use harness_record kind=note tags=[mistake, visible|hindsight] with 'Act:', 'Found by: operator', 'Kind: %s'. Do not argue the candidate away." %
            (os.path.basename(path), ln, hit["quote"][:200], kind))


def main(stdin=None):
    try:
        payload = json.loads((stdin or sys.stdin).read() or "{}")
        ctx = run(payload) if isinstance(payload, dict) else None
        if ctx:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": ctx}}))
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
