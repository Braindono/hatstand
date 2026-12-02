"""mistake_ingest: turns the hook's spool lines into candidate records. Depends on: mistake_pointer, mistake_verify; called from the harness sync (one call site).
Interface: ingest(home, resolve_agent, record_fn, projects_dir=None) -> number filed. resolve_agent(session_id) -> agent id or None;
record_fn(agent, title, body, tags) files one note (the harness's own writer).
Safety: the spool is CLAIMED by an atomic rename (a line the hook appends meanwhile goes to a fresh spool, never lost); every filed line is appended to
mistake_spool.done.jsonl before the next is handled, and lines not yet handled go back to the spool if anything raises; nothing is written through a symlink.
A line is filed only after mistake_verify checks it against the agent's own transcript, found by session id (never a path from the spool): line N is that agent's assistant
line and his quoted words appear in a later user line. Lines that fail go to mistake_spool.rejected.jsonl; lines whose session has no agent yet stay in the spool."""
import glob, hashlib, json, os, time

import mistake_pointer, mistake_verify

FLAGS = os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW
MAX_LINES, BUDGET_S, ORPHAN_AGE, MAX_LOG = 20, 20, 300, 5 << 20      # per sync: at most 20 lines and 20 s; the rest stays in the spool


def _append(path, lines):
    if not lines:
        return
    fd = os.open(path, FLAGS, 0o600)
    try:
        data = "".join(l + "\n" for l in lines).encode("utf-8")
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
    finally:
        os.close(fd)


def _rotate(path):
    try:
        if os.path.getsize(path) > MAX_LOG and not os.path.islink(path):
            os.replace(path, path + ".1")
    except OSError:
        pass


def _recover(spool):
    """Lines of a run that was killed after the claim go back to the spool (older than 5 minutes, never through a symlink)."""
    for w in glob.glob(spool + ".*.work"):
        try:
            if os.path.islink(w) or time.time() - os.lstat(w).st_mtime < ORPHAN_AGE:
                continue
            fd = os.open(w, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, encoding="utf-8") as f:
                _append(spool, f.read().splitlines())
            os.remove(w)
        except OSError:
            pass


def _mark(base, sid, line, quote):
    """One mark per (session, line, quote): a forger cannot replay a real correction under new keys. None when it already exists."""
    d = os.path.join(base, "mistake_seen")
    if os.path.islink(d):
        return None
    os.makedirs(d, exist_ok=True)
    key = hashlib.sha256(("%s|%s|%s" % (sid, line, quote)).encode("utf-8", "replace")).hexdigest()[:24]
    p = os.path.join(d, "ing-" + key)
    try:
        os.close(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600))
    except OSError:
        return None
    return p


def _body(r, path):
    return "\n".join(["Act: %s" % str(r.get("act") or "")[:300].replace("\n", " "), "Found by: operator", "Kind: %s" % (r.get("kind") if r.get("kind") in ("claim", "code") else "claim"),
                      "Operator's words: %s" % str(r.get("quote") or "")[:300].replace("\n", " "), "Cue: %s" % str(r.get("cue") or "")[:20],
                      "Session: %s" % path, "Line: %s%s" % (r.get("line"), " (turn began at %s)" % r["turn_first_line"] if isinstance(r.get("turn_first_line"), int) else ""),
                      "Candidate: filed by the correction hook; the agent adds one description line."])


def ingest(home, resolve_agent, record_fn, projects_dir=None):
    base = os.path.join(home, "_harness")
    spool = os.path.join(base, "mistake_spool.jsonl")
    if os.path.islink(base) or os.path.islink(spool):
        return 0
    _recover(spool)
    if not os.path.isfile(spool):
        return 0
    for name in ("mistake_spool.done.jsonl", "mistake_spool.rejected.jsonl"):
        _rotate(os.path.join(base, name))
    work = "%s.%d.work" % (spool, os.getpid())
    try:
        os.rename(spool, work)                                  # claim: the hook now appends to a new spool file
    except OSError:
        return 0
    lines = open(work, encoding="utf-8").read().splitlines()
    pending, n, t0, handled = list(lines), 0, time.monotonic(), 0
    try:
        for ln in lines:
            if handled >= MAX_LINES or time.monotonic() - t0 > BUDGET_S:
                break                                           # the rest goes back to the spool for the next sync
            handled += 1
            try:
                r = json.loads(ln)
                sid = r["session_id"]
            except (ValueError, KeyError, TypeError):
                pending.pop(0)
                continue                                         # a torn or foreign line is dropped
            agent = resolve_agent(sid)
            if not agent:
                break_keep = pending.pop(0)
                _append(spool, [break_keep])                     # no agent yet: stays for the next sync
                continue
            real = mistake_pointer.find_transcript(sid, projects_dir)
            if not real or not mistake_verify.verify(real, r.get("line"), r.get("act"), r.get("quote")):
                _append(os.path.join(base, "mistake_spool.rejected.jsonl"), [pending.pop(0)])
                continue
            mark = _mark(base, sid, r.get("line"), r.get("quote"))
            if mark is None:                                     # replay of an already filed correction (any key): dropped
                _append(os.path.join(base, "mistake_spool.rejected.jsonl"), [pending.pop(0)])
                continue
            try:
                record_fn(agent, "Correction candidate (%s): %s" % (str(r.get("cue"))[:20], str(r.get("quote") or "")[:70]), _body(r, real), ["mistake", "hindsight", "candidate"])
            except Exception:                                    # a line the harness refuses must not stall the lines behind it
                try:
                    os.remove(mark)
                except OSError:
                    pass
                _append(os.path.join(base, "mistake_spool.rejected.jsonl"), [pending.pop(0)])
                continue
            _append(os.path.join(base, "mistake_spool.done.jsonl"), [pending.pop(0)])
            n += 1
    finally:
        _append(spool, pending)                                  # anything not handled (an exception) goes back
        try:
            os.remove(work)
        except OSError:
            pass
    return n
