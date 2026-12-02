#!/usr/bin/env python3
"""bs_usage.py - usage meter: pairs app usage-percent readings with ledger token spans.

Depends on: Python stdlib only.
Interface:
  add_reading(path, weekly_all, weekly_fable, five_hour, resets_utc, note, source='app get_usage', now=None)
  read_readings(path) -> list of dicts (bad rows skipped)
  span_tokens(ledger_path, t0, t1) -> {"tokens","in","out","cache_w","cache_r","sessions","unbaselined_sessions"}
  report(readings_path, ledger_path) -> str
CLI: bs_usage.py add --weekly N [--fable N] [--five-hour N] --resets ISO [--note T] [--file P]
     bs_usage.py report [--file P] [--ledger P]
Ledger spend.sample values are INCREMENTS since the session's previous sample (spend_meter keeps a line offset); a span is the sum of samples with t0 < t <= t1.
"""
import argparse
import calendar
import json
import os
import sys
import time

HOME = "/path/to/Exchange"
DEFAULT_READINGS = HOME + "/projects/harness-ops/usage_meter/readings.tsv"
DEFAULT_LEDGER = HOME + "/_harness/events.jsonl"
HEADER = ["utc_time", "source", "weekly_all_pct", "weekly_fable_pct",
          "five_hour_pct", "weekly_resets_utc", "note"]
FIELDS = ["in", "out", "cache_w", "cache_r", "tokens"]
MISSES = [
    "Cowork and cloud chats (no local transcripts)",
    "claude.ai web and phone chats",
    "other machines (the PC move)",
    "scheduled tasks and routines",
    "chats before the spend hook ran or with the hook off",
    "chats whose samples are not yet written (a sample only every 10 minutes)",
    "the app's own background use and any other client on the account",
    "the 5-hour window is not what the weekly percent measures",
    "model mix (a Fable token and a Haiku token weigh differently in the percent, not adjusted)",
    "cache reads, cache writes, input and output weigh differently, shown separately, unadjusted",
]


def _fmt_time(epoch):
    return time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(epoch))


def _parse_time(s):
    return calendar.timegm(time.strptime(s.strip(), "%Y-%m-%dT%H:%MZ"))


def _clean(v):
    return str(v if v is not None else "").replace("\t", " ").replace("\n", " ")


def add_reading(path, weekly_all, weekly_fable, five_hour, resets_utc, note,
                source="app get_usage", now=None):
    """Append one reading row; writes the header if the file is new or empty."""
    now = time.time() if now is None else now
    for name, v, may_be_empty in (("weekly_all", weekly_all, False), ("weekly_fable", weekly_fable, True), ("five_hour", five_hour, True)):
        try:
            if not (may_be_empty and str(v).strip() == ""):
                float(str(v).strip())
        except ValueError:
            raise ValueError("%s must be a plain number (got %r): a row the report cannot read is refused here" % (name, v))
    if not str(resets_utc).strip():
        raise ValueError("resets_utc is required")
    new = not os.path.exists(path) or os.path.getsize(path) == 0
    row = [_fmt_time(now), source, weekly_all, weekly_fable, five_hour, resets_utc, note]
    with open(path, "a", encoding="utf-8") as f:
        if new:
            f.write("\t".join(HEADER) + "\n")
        f.write("\t".join(_clean(x) for x in row) + "\n")


SKIPPED = []   # rows the last read_readings call skipped (reported by report())


def read_readings(path):
    """Return readings as dicts with t (epoch) and weekly_all (float); skip bad rows (counted in SKIPPED)."""
    out = []
    del SKIPPED[:]
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f):
            parts = line.rstrip("\n").split("\t")
            if i == 0 and parts[0] == "utc_time":
                continue
            if len(parts) < 6:
                SKIPPED.append(i + 1)
                continue
            try:
                d = dict(zip(HEADER, parts + [""] * (7 - len(parts))))
                d["t"] = _parse_time(d["utc_time"])
                d["weekly_all"] = float(d["weekly_all_pct"])
            except (ValueError, OverflowError):
                SKIPPED.append(i + 1)
                continue
            out.append(d)
    out.sort(key=lambda r: r["t"])
    return out


