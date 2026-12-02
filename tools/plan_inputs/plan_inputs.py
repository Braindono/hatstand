#!/usr/bin/env python3
"""plan_inputs: the candidate list for the 0.28 plan, kept current without a model (envoy m-d69e24c4d314 step 1; D-19d89 B and D).
Extends research/backlog/backlog_scan.py (its TRIGGER and DONE patterns are imported, not copied; set BACKLOG_SCAN to move it).
Read-only, stdlib, one streaming pass over Exchange/_harness/events.jsonl.
Modes:
  scan   (default) python3 plan_inputs.py [--since 2026-10-15] [--plan FILE]... [--out DIR]
         every candidate: id, date, project, kind, title, trigger, done (the title says shipped/accepted/fixed), named_in (the
         NEXT-VERSIONS.md / plan files that contain the id). Writes plan-inputs-<date>.json and .md to --out, prints the table.
  --daily  only candidates NEWER than the plan's line `inputs read up to: <YYYY-MM-DD[ HH:MM]>` (UTC; any line holding those words
         followed by a date) and not named in the plan, plus ONE weekly line: how many candidates since --since are named in neither
         NEXT-VERSIONS.md nor the plan ("unsorted"). Without the plan line it says so and exits 2. When something is new it writes the table to <out>/plan-inputs-new-<date>.md and sends
         ONE kind=notice to role:curator (count and path); silent when nothing is new; a failed mail goes to <out>/notices.jsonl.
Defaults: --plan = NEXT-VERSIONS.md plus the newest skill-curation/plans/*0.28-plan.md when it exists.
Interface: scan(events_path, since_ts) -> [candidate dict]; named(cands, files) -> sets ids per file; cutoff(plan_text) -> epoch|None; main(argv).
Depends on: stdlib, backlog_scan.py."""
import argparse, datetime, glob, importlib.util, json, os, re, sys

EX = os.environ.get("HARNESS_HOME", os.path.expanduser("~/work/Projects/Exchange"))
OPS = os.environ.get("HARNESS_OPS_ROOT", os.path.expanduser("~/work/Code/harness-ops"))
BS = os.environ.get("BACKLOG_SCAN", os.path.join(EX, "projects", "research", "backlog", "backlog_scan.py"))
NEXT = os.path.join(OPS, "projects", "skill-curation", "NEXT-VERSIONS.md")
PLANS = os.path.join(OPS, "projects", "skill-curation", "plans")
LINE = re.compile(r"inputs read up to\W{0,6}(\d{4}-\d\d-\d\d)(?:[ T](\d\d:\d\d))?", re.I)


def _bs():
    spec = importlib.util.spec_from_file_location("backlog_scan", BS)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)                      # its main() runs only under __main__
    return m


def day_ts(s, hm="00:00"):
    return datetime.datetime.strptime(s + " " + hm, "%Y-%m-%d %H:%M").replace(tzinfo=datetime.timezone.utc).timestamp()


def scan(events_path, since_ts, bs=None):
    bs = bs or _bs()
    recs, dropped = {}, set()
    with open(events_path, "rb") as fh:
        for raw in fh:
            if b"corpus." not in raw:
                continue
            try:
                e = json.loads(raw)
            except ValueError:
                continue
            d, typ = e.get("data") or {}, e.get("type")
            if typ == "corpus.recorded":
                recs[d.get("id")] = dict(d, _t=e.get("t") or 0, _ts=(e.get("ts") or "")[:16])
                if d.get("supersedes"):
                    dropped.add(d["supersedes"])
            elif typ in ("corpus.archived", "corpus.archive"):
                dropped.update(i for i in (d.get("ids") or [d.get("id")]) if i)
    out = []
    for i, r in recs.items():
        if not i or i in dropped or r["_t"] < since_ts or r.get("kind") in ("capsule", "context"):
            continue
        text = "%s %s %s" % (r.get("title", ""), " ".join(r.get("tags") or []), (r.get("body") or "")[:1500])
        m = bs.TRIG.search(text)
        if m:
            out.append({"id": i, "date": r["_ts"], "t": r["_t"], "project": r.get("project") or "-", "kind": r.get("kind"),
                        "title": (r.get("title") or "")[:140], "trigger": m.group(0).lower(), "done": bool(bs.DONE.search(r.get("title", "")))})
    return sorted(out, key=lambda c: -c["t"])


