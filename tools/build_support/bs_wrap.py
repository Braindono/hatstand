"""bs_wrap: run one worker command and record its exit status in a file.

Usage: python3 bs_wrap.py TOKEN STATUS_FILE -- cmd arg...
TOKEN must match bs_proc.TOKEN_RE (else exit 2). The child inherits stdio;
SIGTERM and SIGINT are forwarded to it. STATUS_FILE (written atomically) holds
JSON {"token","exit","ended"} (+ "error" when the child could not start, exit
127). Exit code = child's (128+n when the child died of signal n; TERM -> 143).
Depends on: bs_proc (TOKEN_RE), stdlib.
Interface: run(token, status_file, cmd, _popen=subprocess.Popen) -> int; main(argv) -> int
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bs_proc  # noqa: E402


def _write_status(path, data):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), prefix=".wrap.")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def run(token, status_file, cmd, _popen=subprocess.Popen):
    rec = {"token": token}
    try:
        child = _popen(cmd)
    except Exception as e:
        rec.update(exit=127, ended=time.time(), error=str(e))
        _write_status(status_file, rec)
        return 127
    try:      # who the worker is (pid, start time, group), so a later stop signals only a process that still matches this record
        _write_status(status_file + ".worker", {"token": token, "worker_pid": child.pid,
                                                "worker_start_epoch": bs_proc.start_epoch(child.pid), "pgid": os.getpgid(0)})
    except Exception:
        pass
    prev = {}
    for sig in (signal.SIGTERM, signal.SIGINT):
        prev[sig] = signal.signal(sig, lambda s, f: _forward(child, s))
    try:
        while True:
            try:
                code = child.wait()
                break
            except InterruptedError:
                continue
    finally:
        for sig, h in prev.items():
            signal.signal(sig, h)
    rec.update(exit=code, ended=time.time())
    _write_status(status_file, rec)
    return code if code >= 0 else 128 - code


def _forward(child, sig):
    try:
        child.send_signal(sig)
    except Exception:
        pass


def main(argv):
    if len(argv) < 4 or not bs_proc.TOKEN_RE.match(argv[0]) or argv[2] != "--":
        sys.stderr.write("usage: bs_wrap.py TOKEN STATUS_FILE -- cmd arg...\n")
        return 2
    return run(argv[0], argv[1], argv[3:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
