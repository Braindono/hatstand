"""hatstand_runtime: ONE runtime for the harness background jobs (shown as HATSTAND in Login Items via the launcher).
Runs every job in schedule.json as a subprocess with its exact args and env, on its existing schedule; catches up one missed run
after sleep; supervises KeepAlive jobs (indexer) with restart backoff; one flock; per-job logs. No model, no network.
Usage: hatstand_runtime.py [--schedule FILE] [--state-dir DIR] [--log-dir DIR] [--next] [--tick-once]
Interface: Runtime(jobs, state_dir, log_dir, spawn=subprocess.Popen).tick(now) -> [names started]; main().
Depends on: hatstand_schedule, stdlib."""
import argparse, datetime as dt, fcntl, json, os, signal, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hatstand_schedule as S

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.environ.get("HARNESS_HOME", "/path/to/Exchange")
TICK = 20
BACKOFF = (10, 30, 120, 300)


class Runtime:
    def __init__(self, jobs, state_dir, log_dir, spawn=subprocess.Popen):
        self.jobs, self.state_dir, self.log_dir, self.spawn = jobs, state_dir, log_dir, spawn
        os.makedirs(state_dir, exist_ok=True)
        os.makedirs(log_dir, exist_ok=True)
        self.sp = os.path.join(state_dir, "state.json")
        try:
            with open(self.sp) as f:
                self.state = json.load(f)
        except (OSError, ValueError):
            self.state = {}
        for k, v in list(self.state.items()):            # an unreadable value means "no state" (baseline again)
            try:
                dt.datetime.fromisoformat(v)
            except (TypeError, ValueError):
                del self.state[k]
        self.running, self.fails, self.retry_at = {}, {}, {}

    def _save(self):
        """Never raises: a full disk must not kill the runtime (in-memory state stays the truth). One line to runtime.err per minute."""
        tmp = "%s.%d.tmp" % (self.sp, os.getpid())
        try:
            with open(tmp, "w") as f:
                json.dump(self.state, f)
            os.replace(tmp, self.sp)
        except OSError as e:
            if time.time() - getattr(self, "_warned", 0) > 60:
                self._warned = time.time()
                try:
                    with open(os.path.join(self.log_dir, "runtime.err"), "a") as lg:
                        lg.write("state not saved: %s\n" % e)
                except OSError:
                    pass
            try:
                os.remove(tmp)
            except OSError:
                pass

    def _last(self, name):
        v = self.state.get(name)
        return dt.datetime.fromisoformat(v) if v else None

    def _start(self, job, now):
        env = dict(os.environ)
        env.update(job.get("env", {}))
        log = open(os.path.join(self.log_dir, job["name"] + ".log"), "a")
        log.write("--- %s start %s\n" % (job["name"], now.isoformat(timespec="seconds")))
        log.flush()
        kw = {"preexec_fn": (lambda n=job["nice"]: os.nice(n))} if job.get("nice") else {}
        try:
            p = self.spawn(job["args"], env=env, cwd=job.get("cwd"), stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **kw)
        except Exception as e:                           # a bad job must never stop the runtime
            log.write("--- %s cannot start: %s\n" % (job["name"], e))
            log.close()
            n = self.fails.get(job["name"], 0)
            self.fails[job["name"]] = n + 1
            self.retry_at[job["name"]] = time.time() + BACKOFF[min(n, len(BACKOFF) - 1)]
            return False
        self.running[job["name"]] = (p, log, time.time())
        self.state[job["name"]] = now.isoformat(timespec="seconds")
        self._save()                                     # right after each start: a crash cannot re-run it
        return True

    def _reap(self):
        for name, (p, log, t0) in list(self.running.items()):
            rc = p.poll()
            if rc is None:
                continue
            log.write("--- %s exit %s\n" % (name, rc))
            log.close()
            del self.running[name]
            job = next(j for j in self.jobs if j["name"] == name)
            if "keepalive" in job:              # restart with backoff; a run that lasted a while resets it
                n = 0 if time.time() - t0 > 300 else self.fails.get(name, 0)
                self.fails[name] = n + 1
                self.retry_at[name] = time.time() + BACKOFF[min(n, len(BACKOFF) - 1)]

    def tick(self, now):
        started = []
        self._reap()
        for job in self.jobs:
            name = job["name"]
            try:
                if name in self.running or time.time() < self.retry_at.get(name, 0):
                    continue
                if "keepalive" in job:
                    if self._start(job, now):
                        started.append(name)
                    continue
                last = self._last(name)
                if last is None and name not in self.state:       # first sight: run now only if the old plist ran at load
                    if job.get("run_at_load") or "every" in job:
                        if self._start(job, now):
                            started.append(name)
                    else:
                        self.state[name] = now.isoformat(timespec="seconds")   # baseline: no catch-up for the past
                    continue
                if S.needs_run(job, last, now) and self._start(job, now):
                    started.append(name)
            except Exception as e:                            # one job's trouble never reaches the others
                self.retry_at[name] = time.time() + BACKOFF[-1]
                try:
                    with open(os.path.join(self.log_dir, name + ".log"), "a") as lg:
                        lg.write("--- %s scheduler error: %s\n" % (name, e))
                except OSError:
                    pass
        self._save()
        return started

    def stop(self, wait=8):
        """Graceful: SIGTERM every child (the indexer used to get this from launchd), wait a few seconds."""
        for name, (p, log, _t) in self.running.items():
            p.terminate()
        end = time.time() + wait
        while self.running and time.time() < end:
            self._reap()
            time.sleep(0.2)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--schedule", default=os.path.join(HERE, "schedule.json"))
    ap.add_argument("--state-dir", default=os.path.join(HOME, "_harness", "hatstand"))
    ap.add_argument("--log-dir", default=os.path.join(HOME, "_logs", "hatstand"))
    ap.add_argument("--next", action="store_true", help="print each job's next run and exit")
    ap.add_argument("--tick-once", action="store_true")
    a = ap.parse_args(argv)
    jobs = S.load(a.schedule)
    now = dt.datetime.now()
    if a.next:
        rt = Runtime(jobs, a.state_dir, a.log_dir)
        for j in jobs:
            n = S.next_run(j, rt._last(j["name"]), now)
            print("%-18s %s" % (j["name"], "supervised (always on)" if n is None else n.strftime("%a %b %d %I:%M %p")))
        return 0
    os.makedirs(a.state_dir, exist_ok=True)
    lock = open(os.path.join(a.state_dir, ".lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("hatstand: another runtime holds the lock; exiting")
        return 2
    rt = Runtime(jobs, a.state_dir, a.log_dir)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))     # launcher forwards SIGTERM
    try:
        while True:
            rt.tick(dt.datetime.now())
            if a.tick_once:
                time.sleep(2)
                rt._reap()
                return 0
            time.sleep(TICK)
    except KeyboardInterrupt:
        rt.stop()
        return 130


if __name__ == "__main__":
    sys.exit(main())
