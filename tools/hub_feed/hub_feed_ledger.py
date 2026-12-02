"""hub_feed_ledger: incremental reader of the harness event ledger (events.jsonl).
Interface: read_new(path, offset) -> (events, new_offset). Skips a partial last line, bad lines and
non-object lines; never resets (run() decides, using anchor()/anchor_ok()). Depends on: stdlib only. No model, no network."""
import json, os


def read_new(path, offset=0):
    if not os.path.exists(path):
        return [], 0
    if os.path.getsize(path) < offset:          # shrink is handled by the caller (run), never here
        return [], offset
    events = []
    with open(path, "rb") as f:
        f.seek(offset)
        while True:
            line = f.readline()
            if not line:
                break
            if not line.endswith(b"\n"):      # partial write: stop before it
                break
            offset += len(line)
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if isinstance(e, dict):               # a line that is valid JSON but not an object is skipped
                events.append(e)
    return events, offset


def signature(path):
    """(inode, sha1 of first line): changes when the ledger is replaced or rewritten from the top."""
    import hashlib
    try:
        st = os.stat(path)
        with open(path, "rb") as f:
            first = f.readline(65536)
        return [st.st_ino, hashlib.sha1(first).hexdigest()[:16]]
    except OSError:
        return None


def anchor(path, offset, max_back=4 << 20):
    """[start, sha1] of the last complete line that ends at `offset` (None if offset is 0)."""
    import hashlib
    if offset <= 0:
        return None
    with open(path, "rb") as f:
        back = 65536
        while True:
            lo = max(0, offset - back)
            f.seek(lo)
            buf = f.read(offset - lo)
            body = buf[:-1]                       # drop the trailing newline
            i = body.rfind(b"\n")
            if i >= 0 or lo == 0 or back >= max_back:
                start = lo + i + 1 if i >= 0 else lo
                return [start, hashlib.sha1(buf[start - lo:]).hexdigest()[:16]]
            back *= 4


def anchor_ok(path, offset, saved):
    """True if the file still holds, at saved start, the same last consumed line."""
    if not saved:
        return offset == 0
    try:
        return os.path.getsize(path) >= offset and anchor(path, offset) == saved
    except OSError:
        return False
