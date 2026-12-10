#!/usr/bin/env python3
# VENDORED (0.27.6) from the harness-ops Hub data tool hubdata.py, source sha256 6246a8c5f614afd607fbc61e2cd9d4fce3cfb92d00003217e06a54e7d213f4b6. Reviewed with the plugin release; never loaded from Exchange. Change it only through a release.
"""hubdata: the one way agents and scripts read and write Hub data (D-4dae1 step 3; spec hub_data/2026-12-08_data-tool-spec.md rev 2,
critic CLEAR m-cba08f9013bb). Files: hub_data/<c>.jsonl (rows {"id", "data", "_v", "_updated", "_by", "_seq"}), _archive/<c>.jsonl,
_changes/<c>.jsonl, _locks/. The registry (collections.json) says who may read or write, the schema, retention and "main".
Caller (never self-asserted): Caller.mcp(role) for the harness op; Caller.agent(id) resolves the role with `harness.py whoami`;
Caller.script(name) only when env HUBDATA_SCRIPT equals name, and only for that script's script_writers collections.
TRUST: nothing here is authentication; agent ids are self-declared on every harness tool. The harness op (harness_admin op=data,
curator m-262126d773d4) is the agents' write path: it takes the role from the live registration and refuses another chat's id when
its host session has its own agent; where the host id is unknown it is a mistake guard like the CLI. --agent and HUBDATA_SCRIPT are
mistake guards (short ids are public; critic m-7411c0d34773 2). The CLI is for scripts and reads. The harness server runs a vendored
copy of these modules (sha in each header): a change here needs a curator re-vendor and release.
Writes: put MERGES data fields (null or "drop", a list of field names, removes a field); replace writes the whole row and refuses
unless every stored field is present in data or named in drop (so a filtered read can never wipe fields), and refuses _partial rows; agents must give "if_v" (the _v they read, 0 for a new id); only scripts may omit it. While a
collection's main is "cloud", reads serve the step-2 export and every write is refused. Collection "_registry" edits collections.json
rows (guru, secretary, envoy only), with the same lock, version and change log.
Interface: get(c, id, caller); list(c, caller, where=None, fields=None, limit=None, archived=False); put(c, rows, caller);
replace(c, rows, caller); archive(c, ids, caller); changes(c, since, caller); sweep(c, caller). Each returns a dict.
CLI: hubdata.py <verb> <collection> (--agent ID | --script NAME) [--id X] [--json ROWS] [--where JSON] [--fields a,b] [--limit N]
[--since N] [--archived]   prints JSON; exit 0 ok, 1 refused. Depends on: hd_registry, hd_schema, hd_store, hd_lock, hd_log."""
import argparse, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hd_lock, hd_log, hd_regedit, hd_registry, hd_schema, hd_store  # noqa: E402

ROOT = os.path.dirname(HERE)
META = ("_v", "_updated", "_by", "_seq", "_partial", "_archived_at")
LIMIT = {"mcp": 50, "agent": 200, "script": 200}
CLOUD_NOTE = "not cut over yet; the cloud copy is the main one (this is the step-2 export, read-only)"


class Refused(Exception):
    pass


