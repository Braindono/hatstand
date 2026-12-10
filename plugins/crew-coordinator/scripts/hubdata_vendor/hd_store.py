# VENDORED (0.27.6) from the harness-ops Hub data tool hd_store.py, source sha256 548155b2b63294a63324927bf2de6d7860369466c27c27308d6bc0c5d0a04d62. Reviewed with the plugin release; never loaded from Exchange. Change it only through a release.
"""hd_store: safe file I/O for hub_data (spec rules 6, 8). Rows are one JSON object per line: {"id", "data", "_v", "_updated", "_by",
"_seq"} (the step-2 export's {"id", "data"} lines read as _v 1, _seq 0). Every file is opened with O_NOFOLLOW; temp files use
O_CREAT|O_EXCL in the same folder; folders are lstat-checked (a real directory owned by this user). Archive, never delete.
Interface: safe_dir(path) -> path; read(path) -> [row]; write(path, rows) (atomic); append(path, rows) (fsynced);
live(root, c) -> {id: row}; archived(root, c) -> {id: row}; paths(root, c) -> (live, archive). Depends on: stdlib."""
import json, os, stat, uuid


def safe_dir(path, create=True):
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        if not create:
            raise
        try:
            os.mkdir(path, 0o700)
        except FileExistsError:                              # another process made it first
            pass
        st = os.lstat(path)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        raise PermissionError("%s is not a plain folder of this user (symlink or foreign owner)" % os.path.basename(path))
    return path


def paths(root, c):
    safe_dir(root, create=False)
    return os.path.join(root, c + ".jsonl"), os.path.join(safe_dir(os.path.join(root, "_archive")), c + ".jsonl")


def read(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return []
    out = []
    with os.fdopen(fd, encoding="utf-8") as fh:
        for line in fh:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and isinstance(r.get("id"), str):
                r.setdefault("_v", 1); r.setdefault("_seq", 0)
                out.append(r)
    return out


def _dedupe(rows):
    best = {}
    for r in rows:                                           # the newest copy of an id wins (crash duplicates, spec d)
        k = r["id"]
        if k not in best or (r["_seq"], r["_v"]) >= (best[k]["_seq"], best[k]["_v"]):
            best[k] = r
    return best


def live(root, c):
    lp, ap = paths(root, c)
    rows, arch = _dedupe(read(lp)), _dedupe(read(ap))
    return {k: r for k, r in rows.items() if not (k in arch and arch[k]["_seq"] >= r["_seq"] and arch[k]["_seq"] > 0)}


def archived(root, c):
    return _dedupe(read(paths(root, c)[1]))


def _fsync_dir(d):
    fd = os.open(d, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write(path, rows):
    d = os.path.dirname(path)
    tmp = os.path.join(d, ".%s.%s.tmp" % (os.path.basename(path), uuid.uuid4().hex))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
            fh.flush(); os.fsync(fh.fileno())
        if os.path.islink(path):
            raise PermissionError("%s is a symlink" % os.path.basename(path))
        os.replace(tmp, path)
        _fsync_dir(d)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def append(path, rows):
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
        fh.flush(); os.fsync(fh.fileno())
