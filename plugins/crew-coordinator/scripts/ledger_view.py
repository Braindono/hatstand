"""ledger_view.py: a read-only, cached view of the harness ledger for the pre-send fact check (spec 2026-12-11_presend-fact-check-SPEC.md rev 1).
What it keeps (ids and outcomes only, never subjects, bodies or titles): message ids sent, message ids read, the last nudge outcome per message,
releases (name, version), corpus ids with the ids they supersede, and approval ids.
How: events.jsonl is append-only, so the view is cached as JSON with the byte offset read so far; each call reads only the new lines. A cache
whose file is shorter than its offset (a rotated or replaced log) is rebuilt from the start. The ledger itself is never written.
Interface: load(events_path, cache_path=None) -> View; View.message(id) / .read(id) / .outcome(id) / .release(name, ver) / .corpus(id) /
.superseded(id) / .approval(id). Depends on: stdlib only."""
import json
import os

FIELDS = ("sent", "read", "outcome", "releases", "corpus", "superseded", "approvals")


class View:
    def __init__(self, d=None):
        d = d or {}
        self.offset = int(d.get("offset") or 0)
        self.sent, self.read_ids = set(d.get("sent") or []), set(d.get("read") or [])
        self.outcomes = dict(d.get("outcome") or {})
        self.releases = {tuple(r) for r in d.get("releases") or []}
        self.corpus_ids, self.sup = set(d.get("corpus") or []), set(d.get("superseded") or [])
        self.approvals = set(d.get("approvals") or [])

    def dump(self):
        return {"offset": self.offset, "sent": sorted(self.sent), "read": sorted(self.read_ids), "outcome": self.outcomes,
                "releases": sorted(list(r) for r in self.releases), "corpus": sorted(self.corpus_ids), "superseded": sorted(self.sup),
                "approvals": sorted(self.approvals)}

    def message(self, i):
        return i in self.sent

    def read(self, i):
        return i in self.read_ids

    def outcome(self, i):
        """The last nudge outcome reported for message i ("delivered", "held", "skipped", ...) or None."""
        return self.outcomes.get(i)

    def release(self, name, ver):
        return (str(name).lower(), str(ver).lstrip("v")) in self.releases

    def corpus(self, i):
        return i in self.corpus_ids

    def superseded(self, i):
        return i in self.sup

    def approval(self, i):
        return i in self.approvals

    def add(self, e):
        t, d = e.get("type") or "", e.get("data") if isinstance(e.get("data"), dict) else {}
        if t == "message.sent" and isinstance(d.get("id"), str):
            self.sent.add(d["id"])
        elif t == "message.read":
            self.read_ids.update(x for x in d.get("ids") or [] if isinstance(x, str))
        elif t in ("nudge.result", "nudge.result_late") and isinstance(d.get("msg_id"), str) and d.get("outcome"):
            self.outcomes[d["msg_id"]] = str(d["outcome"])
        elif t == "release.published" and d.get("name") and d.get("version"):
            self.releases.add((str(d["name"]).lower(), str(d["version"]).lstrip("v")))
        elif t == "corpus.recorded" and isinstance(d.get("id"), str):
            self.corpus_ids.add(d["id"])
            s = d.get("supersedes")
            self.sup.update(x for x in (s if isinstance(s, list) else [s]) if isinstance(x, str))
        elif t == "approval.requested" and isinstance(d.get("id"), str):
            self.approvals.add(d["id"])


def load(events_path, cache_path=None):
    """The view up to the end of events_path. cache_path (optional) is read and rewritten; any cache problem means a rebuild, never a failure."""
    view = View()
    if cache_path and os.path.isfile(cache_path):
        try:
            with open(cache_path, encoding="utf-8") as f:
                view = View(json.load(f))
        except (OSError, ValueError, TypeError):
            view = View()
    size = os.path.getsize(events_path)
    if view.offset > size:
        view = View()
    with open(events_path, "rb") as f:
        f.seek(view.offset)
        for raw in f:
            if not raw.endswith(b"\n"):
                break                                    # a line still being written: read it next time
            view.offset += len(raw)
            try:
                view.add(json.loads(raw))
            except ValueError:
                continue
    if cache_path:
        try:
            tmp = cache_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(view.dump(), f)
            os.replace(tmp, cache_path)
        except OSError:
            pass
    return view
