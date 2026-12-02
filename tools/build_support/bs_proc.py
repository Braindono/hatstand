"""bs_proc: macOS process inspection for the build-support runner.

What it does: reads pid state, start time, argv, process-group id and the pid
table through os.kill, libproc and sysctl (ctypes; no `ps`), finds processes by
start token, and keeps a "canary" process proving this runner can see earlier
processes. Every reader returns None (unknown) rather than guessing.
Depends on: stdlib only (ctypes, os, json, secrets, subprocess). Darwin only.

Interface:
  TOKEN_RE, new_token()
  pid_state(pid, _kill=os.kill) -> "alive" | "dead" | "unknown"
  start_epoch(pid) -> int | None      argv(pid) -> list[str] | None
  pgid(pid) -> int | None             list_pids() -> list[int] | None
  find_token(token, _list, _argv) -> list[int] | None
  find_orphans(known_tokens, _list, _argv) -> list[(pid, token)] | None
  ensure_canary(state_dir, spawn=subprocess.Popen) -> (status, detail)
"""
import ctypes
import ctypes.util
import json
import os
import signal
import re
import secrets
import struct
import subprocess
import sys
import tempfile
import time

# \Z (not $) so a trailing newline is not accepted as part of a token.
TOKEN_RE = re.compile(r"^BSTK-[0-9a-f]{32}\Z")

PROC_PIDTBSDINFO = 3
PROC_ALL_PIDS = 1
BSDINFO_SIZE = 136
BSDINFO_START_OFFSET = 120
CTL_KERN, KERN_PROCARGS2 = 1, 49

_libc = ctypes.CDLL(ctypes.util.find_library("c") or "/usr/lib/libSystem.B.dylib", use_errno=True)
_libproc = ctypes.CDLL(ctypes.util.find_library("proc") or "/usr/lib/libproc.dylib", use_errno=True)


def new_token():
    return "BSTK-" + secrets.token_hex(16)


def pid_state(pid, _kill=os.kill):
    """ESRCH = dead; ok = alive; EPERM or anything else = unknown."""
    try:
        _kill(pid, 0)
    except ProcessLookupError:
        return "dead"
    except Exception:
        return "unknown"
    return "alive"


def start_epoch(pid):
    try:
        buf = ctypes.create_string_buffer(BSDINFO_SIZE)
        n = _libproc.proc_pidinfo(int(pid), PROC_PIDTBSDINFO, 0, buf, BSDINFO_SIZE)
        if n < BSDINFO_START_OFFSET + 8:
            return None
        return int(struct.unpack_from("<Q", buf.raw, BSDINFO_START_OFFSET)[0]) or None
    except Exception:
        return None


def argv(pid, tries=4):
    """argv strings via sysctl KERN_PROCARGS2; None when unreadable."""
    raw = _procargs_raw(pid, tries)
    try:
        return _parse_procargs(raw) if raw else None
    except Exception:
        return None


def _procargs_raw(pid, tries=4):
    """Raw KERN_PROCARGS2 bytes or None. Retries briefly: right after a spawn the call can fail or show the pre-exec image for a moment
    (found by looping the real tests); a persistent failure is still None, and every caller treats None as unknown, never as dead."""
    for i in range(tries):
        try:
            mib = (ctypes.c_int * 3)(CTL_KERN, KERN_PROCARGS2, int(pid))
            size = ctypes.c_size_t(0)
            if _libc.sysctl(mib, 3, None, ctypes.byref(size), None, 0) == 0 and size.value >= 8:
                buf = ctypes.create_string_buffer(size.value)
                if _libc.sysctl(mib, 3, buf, ctypes.byref(size), None, 0) == 0:
                    return buf.raw[:size.value]
        except Exception:
            return None
        if i + 1 < tries:
            time.sleep(0.05)
    return None


def _parse_procargs(raw):
    argc = struct.unpack_from("<i", raw, 0)[0]
    i = 4
    end = raw.find(b"\0", i)           # exec path
    if end < 0:
        return None
    i = end
    while i < len(raw) and raw[i] == 0:  # padding NULs
        i += 1
    out = []
    while len(out) < argc and i <= len(raw):
        end = raw.find(b"\0", i)
        if end < 0:
            end = len(raw)
        out.append(raw[i:end].decode("utf-8", "replace"))
        i = end + 1
    return out if len(out) == argc else None


