# VENDORED (0.27.6) from the harness-ops Hub data tool hd_lock.py, source sha256 9a662e7f9eab7094c3837601b274520b49f4edb6337e42a502b1676c2051703f. Reviewed with the plugin release; never loaded from Exchange. Change it only through a release.
"""hd_lock: one writer at a time per collection (spec rule 4): flock on hub_data/_locks/<c>.lock, waiting up to WAIT seconds, then a
clear refusal. Readers never lock. Interface: locked(root, name, wait=WAIT) context manager; raises Busy. Depends on: hd_store (safe paths)."""
import contextlib, fcntl, os, time
import hd_store

WAIT = 10.0


class Busy(Exception):
    pass


@contextlib.contextmanager
def locked(root, name, wait=WAIT):
    d = hd_store.safe_dir(os.path.join(root, "_locks"))
    fd = os.open(os.path.join(d, name + ".lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        end = time.time() + wait
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB); break
            except OSError:
                if time.time() >= end:
                    raise Busy("%s is busy (another write holds its lock); try again" % name)
                time.sleep(0.05)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