class Caller:
    def __init__(self, role, how, who):
        self.role, self.how, self.who = role, how, who

    @classmethod
    def mcp(cls, role, agent=None):
        return cls(role, "mcp", agent or role)

    @classmethod
    def agent(cls, agent_id, run=None):
        role = hd_registry.role_of(agent_id, run)
        if not role:
            raise Refused("unknown harness agent id %r (pass your short id; roles are never self-asserted)" % agent_id)
        return cls(role, "agent", agent_id)

    @classmethod
    def script(cls, name):
        if not name or os.environ.get("HUBDATA_SCRIPT") != name:
            raise Refused("--script %r needs HUBDATA_SCRIPT=%s set by its scheduled job" % (name, name))
        return cls(None, "script", name)


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class Hub:
    def __init__(self, root=ROOT, registry=None):
        self.root = root
        self.reg_path = registry or os.path.join(root, "collections.json")

    def reg(self):
        return hd_registry.load(self.reg_path)

    # ---- checks
    def _readable(self, c, caller):
        reg = self.reg()
        if not reg.get(c):
            raise Refused("unknown collection %r (not in the registry)" % c)
        ok = reg.may_read(c, caller.role) or (caller.how == "script" and reg.script_may_write(caller.who, c))
        if not ok:
            raise Refused("role %s may not read %s" % (caller.role, c))
        return reg

    def _writable(self, c, caller):
        reg = self.reg()
        if not reg.get(c):
            raise Refused("unknown collection %r (not in the registry)" % c)
        if caller.how == "script":
            if not reg.script_may_write(caller.who, c):
                raise Refused("script %s is not in script_writers for %s" % (caller.who, c))
        elif not reg.may_write(c, caller.role):
            raise Refused("role %s may not write %s" % (caller.role, c))
        if reg.main(c) != "local":
            raise Refused("%s: %s; writes wait for cutover" % (c, CLOUD_NOTE))
        return reg

    # ---- reads
    def get(self, c, rid, caller):
        reg = self._readable(c, caller)
        r = hd_store.live(self.root, c).get(rid)
        out = {"ok": True, "row": r}
        if reg.main(c) != "local":
            out["note"] = CLOUD_NOTE
        return out

    def list(self, c, caller, where=None, fields=None, limit=None, archived=False):
        reg = self._readable(c, caller)
        src = hd_store.archived(self.root, c) if archived else hd_store.live(self.root, c)
        rows = [r for r in src.values() if all((r.get("data") or {}).get(k) == v for k, v in (where or {}).items())]
        rows.sort(key=lambda r: r["id"])
        n = min(int(limit or LIMIT[caller.how]), 1000)
        out = []
        for r in rows[:n]:
            if fields:
                r = dict(r, data={k: v for k, v in (r.get("data") or {}).items() if k in fields}, _partial=True)
            out.append(r)
        res = {"ok": True, "rows": out, "total": len(rows), "more": len(rows) > n}
        if reg.main(c) != "local":
            res["note"] = CLOUD_NOTE
        return res

    # ---- writes
    def _repair(self, c):
        """Under the lock, before any new seq (critic 3): finish a half-done archive and heal the log."""
        lp, ap = hd_store.paths(self.root, c)
        raw, arch = hd_store._dedupe(hd_store.read(lp)), hd_store.archived(self.root, c)
        stale = [k for k, r in raw.items() if k in arch and arch[k]["_seq"] >= r["_seq"] and arch[k]["_seq"] > 0]
        if stale:
            hd_store.write(lp, [r for k, r in sorted(raw.items()) if k not in stale])
        hd_log.repair(self.root, c, list(hd_store.live(self.root, c).values()) + list(arch.values()))
        return max([r["_seq"] for r in list(raw.values()) + list(arch.values())] + [hd_log.last_seq(self.root, c)])

    def _write(self, c, rows, caller, mode):
        reg = self._writable(c, caller)
        schema = (reg.get(c) or {}).get("schema")
        seen = set((reg.get(c) or {}).get("fields_seen") or [])
        refused, written, warnings = [], [], []
        if not isinstance(rows, list):
            raise Refused("rows must be a list")
        with hd_lock.locked(self.root, c):
            seq = self._repair(c)
            cur = hd_store.live(self.root, c)
            new = dict(cur)
            log = []
            for x in rows:
                rid = (x or {}).get("id") if isinstance(x, dict) else None
                why = []
                if not isinstance(rid, str) or not rid or len(rid) > 200:
                    refused.append({"id": rid, "reasons": ["id must be a string of 1-200 characters"]}); continue
                if mode == "replace" and x.get("_partial"):                  # checked BEFORE tool fields are stripped (critic 1)
                    refused.append({"id": rid, "reasons": ["this row came from a field-filtered list; replace needs the whole row"]}); continue
                old = cur.get(rid)
                have = old["_v"] if old else 0
                if "if_v" in x:
                    if x["if_v"] != have:
                        why.append("version conflict: you read _v %s, it is now %s (read again)" % (x["if_v"], have))
                elif caller.how != "script":
                    why.append('agents must pass "if_v" (the _v you read, 0 for a new id)')
                data = x.get("data") if isinstance(x.get("data"), dict) else None
                drop = x.get("drop", [])
                if data is None:
                    why.append("data must be an object")
                if not isinstance(drop, list) or not all(isinstance(k, str) for k in drop):
                    why.append('"drop" must be a list of field names')
                elif mode == "replace" and old and data is not None:
                    lost = sorted(set(old.get("data") or {}) - set(data) - set(drop))
                    if lost:
                        why.append("replace would remove %s; send them or name them in drop" % ", ".join(lost[:10]))
                if why:
                    refused.append({"id": rid, "reasons": why}); continue
                data = {k: v for k, v in data.items() if k not in META}
                if mode == "put" and old:
                    merged = dict(old.get("data") or {})
                    merged.update(data)
                    for k in [k for k, v in data.items() if v is None] + drop:
                        merged.pop(k, None)
                else:
                    merged = {k: v for k, v in data.items() if v is not None}
                why = hd_schema.limits(merged) + hd_schema.check(merged, schema)
                if why:
                    refused.append({"id": rid, "reasons": why}); continue
                if not schema and seen:
                    extra = sorted(set(merged) - seen)
                    if extra:
                        warnings.append({"id": rid, "new_fields": extra})
                seq += 1
                new[rid] = {"id": rid, "data": merged, "_v": have + 1, "_updated": _now(), "_by": caller.who, "_seq": seq}
                written.append({"id": rid, "_v": have + 1})
                log.append({"seq": seq, "at": _now(), "by": caller.who, "how": caller.how, "op": mode, "id": rid, "v": have + 1})
            if log:
                hd_store.write(hd_store.paths(self.root, c)[0], [r for _k, r in sorted(new.items())])   # store first, then log (B3)
                hd_log.append(self.root, c, log)
        return {"ok": not refused, "written": written, "refused": refused, "warnings": warnings}

    def put(self, c, rows, caller):
        return self._write(c, rows, caller, "put")

    def replace(self, c, rows, caller):
        return self._write(c, rows, caller, "replace")

    def archive(self, c, ids, caller, _why="archive"):
        self._writable(c, caller)
        with hd_lock.locked(self.root, c):
            seq = self._repair(c)
            lp, ap = hd_store.paths(self.root, c)
            cur = hd_store.live(self.root, c)
            moved, log = [], []
            for rid in ids:
                if rid in cur:
                    seq += 1
                    moved.append(dict(cur[rid], _seq=seq, _archived_at=_now(), _by=caller.who))
                    log.append({"seq": seq, "at": _now(), "by": caller.who, "how": caller.how, "op": "archive", "id": rid, "v": cur[rid]["_v"]})
            if moved:
                hd_store.append(ap, moved)                                   # archive first (d), then rewrite, then log
                gone = {m["id"] for m in moved}
                hd_store.write(lp, [r for k, r in sorted(cur.items()) if k not in gone])
                hd_log.append(self.root, c, log)
        return {"ok": True, "archived": [m["id"] for m in moved], "not_found": [i for i in ids if i not in cur]}

    def changes(self, c, since, caller):
        self._readable(c, caller)
        with hd_lock.locked(self.root, c):
            self._repair(c)
        return {"ok": True, "changes": hd_log.since(self.root, c, int(since or 0))}

    def sweep(self, c, caller):
        """Registry retention: older_than_days on a field, or dead status values; keep_all/tbd keep everything."""
        self._writable(c, caller)                           # sweep archives: same check as a write (critic, curator m-841918fedb87)
        rule = (self.reg().get(c) or {}).get("retention")
        if not isinstance(rule, dict):
            return {"ok": True, "archived": []}
        now, dead = time.time(), []
        for rid, r in hd_store.live(self.root, c).items():
            v = (r.get("data") or {}).get(rule.get("field"))
            if "values" in rule and v in rule["values"]:
                dead.append(rid)
            elif "older_than_days" in rule:
                t = _when(v)
                if t is not None and t < now - rule["older_than_days"] * 86400:
                    dead.append(rid)
        return self.archive(c, dead, caller) if dead else {"ok": True, "archived": []}


