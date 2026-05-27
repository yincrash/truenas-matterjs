"""Cross-platform shim for truenas_os_pyutils.io.

Provides `atomic_write` with the same signature used by truenas/apps_validation,
but skips the Linux-only openat2 / renameat2 path. Suitable for off-TrueNAS
development on macOS/Linux.
"""

from contextlib import contextmanager
import os
import tempfile


@contextmanager
def atomic_write(target, mode="w", *, tmppath=None, uid=-1, gid=-1, perms=0o644, noclobber=False):
    target = os.fspath(target)
    target_dir = tmppath or os.path.dirname(target) or "."
    binary = "b" in mode
    fd, tmpfile = tempfile.mkstemp(dir=target_dir, prefix=".tmp.atomic.", text=not binary)
    try:
        with os.fdopen(fd, mode) as f:
            yield f
            f.flush()
            os.fsync(f.fileno())
        try:
            os.chmod(tmpfile, perms)
        except OSError:
            pass
        if uid != -1 or gid != -1:
            try:
                os.chown(tmpfile, uid, gid)
            except OSError:
                pass
        if noclobber and os.path.exists(target):
            raise FileExistsError(target)
        os.replace(tmpfile, target)
    except BaseException:
        try:
            os.unlink(tmpfile)
        except FileNotFoundError:
            pass
        raise