def named(cands, files):
    """{file basename: set of candidate ids that appear in it}. A missing file names nothing."""
    res = {}
    for f in files:
        try:
            text = open(f, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        res[os.path.basename(f)] = {c["id"] for c in cands if c["id"] in text}
    return res


def cutoff(plan_text):
    m = LINE.search(plan_text or "")
    return day_ts(m.group(1), m.group(2) or "00:00") if m else None


def default_plans():
    plans = sorted(glob.glob(os.path.join(PLANS, "*0.28-plan.md")))
    return [NEXT] + plans[-1:]


def notify(subject, body):
    """One kind=notice to role:curator via harness.py send --agent system; on failure the notice is appended to <out>/notices.jsonl."""
    import subprocess
    h = os.path.join(EX, "_harness", "bin", "harness.py")
    try:
        r = subprocess.run([sys.executable, "-B", h, "send", "--agent", "system", "--to", "role:curator", "--kind", "notice",
                            "--subject", subject, "--body", body], capture_output=True, text=True, timeout=60, env=dict(os.environ, HARNESS_HOME=EX))
        if r.returncode == 0:
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    return False


def table(cands):
    rows = ["| date | id | project | kind | title | trigger | done? | named in |", "|---|---|---|---|---|---|---|---|"]
    rows += ["| %s | %s | %s | %s | %s | %s | %s | %s |" % (c["date"], c["id"], c["project"], c["kind"], c["title"].replace("|", "/"), c["trigger"],
                                                           "yes" if c["done"] else "", ", ".join(c["named_in"]) or "no") for c in cands]
    return "\n".join(rows)


def main(argv=None, notifier=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--since", default="2026-10-15"); ap.add_argument("--plan", action="append"); ap.add_argument("--daily", action="store_true")
    ap.add_argument("--events", default=os.path.join(EX, "_harness", "events.jsonl"))
    ap.add_argument("--out", default=os.path.join(EX, "projects", "harness-ops", "plan_inputs"))
    a = ap.parse_args(argv)
    files = a.plan or default_plans()
    cands = scan(a.events, day_ts(a.since))
    hits = named(cands, files)
    for c in cands:
        c["named_in"] = sorted(f for f, ids in hits.items() if c["id"] in ids)
    plan_files = [f for f in files if os.path.basename(f) != os.path.basename(NEXT)]
    if a.daily:
        plan_text = "".join(open(f, encoding="utf-8", errors="replace").read() for f in plan_files if os.path.isfile(f))
        cut = cutoff(plan_text)
        if cut is None:
            print("plan_inputs --daily: no line `inputs read up to: <date>` in %s; the plan must carry it (use scan mode until then)" % (plan_files or "any plan"))
            return 2
        in_plan = set().union(*[hits.get(os.path.basename(f), set()) for f in plan_files]) if plan_files else set()
        new = [c for c in cands if c["t"] > cut and c["id"] not in in_plan]
        unsorted = [c for c in cands if not c["named_in"]]
        print(table(new) if new else "no new candidates since the plan's cutoff")
        print("\nweekly: %d of %d candidates since %s are named in neither NEXT-VERSIONS.md nor the plan (unsorted)." % (len(unsorted), len(cands), a.since))
        if new:                                                   # envoy 12-01: the job's result must reach someone; silent when nothing is new
            os.makedirs(a.out, exist_ok=True)
            path = os.path.join(a.out, "plan-inputs-new-%s.md" % datetime.datetime.now().strftime("%Y-%m-%d"))
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("# New plan inputs since the plan's cutoff\n\n%s\n\nweekly: %d of %d unsorted.\n" % (table(new), len(unsorted), len(cands)))
            ok = (notifier or notify)("plan inputs: %d new" % len(new),
                                      "%d new candidate(s) since the plan's 'inputs read up to' line, not named in the plan; %d unsorted in all. Table: %s"
                                      % (len(new), len(unsorted), path))
            if not ok:
                with open(os.path.join(a.out, "notices.jsonl"), "a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"at": datetime.datetime.now().isoformat(timespec="seconds"), "count": len(new), "path": path}) + "\n")
        return 0
    os.makedirs(a.out, exist_ok=True)
    stamp = datetime.date.today().isoformat()
    with open(os.path.join(a.out, "plan-inputs-%s.json" % stamp), "w", encoding="utf-8") as fh:
        json.dump({"since": a.since, "named_files": sorted(hits), "count": len(cands), "candidates": cands}, fh, indent=1)
    with open(os.path.join(a.out, "plan-inputs-%s.md" % stamp), "w", encoding="utf-8") as fh:
        fh.write("# Plan inputs since %s (script output; leads, not confirmed open items)\n%d candidates; named in %s: %d.\n\n%s\n"
                 % (a.since, len(cands), ", ".join(sorted(hits)) or "no file", sum(1 for c in cands if c["named_in"]), table(cands)))
    print(table(cands))
    print("\n%d candidates; %d named in a plan file; %d done-in-title. Files: %s/plan-inputs-%s.{json,md}"
          % (len(cands), sum(1 for c in cands if c["named_in"]), sum(1 for c in cands if c["done"]), a.out, stamp))
    return 0


if __name__ == "__main__":
    sys.exit(main())