def _when(v):
    import datetime
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v / 1000 if v > 1e12 else v
    if isinstance(v, str):
        try:
            return datetime.datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def main(argv=None, hub=None, run=None):
    ap = argparse.ArgumentParser(prog="hubdata.py")
    ap.add_argument("verb", choices=["get", "list", "put", "replace", "archive", "changes", "sweep"])
    ap.add_argument("collection")
    who = ap.add_mutually_exclusive_group(required=True)
    who.add_argument("--agent"); who.add_argument("--script")
    ap.add_argument("--id"); ap.add_argument("--json"); ap.add_argument("--where"); ap.add_argument("--fields")
    ap.add_argument("--limit", type=int); ap.add_argument("--since", type=int, default=0); ap.add_argument("--archived", action="store_true")
    a = ap.parse_args(argv)
    hub = hub or Hub()
    try:
        caller = Caller.agent(a.agent, run) if a.agent else Caller.script(a.script)
        c = a.collection
        if a.verb == "get":
            r = hub.get(c, a.id, caller)
        elif a.verb == "list":
            r = hub.list(c, caller, json.loads(a.where) if a.where else None, a.fields.split(",") if a.fields else None, a.limit, a.archived)
        elif a.verb == "put" and c == hd_regedit.NAME:
            r = hd_regedit.put(hub.root, hub.reg_path, json.loads(a.json or "[]"), caller)
        elif a.verb in ("put", "replace"):
            r = getattr(hub, a.verb)(c, json.loads(a.json or "[]"), caller)
        elif a.verb == "archive":
            r = hub.archive(c, json.loads(a.json or "[]"), caller)
        elif a.verb == "changes":
            r = hub.changes(c, a.since, caller)
        else:
            r = hub.sweep(c, caller)
    except (Refused, hd_lock.Busy, PermissionError, ValueError) as e:
        r = {"ok": False, "error": str(e)}
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
