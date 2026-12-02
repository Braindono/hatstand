"""bs_stop.py - the stop side of the build runner: sweep (stop processes that still carry a unit's token) and stop-all. Depends on: signal, a Runner-like
host that provides board, proc, kill, killpg, sleep, children, grace and _refuse() (see bs_runner.py, which mixes this in).
Interface: StopMixin._mine(pid, token), _sweep(row) -> (ok, text), _checks(row), cmd_stop_all(apply) -> (code, lines)."""
import json
import signal


class StopMixin(object):
    def _recorded(self, row):
        """The processes this unit owns, as recorded: its wrapper (row pid, start_epoch) and its worker (the wrapper's <status_file>.worker)."""
        group = row.get("pid")
        recs = [{"pid": group, "epoch": row.get("start_epoch"), "pgid": group}]
        try:
            with open(str(row.get("status_file")) + ".worker") as fh:
                w = json.load(fh)
            if w.get("token") == row.get("token") and isinstance(w.get("worker_pid"), int):
                recs.append({"pid": w["worker_pid"], "epoch": w.get("worker_start_epoch"), "pgid": w.get("pgid", group)})
        except (OSError, ValueError, AttributeError):
            pass
        return recs

    def _rec_state(self, rec):
        """'live' (alive, same start time, same group), 'gone' (dead, or the pid now belongs to something with another start time),
        'unknown' (anything unreadable, or alive in another group: signal nothing)."""
        st = self.proc.pid_state(rec["pid"])
        if st == "dead":
            return "gone"
        if st != "alive":
            return "unknown"
        ep, pg = self.proc.start_epoch(rec["pid"]), self.proc.pgid(rec["pid"])
        if ep is None or pg is None or rec.get("epoch") is None:
            return "unknown"
        if ep != rec["epoch"]:
            return "gone"
        return "live" if pg == rec["pgid"] else "unknown"

    def _group_exists(self, group):
        try:
            self.killpg(group, 0)
            return True
        except ProcessLookupError:
            return False
        except OSError:
            return None

    def _sweep(self, row):
        """-> (ok, text). One ownership rule for resume and stop-all: the unit's group is signalled only while a RECORDED process (wrapper or
        worker) is alive with its recorded start time and group, re-checked before SIGTERM and again before SIGKILL. Recorded processes gone
        but group members still seen, a reused pid, or anything unreadable: signal nothing, report, and the caller does not restart."""
        group = row.get("pid")
        if not group:
            return True, ""
        recs = self._recorded(row)
        signalled = False
        for sig in (signal.SIGTERM, signal.SIGKILL):
            states = [self._rec_state(r) for r in recs]
            if "unknown" in states:
                return False, "a recorded process of the unit cannot be read: nothing signalled"
            if "live" not in states:
                break
            try:
                self.killpg(group, sig)
                signalled = True
            except ProcessLookupError:
                break
            except OSError as exc:
                return False, "cannot signal the old worker group %s (%s)" % (group, exc)
            if sig == signal.SIGTERM:
                self.sleep(self.grace)
            for child in self.children:         # reap our own exited children so a zombie does not look alive
                child.poll()
        here = self._group_exists(group)
        states = [self._rec_state(r) for r in recs]
        if here is False and "unknown" not in states:
            return True, ("stopped the old worker group first" if signalled else "")
        if "live" not in states and here is not False:
            return False, "group %s still has members but no recorded process is alive with its recorded start time: nothing signalled" % group
        return False, "old worker group %s will not stop or cannot be read" % group

    def _checks(self, row):
        """-> (all_ok, [(name, ok, detail)]). Every check re-reads the process."""
        pid, token = row["pid"], row["token"]
        state = self.proc.pid_state(pid)
        epoch = self.proc.start_epoch(pid)
        args = self.proc.argv(pid)
        pg = self.proc.pgid(pid)
        res = [("alive", state == "alive", state),
               ("start_epoch", epoch is not None and epoch == row.get("start_epoch"), "%s vs row %s" % (epoch, row.get("start_epoch"))),
               ("token_in_argv", bool(args) and token in args, "argv readable" if args else "argv unreadable"),
               ("own_group", pg is not None and pg == pid, "pgid %s" % pg)]
        return all(r[1] for r in res), res

    @staticmethod
    def _fmt(res):
        return ", ".join("%s=%s" % (n, "ok" if ok else "FAIL(%s)" % d) for n, ok, d in res)

    def cmd_stop_all(self, apply=False):
        self.apply_mode = bool(apply)
        refused = self._refuse()
        if refused:
            return refused
        lines, code = [], 0
        targets = [r for r in self.board.rows() if r.get("state") == "running" and r.get("pid") and r.get("token")]
        for row in targets:
            uid, pid = row["id"], row["pid"]
            ok, res = self._checks(row)
            head = "%s: pid %s token %s..." % (uid, pid, row["token"][:10])
            if not apply:
                lines.append("%s checks: %s -> %s" % (head, self._fmt(res), "would stop" if ok else "would skip"))
                continue
            gone = self._stop_one(row, lines, head)
            if gone is None:
                code = 4
        if not apply:
            lines.append("nothing stopped (dry run)")
        return code, lines

    def _stop_one(self, row, lines, head):
        """Returns True stopped, False already gone, None skipped (a check failed)."""
        uid, pid = row["id"], row["pid"]
        if self.proc.pid_state(pid) == "dead":
            ok, note = self._sweep(row)           # the wrapper may be gone while its worker still runs
            if not ok:
                lines.append("%s wrapper gone but %s: SKIPPED" % (head, note))
                return None
            if note:
                self.board.set_state(uid, state="needs_look", exit_status="stopped", note="stopped by stop-all (wrapper was gone)")
                lines.append("%s wrapper gone; %s -> needs_look" % (head, note))
                return True
            lines.append("%s already gone, row left as is" % head)
            return False
        ok, res = self._checks(row)
        if not ok:
            lines.append("%s SKIPPED before SIGTERM: %s" % (head, self._fmt(res)))
            return None
        self.killpg(pid, signal.SIGTERM)
        lines.append("%s SIGTERM sent" % head)
        self.sleep(self.grace)
        for child in self.children:      # reap our own exited children so a zombie does not look alive
            child.poll()
        if self.proc.pid_state(pid) != "dead":
            ok, res = self._checks(row)
            if not ok:
                lines.append("%s SKIPPED before SIGKILL: %s" % (head, self._fmt(res)))
                return None
            self.killpg(pid, signal.SIGKILL)
            lines.append("%s SIGKILL sent" % head)
        self.sleep(0.2)                              # let the kernel and our own reaping catch up after SIGKILL before judging
        for child in self.children:
            child.poll()
        ok, note = self._sweep(row)                  # a live-wrapper stop can leave a recorded worker or group members: same rule
        if not ok:
            lines.append("%s stopped the wrapper but %s" % (head, note))
            self.board.set_state(uid, state="needs_look", exit_status="stopped", note=note[:200])
            return None
        self.board.set_state(uid, state="needs_look", exit_status="stopped", note="stopped by stop-all")
        lines.append("%s stopped -> needs_look" % head)
        return True

