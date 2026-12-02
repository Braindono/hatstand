"""bs_runner.py - start, resume and stop-all for build units (dry run by default).

Depends on: bs_board (Board), bs_proc (process inspection), bs_wrap (exit-status wrapper); stdlib only.
Interface:
  Runner(board, state_dir, proc=bs_proc, spawn=Popen, clock=time.time, kill=os.kill, killpg=os.killpg,
         sleep=time.sleep, grace=10.0)
    cmd_start(unit_id, apply=False)  -> (exit_code, [lines])   queued unit with a `cmd` list -> running
    cmd_resume(apply=False)          -> (exit_code, [lines])   restart dead `running` units (max 2 attempts)
    cmd_stop_all(apply=False)        -> (exit_code, [lines])   SIGTERM then SIGKILL on board targets only
    cmd_status()                     -> (0, [lines])           table, no canary needed
  CLI: python3 bs_runner.py --board PATH --state DIR {start UNIT | resume | stop-all | status} [--apply]
  Exit codes: 0 fine, 3 refused (canary cannot see earlier processes), 4 something skipped as unknown.
Rules (spec Approach 2, 4, 6):
  - Dry run is the default; nothing spawns, signals or changes the board without --apply.
  - Every command but `status` first runs proc.ensure_canary; "created" or "blind" = REFUSED, exit 3.
  - DEAD only on ESRCH (or same pid with a different start time = recycled). EPERM / unreadable = UNKNOWN:
    skipped and reported, never restarted, never signalled.
  - The new token is on the board BEFORE the spawn; a restart is a compare-and-set on (running, attempt, token),
    so racing resume runs start a unit once. Workers get their own session (pgid == pid).
  - Before EVERY signal: pid alive, start epoch equal to the row, token a WHOLE argv element, pgid == pid.
  - LIVE SWITCH: if cmd[0]'s basename or any cmd element contains
    "claude" (any case), start/resume with --apply refuse unless the file <state>/LIVE exists. This code never
    creates, writes or touches that file; only the operator does.
  - Resume never touches a unit's repo or branch (dirty tree left and reported; commits after last_sha kept).
"""
import argparse
import json
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import bs_board  # noqa: E402
from bs_stop import StopMixin  # noqa: E402

try:
    import bs_proc as _default_proc
except ImportError:      # the other worker's module may not exist yet
    _default_proc = None

WRAP = os.path.join(HERE, "bs_wrap.py")
STARTING_AGE = 60        # seconds a token-without-pid row stays UNKNOWN
MAX_ATTEMPTS = 2


def _is_claude(cmd):
    if not isinstance(cmd, list) or not cmd:
        return False
    return any("claude" in str(c).lower() for c in cmd) or "claude" in os.path.basename(str(cmd[0])).lower()


