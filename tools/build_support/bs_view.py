"""bs_view.py - progress view: one plain table, a usage line and a counted-tokens line. No model.

Depends on: bs_board (Board, for the CLI); bs_usage (optional, span_tokens; "tokens: n/a" if
it does not import or the ledger is missing).
Interface:
  render(rows, readings_path=None, ledger_path=None, now=None) -> str
  CLI: python3 bs_view.py --board PATH [--readings PATH] [--ledger PATH]
readings.tsv: tab-separated, header utc_time, source, weekly_all_pct, weekly_fable_pct,
five_hour_pct, weekly_resets_utc, note; the file may be missing.
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _age(updated_at, now):
    if not isinstance(updated_at, (int, float)):
        return "-"
    secs = max(0, int(now - updated_at))
    if secs < 90:
        return "%ds" % secs
    if secs < 5400:
        return "%dm" % (secs // 60)
    if secs < 172800:
        return "%dh" % (secs // 3600)
    return "%dd" % (secs // 86400)


def _table(rows, now):
    head = ["id", "state", "attempt", "age", "sha", "note"]
    body = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        body.append([str(r.get("id", "?")), str(r.get("state", "?")), str(r.get("attempt", 0)),
                     _age(r.get("updated_at"), now), str(r.get("last_sha") or "-")[:8],
                     str(r.get("note") or "-")])
    widths = [max(len(head[i]), *(len(b[i]) for b in body)) if body else len(head[i])
              for i in range(len(head))]
    lines = ["  ".join(c.ljust(w) for c, w in zip(head, widths)).rstrip()]
    for b in body:
        lines.append("  ".join(c.ljust(w) for c, w in zip(b, widths)).rstrip())
    if not body:
        lines.append("(no units)")
    return lines


def _readings_line(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            lines = [ln.rstrip("\n") for ln in fh if ln.strip()]
    except (IOError, OSError, TypeError):
        return "usage: n/a (no readings)"
    data = [ln for ln in lines if not ln.startswith("utc_time")]
    if not data:
        return "usage: n/a (no readings)"
    f = data[-1].split("\t") + [""] * 7
    return ("usage reading %s (%s): weekly all %s%%, weekly fable %s%%, 5-hour %s%%, resets %s %s"
            % (f[0], f[1], f[2], f[3], f[4], f[5], f[6])).rstrip()


def _tokens_line(ledger_path, now):
    if not ledger_path or not os.path.exists(str(ledger_path)):
        return "tokens: n/a"
    try:
        import bs_usage
        res = bs_usage.span_tokens(str(ledger_path), now - 86400, now)
        return "counted tokens (all chats), last 24h: %d, floor" % int(res["tokens"])
    except Exception:
        return "tokens: n/a"


def render(rows, readings_path=None, ledger_path=None, now=None):
    now = time.time() if now is None else now
    out = _table(rows, now)
    out.append(_readings_line(readings_path) if readings_path else "usage: n/a (no readings)")
    out.append(_tokens_line(ledger_path, now))
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Show the build board.")
    ap.add_argument("--board", required=True)
    ap.add_argument("--readings")
    ap.add_argument("--ledger")
    args = ap.parse_args(argv)
    from bs_board import Board
    board = Board(args.board)
    print(render(board.rows(), args.readings, args.ledger))
    bad = board.bad_lines()
    if bad:
        print("warning: %d corrupt board line(s) not shown" % len(bad))
    return 0


if __name__ == "__main__":
    sys.exit(main())
