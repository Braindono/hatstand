# VENDORED (0.27.6) from the harness-ops Hub data tool hd_regedit.py, source sha256 0adc8fe989d9e08704c99176482c7c7926889b2db39b8040e68f7412ac602e7f. Reviewed with the plugin release; never loaded from Exchange. Change it only through a release.
"""hd_regedit: edits rows of the registry (collections.json) as the guarded collection "_registry" (spec rule 10; critic b).
Only guru, secretary and envoy (agent or MCP callers, never scripts) may write. Each registry row carries "_v"; writes need "if_v",
merge fields like put (null removes a field), refuse changes to "name", take the "_registry" lock, write atomically and log to
_changes/_registry.jsonl. New collections are added with if_v 0 and a name matching [a-z_]{1,40}.
Known fields are type-checked (critic m-7411c0d34773 3): main is cloud or local; readers, writers and cloud_writers are lists of role
names; owner is a role name or ""; status, group and notes are strings; schema is an object or null. Each row gets a _seq; a crash
between the file rename and the log append is repaired on the next registry write (as for collections).
Interface: put(root, reg_path, rows, caller) -> {ok, written, refused}. Depends on: hd_store, hd_lock, hd_log, hd_registry."""
import json, os, re, time
import hd_lock, hd_log, hd_registry, hd_store

NAME = "_registry"
ROLE = re.compile(r"^[a-z][a-z-]{0,40}$")
LISTS = ("readers", "writers", "cloud_writers")


def _field_errors(k, v):
    if k == "main":
        return [] if v in ("cloud", "local") else ["main must be cloud or local"]
    if k in LISTS:
        return [] if isinstance(v, list) and all(isinstance(r, str) and ROLE.match(r) for r in v) else ["%s must be a list of role names" % k]
    if k == "owner":
        return [] if v == "" or (isinstance(v, str) and ROLE.match(v)) else ["owner must be a role name or empty"]
    if k in ("status", "group", "notes", "id_field"):
        return [] if isinstance(v, str) else ["%s must be text" % k]
    if k in ("schema",):
        return [] if isinstance(v, dict) else ["schema must be an object (null removes it)"]
    if k in ("owner_confirmed", "on_disk"):
        return [] if isinstance(v, bool) else ["%s must be true or false" % k]
    if k == "retention":
        ok = v in ("keep_all", "tbd") or (isinstance(v, dict) and isinstance(v.get("field"), str) and
                                          (isinstance(v.get("older_than_days"), int) or isinstance(v.get("values"), list)))
        return [] if ok else ["retention must be keep_all, tbd, {field, older_than_days} or {field, values}"]
    return []


def put(root, reg_path, rows, caller):
    if caller.how == "script" or caller.role not in hd_registry.REGISTRY_WRITERS:
        return {"ok": False, "error": "only guru, secretary or envoy may edit the registry"}
    written, refused = [], []
    with hd_lock.locked(root, NAME):
        with open(reg_path, encoding="utf-8") as fh:
            doc = json.load(fh)
        by = {c["name"]: c for c in doc.get("collections", [])}
        rows_as = [dict(c, id=c["name"]) for c in doc.get("collections", []) if "_seq" in c]
        hd_log.repair(root, NAME, rows_as)                  # heal a crash between an earlier rename and its log line
        seq = max([hd_log.last_seq(root, NAME)] + [c["_seq"] for c in rows_as])
        log = []
        for x in rows if isinstance(rows, list) else []:
            rid = x.get("id") if isinstance(x, dict) else None
            data = x.get("data") if isinstance(x, dict) else None
            if rid == "_script_writers":                    # the top-level {script: [collections]} map, same version rule
                have = doc.get("_script_writers_v", 0)
                why = [] if x.get("if_v") == have else ["if_v must be the _v you read (%s)" % have]
                if not isinstance(data, dict):
                    why.append("data must be an object")
                else:
                    for k, v in data.items():
                        if not hd_registry.NAME.match(k) or not (v is None or (isinstance(v, list) and all(c in by for c in v))):
                            why.append("%s: a script name [a-z_] with a list of registry collections (null removes it)" % k)
                if why:
                    refused.append({"id": rid, "reasons": why}); continue
                sw = doc.setdefault("script_writers", {})
                for k, v in data.items():
                    sw.pop(k, None) if v is None else sw.__setitem__(k, v)
                doc["_script_writers_v"] = have + 1
                seq += 1
                written.append({"id": rid, "_v": have + 1})
                log.append({"seq": seq, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "by": caller.who,
                            "how": caller.how, "op": "put", "id": rid, "v": have + 1})
                continue
            old = by.get(rid)
            have = (old or {}).get("_v", 0) if old else 0
            why = []
            if not isinstance(rid, str) or not hd_registry.NAME.match(rid):
                why.append("name must match [a-z_]{1,40}")
            if not isinstance(data, dict):
                why.append("data must be an object")
            else:
                if "name" in data and data["name"] != rid:
                    why.append("a collection is never renamed here")
                for k, v in data.items():
                    if v is not None and not k.startswith("_"):
                        why += _field_errors(k, v)
            if "if_v" not in (x or {}) or x.get("if_v") != have:
                why.append("if_v must be the _v you read (%s)" % have)
            if why:
                refused.append({"id": rid, "reasons": why}); continue
            row = dict(old or {"name": rid, "main": "cloud", "schema": None, "readers": [], "writers": [], "cloud_writers": []})
            for k, v in data.items():
                if k.startswith("_"):
                    continue
                if v is None:
                    row.pop(k, None)
                else:
                    row[k] = v
            row["_v"] = have + 1
            seq += 1
            row["_seq"] = seq
            if old:
                by[rid].clear(); by[rid].update(row)
            else:
                doc.setdefault("collections", []).append(row); by[rid] = row
            written.append({"id": rid, "_v": have + 1})
            log.append({"seq": seq, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "by": caller.who, "how": caller.how,
                        "op": "put", "id": rid, "v": have + 1})
        if log:
            d = os.path.dirname(reg_path)
            tmp = os.path.join(d, ".collections.json.%d.tmp" % os.getpid())
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(doc, fh, indent=1, ensure_ascii=False); fh.write("\n"); fh.flush(); os.fsync(fh.fileno())
            if os.path.islink(reg_path):
                os.remove(tmp); return {"ok": False, "error": "collections.json is a symlink"}
            os.replace(tmp, reg_path)
            hd_log.append(root, NAME, log)
    return {"ok": not refused, "written": written, "refused": refused}