class Runner(StopMixin):
    def __init__(self, board, state_dir, proc=None, spawn=subprocess.Popen, clock=time.time,
                 kill=os.kill, killpg=os.killpg, sleep=time.sleep, grace=10.0, canary_seconds=None):
        self.board = board
        self.state_dir = str(state_dir)
        self.proc = proc if proc is not None else _default_proc
        self.spawn, self.clock, self.kill, self.killpg, self.sleep = spawn, clock, kill, killpg, sleep
        self.grace = grace
        self.apply_mode = True            # set False by the CLI for a dry run
        self.canary_seconds = canary_seconds      # None = the canary lives 7 days; proofs pass a short life
        self.children = []

    # ---- shared helpers --------------------------------------------------
    def _refuse(self):
        """None when the canary is ok, else (3, lines). Fail closed."""
        if self.proc is None:
            return 3, ["REFUSED: this runner cannot see earlier processes (bs_proc module missing)"]
        kw = {}
        if self.canary_seconds:
            kw["seconds"] = self.canary_seconds
        if not self.apply_mode:
            kw["create"] = False               # a dry run is read-only: it reports "canary missing" and starts nothing
        status, detail = self.proc.ensure_canary(self.state_dir, **kw)
        if status != "ok":
            return 3, ["REFUSED: this runner cannot see earlier processes (%s)" % detail]
        return None

    def _live_blocked(self, cmd):
        return _is_claude(cmd) and not os.path.exists(os.path.join(self.state_dir, "LIVE"))

    def _spawn_unit(self, row, cmd, token, status_file):
        """Token and attempt are already on the board. Spawn, then record pid and start epoch."""
        os.makedirs(os.path.dirname(status_file), exist_ok=True)
        wrap = [sys.executable, WRAP, token, status_file, "--"] + list(cmd)
        try:
            logdir = os.path.join(self.state_dir, "logs")
            os.makedirs(logdir, exist_ok=True)
            with open(os.path.join(logdir, "%s.%s.log" % (row["id"], os.path.basename(status_file).split(".")[-2])), "ab") as log:
                # own stdio: a worker that inherits the caller's pipe would hold it open until the worker ends
                child = self.spawn(wrap, start_new_session=True, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
        except Exception as exc:
            self.board.set_state(row["id"], state="needs_look", note="spawn failed: %s" % exc)
            return "spawn failed: %s" % exc
        self.children.append(child)
        self.board.set_state(row["id"], pid=child.pid, start_epoch=self.proc.start_epoch(child.pid))
        return None

    def _begin(self, row, expect, apply_lines):
        """CAS the row to running with attempt+1 and a new token; spawn. Returns (started, line)."""
        attempt = int(row.get("attempt") or 0) + 1
        token = self.proc.new_token()
        status_file = os.path.join(self.state_dir, "status", "%s.%d.json" % (row["id"], attempt))
        new = {"state": "running", "attempt": attempt, "token": token, "status_file": status_file,
               "pid": None, "start_epoch": None, "exit_status": None}
        if not self.board.compare_and_set(row["id"], expect, new):
            return False, "%s: another runner got there first, skipped" % row["id"]
        err = self._spawn_unit(row, row["cmd"], token, status_file)
        if err:
            return False, "%s: %s" % (row["id"], err)
        return True, "%s: %s (attempt %d)" % (row["id"], apply_lines, attempt)

    # ---- start -----------------------------------------------------------
    def cmd_start(self, unit_id, apply=False):
        self.apply_mode = bool(apply)
        refused = self._refuse()
        if refused:
            return refused
        row = self.board.get(unit_id)
        if row is None:
            return 1, ["%s: no such unit" % unit_id]
        if row.get("state") != "queued" or not isinstance(row.get("cmd"), list) or not row["cmd"]:
            return 1, ["%s: needs state queued and a cmd list (state %s)" % (unit_id, row.get("state"))]
        if not apply:
            return 0, ["%s: would start %s (dry run)" % (unit_id, " ".join(map(str, row["cmd"])))]
        if self._live_blocked(row["cmd"]):
            return 1, ["%s: REFUSED: the command names claude and the LIVE file %s does not exist" %
                       (unit_id, os.path.join(self.state_dir, "LIVE"))]
        ok, line = self._begin(row, {"state": "queued", "attempt": row.get("attempt", 0)}, "started")
        return (0 if ok else 1), [line]

    # ---- resume ----------------------------------------------------------
    def classify(self, row):
        """-> ("alive"|"dead"|"unknown", why)."""
        pid, token = row.get("pid"), row.get("token")
        if pid is None:
            if not token:
                return "unknown", "running row has no pid and no token"
            found = self.proc.find_token(token)
            if found:
                return "alive", "token found in pid %s" % found
            if found is None:
                return "unknown", "process table not readable"
            age = self.clock() - (row.get("updated_at") or 0)
            return ("dead", "token not found, row older than %ds" % STARTING_AGE) if age > STARTING_AGE \
                else ("unknown", "starting: row only %ds old" % age)
        state = self.proc.pid_state(pid)
        if state == "dead":
            return "dead", "no such process"
        if state != "alive":
            return "unknown", "pid %s not visible (permission)" % pid
        epoch = self.proc.start_epoch(pid)
        if row.get("start_epoch") is None or epoch is None:
            return "unknown", "start time unreadable"
        if epoch != row["start_epoch"]:
            return "dead", "pid %s recycled (start time differs)" % pid
        args = self.proc.argv(pid)
        if not args or token not in args:
            return "unknown", "argv unreadable or token missing"
        return "alive", "pid %s alive" % pid

    def _read_exit(self, row):
        path = row.get("status_file")
        try:
            with open(path) as fh:
                return json.load(fh).get("exit")
        except (TypeError, IOError, OSError, ValueError, AttributeError):
            return None

    def _pause_line(self):
        try:
            with open(os.path.join(self.state_dir, "pause_until")) as fh:
                until = float(fh.read().strip())
        except (IOError, OSError, ValueError):
            return None
        if until > self.clock():
            return "paused until %s UTC: nothing acted on" % time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(until))
        return None

    def cmd_resume(self, apply=False):
        self.apply_mode = bool(apply)
        refused = self._refuse()
        if refused:
            return refused
        paused = self._pause_line()
        if paused:
            return 0, [paused]
        for child in self.children:
            child.poll()
        lines, code = [], 0
        rows = self.board.rows()
        for row in [r for r in rows if r.get("state") == "running"]:
            kind, why = self.classify(row)
            uid = row["id"]
            if kind == "alive":
                lines.append("%s: alive (%s)" % (uid, why))
            elif kind == "unknown":
                code = 4
                lines.append("%s: UNKNOWN, skipped (%s)" % (uid, why))
            else:
                line = self._handle_dead(row, why, apply)
                lines.append(line)
                if "not restarted" in line:
                    code = 4
        known = [r.get("token") for r in self.board.rows() if r.get("token")]      # read AGAIN: a restart above wrote a new token (proof 1, 12-01)
        try:                                                  # the canary is ours, not an orphan
            known.append(json.load(open(os.path.join(self.state_dir, "canary.json"))).get("token"))
        except (OSError, ValueError, AttributeError):
            pass
        orphans = self.proc.find_orphans(known)
        for pid, token in orphans or []:
            lines.append("orphan: pid %s token %s... owned by no board row (reported only)" % (pid, token[:10]))
        return code, lines

    def _handle_dead(self, row, why, apply):
        uid, attempt = row["id"], int(row.get("attempt") or 0)
        exit_code = self._read_exit(row)
        if apply and exit_code != 0:
            ok, note = self._sweep(row)
            if not ok:
                return "%s: DEAD (%s) but %s: not restarted" % (uid, why, note)
        expect = {"state": "running", "attempt": row.get("attempt", 0), "token": row.get("token")}
        if exit_code == 0:
            if apply:
                self.board.compare_and_set(uid, expect, {"state": "needs_look", "exit_status": 0,
                                                         "note": "exited 0 without a checkpoint"})
            return "%s: DEAD (%s) exited 0 without a checkpoint -> needs_look%s" % (uid, why, "" if apply else " (dry run)")
        if attempt >= MAX_ATTEMPTS:
            if apply:
                if self.board.compare_and_set(uid, expect, {"state": "failed", "exit_status": exit_code}):
                    with open(os.path.join(self.state_dir, "alerts.jsonl"), "a") as fh:
                        fh.write(json.dumps({"unit": uid, "reason": "two attempts", "t": self.clock()}) + "\n")
            return "%s: DEAD (%s) after %d attempts -> failed, alert written%s" % (uid, why, attempt, "" if apply else " (dry run)")
        if not isinstance(row.get("cmd"), list) or not row["cmd"]:
            return "%s: DEAD (%s) but no cmd on the row, skipped" % (uid, why)
        if not apply:
            return "%s: DEAD (%s), would restart as attempt %d (dry run)" % (uid, why, attempt + 1)
        if self._live_blocked(row["cmd"]):
            return "%s: DEAD (%s) but the command names claude and LIVE does not exist: not restarted" % (uid, why)
        return self._begin(row, expect, "restarted")[1]

    # ---- stop-all --------------------------------------------------------
    # ---- status ----------------------------------------------------------
    def cmd_status(self):
        lines = ["%-20s %-13s %-3s %-8s %s" % ("unit", "state", "try", "pid", "pid_state")]
        for row in self.board.rows():
            pid = row.get("pid")
            if pid is None:
                ps = "-"
            elif self.proc is None:
                ps = "unknown"
            else:
                ps = self.proc.pid_state(pid)
            lines.append("%-20s %-13s %-3s %-8s %s" % (row["id"], row.get("state"), row.get("attempt", 0), pid or "-", ps))
        return 0, lines


