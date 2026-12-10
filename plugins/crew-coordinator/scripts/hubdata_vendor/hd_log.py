# VENDORED (0.27.6) from the harness-ops Hub data tool hd_log.py, source sha256 15add07a851705c223235d29eb9e78b0fc1186087c89e51a1bf12e3f2b4ab898. Reviewed with the plugin release; never loaded from Exchange. Change it only through a release.
"""hd_log: the append-only change log hub_data/_changes/<c>.jsonl (spec rule 5): {seq, at, by, how, op, id, v}; no row bodies.
Repair (critic B3, m-cba08f9013bb 2-3): rows carry their own _seq (live AND archive); under the collection lock, before any new seq is
assigned, repair() appends entries for every stored _seq above the log's last seq, so a crash between the store write and the log
append heals on the next touch, and a new write can never reuse a seq. Interface: last_seq(root, c); repair(root, c) -> n appended;
append(root, c, entries); since(root, c, seq) -> [entries]. Depends on: hd_store."""
import json, os, time
import hd_store


def _path(root, c):
    return os.path.join(hd_store.safe_dir(os.path.join(root, "_changes")), c + ".jsonl")


def since(root, c, seq):
    return [e for e in _entries(root, c) if e.get("seq", 0) > seq]


def _entries(root, c):
    return _raw(_path(root, c))


def _raw(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return []
    out = []
    with os.fdopen(fd, encoding="utf-8") as fh:
        for line in fh:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if isinstance(e, dict) and isinstance(e.get("seq"), int):
                out.append(e)
    return out


def last_seq(root, c):
    return max([e["seq"] for e in _raw(_path(root, c))] or [0])


def append(root, c, entries):
    if entries:
        hd_store.append(_path(root, c), entries)


def repair(root, c, stored_rows):
    """stored_rows: every row with its _seq, from live and archive (archive rows carry "_archived_at"). Call under the lock."""
    last = last_seq(root, c)
    miss = sorted((r for r in stored_rows if r.get("_seq", 0) > last), key=lambda r: r["_seq"])
    if not miss:
        return 0
    append(root, c, [{"seq": r["_seq"], "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "by": r.get("_by"), "how": "repair",
                      "op": "archive" if r.get("_archived_at") else "put", "id": r["id"], "v": r.get("_v")} for r in miss])
    return len(miss)