def pgid(pid):
    try:
        return os.getpgid(pid)
    except Exception:
        return None


def list_pids():
    try:
        need = _libproc.proc_listpids(PROC_ALL_PIDS, 0, None, 0)
        if need <= 0:
            return None
        count = need // 4 + 64
        buf = (ctypes.c_int * count)()
        got = _libproc.proc_listpids(PROC_ALL_PIDS, 0, buf, count * 4)
        if got <= 0:
            return None
        return [buf[k] for k in range(got // 4) if buf[k] > 0]
    except Exception:
        return None


def _scan_argv(p):
    return argv(p, 1)       # a whole-table scan must not retry each unreadable system pid


def owner_uid(pid):
    """uid of a process (proc_bsdinfo pbi_uid at byte 20) or None."""
    buf = ctypes.create_string_buffer(136)
    try:
        n = _libproc.proc_pidinfo(int(pid), 3, 0, buf, 136)
    except Exception:
        return None
    return struct.unpack_from("<I", buf.raw, 20)[0] if n > 0 else None


def find_token(token, _list=list_pids, _argv=_scan_argv, _uid=None):
    pids = _list()
    if pids is None:
        return None
    hits = []
    _uid = _uid or owner_uid
    for p in pids:
        a = _argv(p)
        if a and token in a:
            hits.append(p)
        elif a is None and _uid(p) == os.getuid():
            return None          # one of OUR processes cannot be read: "none found" would be a guess, so the answer is unknown
    return hits


def find_orphans(known_tokens, _list=list_pids, _argv=_scan_argv):
    pids = _list()
    if pids is None:
        return None
    out = []
    for p in pids:
        for el in (_argv(p) or []):
            if TOKEN_RE.match(el) and el not in known_tokens:
                out.append((p, el))
    return out


def _write_atomic(path, data):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".canary.")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def stop_canary(state_dir, _kill=os.kill):
    """SIGTERM the canary only if pid, start time and token in argv still match canary.json, then remove the file. Returns a plain sentence."""
    path = os.path.join(state_dir, "canary.json")
    try:
        with open(path) as fh:
            c = json.load(fh)
    except (OSError, ValueError):
        return "no canary file, nothing to stop"
    pid, token = c.get("pid"), c.get("token")
    if pid_state(pid) != "alive":
        os.remove(path)
        return "canary process already gone; file removed"
    a = argv(pid)
    if start_epoch(pid) != c.get("start_epoch") or not a or token not in a:
        return "canary pid %s does not match its record (start time or token): not signalled, file kept" % pid
    _kill(pid, signal.SIGTERM)
    os.remove(path)
    return "canary pid %s stopped; file removed" % pid


def ensure_canary(state_dir, spawn=subprocess.Popen, _kill=os.kill,
                  _start_epoch=None, _argv=None, seconds=600, create=True):
    """Return ("ok"|"created"|"blind"|"missing", detail). "created" means refuse this run. With create=False (a dry run) nothing is started:
    a missing or dead canary is "missing". The canary lives `seconds` (default 10 minutes)."""
    _start_epoch = _start_epoch or start_epoch
    _argv = _argv or argv
    path = os.path.join(state_dir, "canary.json")
    old = None
    try:
        with open(path) as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = None
    if isinstance(old, dict) and "pid" in old:
        state = pid_state(old["pid"], _kill=_kill)
        if state == "unknown":
            return "blind", "canary pid %s: kill 0 gives unknown (permission or unreadable)" % old["pid"]
        if state == "alive":
            ep = _start_epoch(old["pid"])
            av = _argv(old["pid"])
            if ep is None or av is None:
                return "blind", "canary alive but start time or argv unreadable"
            if ep != old.get("start_epoch") or old.get("token") not in av:
                return "blind", "canary pid is alive but start time or token differ (recycled pid?)"
            return "ok", "canary pid %s seen" % old["pid"]
    if not create:
        return "missing", "canary missing: a dry run starts nothing; run once with --apply to create it"
    token = new_token()
    child = spawn([sys.executable, "-c", "import time; time.sleep(%d)" % int(seconds), token],
                  start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)   # never hold the caller's pipe
    ep = _start_epoch(child.pid)
    os.makedirs(state_dir, exist_ok=True)
    _write_atomic(path, {"pid": child.pid, "start_epoch": ep, "token": token})
    return "created", "new canary pid %s; refuse this run, a first run cannot prove it sees earlier processes" % child.pid