def main(argv=None):
    ap = argparse.ArgumentParser(
        allow_abbrev=False,      # "--appl" must never mean --apply (critic 12-02: it would pass a check for the exact flag)
        epilog="If resume reports 'group N still has members but no recorded process is alive' (a leftover grandchild blocks the restart): "
               "in a Terminal run `ps -g N`, check the listed commands are the stale worker's, stop them yourself (`kill PID`), then run "
               "resume again. The runner never signals a process it cannot prove is the unit's.",
        description="Build-unit runner. Dry run is the default; --apply acts. A command naming 'claude' needs the "
                    "file STATE/LIVE (only the operator creates it).")
    ap.add_argument("--board", required=True)
    ap.add_argument("--state", required=True)
    ap.add_argument("--apply", action="store_true", help="act (default: dry run, which is read-only: it starts nothing, not even the canary)")
    ap.add_argument("--canary-seconds", type=int, default=None, help="life of a NEW canary (default 7 days). NOTE: any command except status, even a dry run, may start the canary process")
    ap.add_argument("command", choices=["start", "resume", "stop-all", "status", "canary-stop"])
    ap.add_argument("unit", nargs="?")
    args = ap.parse_args(argv)
    if args.command == "canary-stop":
        print(_default_proc.stop_canary(args.state) if _default_proc else "bs_proc missing")
        return 0
    runner = Runner(bs_board.Board(args.board), args.state, canary_seconds=args.canary_seconds)
    if args.command == "start":
        if not args.unit:
            ap.error("start needs a UNIT")
        code, lines = runner.cmd_start(args.unit, args.apply)
    elif args.command == "resume":
        code, lines = runner.cmd_resume(args.apply)
    elif args.command == "stop-all":
        code, lines = runner.cmd_stop_all(args.apply)
    else:
        code, lines = runner.cmd_status()
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main())