def _spans_tokens(ledger_path, spans):
    """One streaming pass over the ledger for many (t0, t1) spans. Each spend.sample is the tokens counted SINCE THE SESSION'S PREVIOUS
    SAMPLE (spend_meter keeps a line offset), so a span's tokens are the plain SUM of the samples with t0 < t <= t1. A session's first
    sample covers its whole earlier history: when that first sample falls inside a span it is counted but flagged ('unbaselined')."""
    tots = [dict((k, 0) for k in FIELDS) for _ in spans]
    seen = [set() for _ in spans]
    first = [set() for _ in spans]
    first_tok = [0 for _ in spans]
    first_t = {}
    with open(ledger_path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if "spend.sample" not in line:
                continue
            try:
                e = json.loads(line)
                if e.get("type") != "spend.sample":
                    continue
                t = float(e["t"])
                d = e["data"]
                sid = d["session_id"]
                vals = [int(d.get(k) or 0) for k in FIELDS]
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            is_first = sid not in first_t
            if is_first:
                first_t[sid] = t
            for i, (t0, t1) in enumerate(spans):
                if t0 < t <= t1:
                    for k, v in zip(FIELDS, vals):
                        tots[i][k] += v
                    seen[i].add(sid)
                    if is_first:
                        first[i].add(sid)
                        first_tok[i] += int(d.get("tokens") or 0)
    results = []
    for tot, sn, fs, ft in zip(tots, seen, first, first_tok):
        tot["sessions"] = len(sn)
        tot["unbaselined_sessions"] = len(fs)
        tot["first_sample_tokens"] = ft
        results.append(tot)
    return results


def span_tokens(ledger_path, t0, t1):
    """Tokens used in (t0, t1] summed over sessions (sum of the samples in the span)."""
    return _spans_tokens(ledger_path, [(t0, t1)])[0]


def _past_reset(a, b):
    try:
        return b["t"] > _parse_time(a["weekly_resets_utc"])
    except (ValueError, OverflowError, KeyError):
        return False


def _span_lines(readings):
    """Split consecutive reading pairs into accepted spans and refusal lines."""
    ok, refused = [], []
    for a, b in zip(readings, readings[1:]):
        label = "%s -> %s" % (a["utc_time"], b["utc_time"])
        if b["weekly_all"] < a["weekly_all"]:
            refused.append("REFUSED %s: weekly percent fell (%g -> %g), a reset or bad reading"
                           % (label, a["weekly_all"], b["weekly_all"]))
        elif _past_reset(a, b):
            refused.append("REFUSED %s: the second reading is after the first reading's recorded reset time (%s)"
                           % (label, a["weekly_resets_utc"]))
        elif a["weekly_resets_utc"] != b["weekly_resets_utc"]:
            refused.append("REFUSED %s: weekly reset time changed (%s -> %s), the week rolled over"
                           % (label, a["weekly_resets_utc"], b["weekly_resets_utc"]))
        else:
            ok.append((a, b, b["weekly_all"] - a["weekly_all"]))
    return ok, refused


def report(readings_path, ledger_path):
    """Build the plain-text usage report."""
    readings = read_readings(readings_path)
    lines = ["Usage meter: tokens per weekly percent", ""]
    ok, refused = _span_lines(readings)
    lines.append("Readings: %d; spans accepted: %d; refused: %d" % (len(readings), len(ok), len(refused)))
    lines.extend(refused)
    if SKIPPED:
        lines.append("WARNING: %d reading row(s) could not be read and were skipped (line numbers: %s)" % (len(SKIPPED), ", ".join(map(str, SKIPPED[:10]))))
    if ok:
        res = _spans_tokens(ledger_path, [(a["t"], b["t"]) for a, b, _ in ok])
        lines.append("")
        for (a, b, d), r in zip(ok, res):
            lines.append("Span %s -> %s: %g points, %d tokens (%d sessions, %d unbaselined)"
                         % (a["utc_time"], b["utc_time"], d, r["tokens"], r["sessions"],
                            r["unbaselined_sessions"]))
        pooled = dict((k, sum(r[k] for r in res)) for k in FIELDS)
        unb = sum(r["unbaselined_sessions"] for r in res)
        P, k, T = sum(d for _, _, d in ok), len(ok), pooled["tokens"]
        lines += ["", "Pooled (sums, not averaged ratios): %g points over %d spans, %d tokens" % (P, k, T),
                  "  input %d, output %d, cache write %d, cache read %d"
                  % (pooled["in"], pooled["out"], pooled["cache_w"], pooled["cache_r"])]
        if unb:
            lines.append("  %d session(s) had no sample before a span began: counted in full, start unknown" % unb)
        short = [a["utc_time"] for (a, b, _) in ok if b["t"] - a["t"] < 7200]
        if short:
            lines.append("  WARNING: %d span(s) under 2 hours (samples come only every 10 minutes, so each end can be off): %s" % (len(short), ", ".join(short)))
        lines.append("  true points lie between %g and %g (whole-point rounding of each reading)" % (P - k, P + k))
        if P - k <= 0:
            lines.append("  no figure: the range is unbounded")
        else:
            F = sum(r["first_sample_tokens"] for r in res)
            lines.append("  tokens per percent: %.0f to %.0f" % ((T - F) / (P + k), T / (P - k)))
            lines.append("  low end leaves out each session's first sample (a floor); the high end counts them (%d tokens of first samples, whole earlier history), so it is NOT a floor" % F)
    else:
        lines.append("  no figure: the range is unbounded (no accepted span yet)")
    lines += ["", "floor, model mix unadjusted", "", "What this count misses:"]
    lines += ["- " + m for m in MISSES]
    return "\n".join(lines) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(prog="bs_usage.py")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("--weekly", required=True)
    a.add_argument("--fable", default="")
    a.add_argument("--five-hour", default="")
    a.add_argument("--resets", required=True)
    a.add_argument("--note", default="")
    a.add_argument("--file", default=DEFAULT_READINGS)
    r = sub.add_parser("report")
    r.add_argument("--file", default=DEFAULT_READINGS)
    r.add_argument("--ledger", default=DEFAULT_LEDGER)
    args = p.parse_args(argv)
    if args.cmd == "add":
        try:
            add_reading(args.file, args.weekly, args.fable, args.five_hour, args.resets, args.note)
        except ValueError as exc:
            print("not added: %s" % exc)
            return 2
        print("added reading to " + args.file)
    else:
        sys.stdout.write(report(args.file, args.ledger))
    return 0


if __name__ == "__main__":
    sys.exit(main())
