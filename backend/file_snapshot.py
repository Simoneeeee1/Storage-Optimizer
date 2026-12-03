import os
import stat

from backend.scanner import get_full_hash


def capture_file_snapshot(path: str) -> dict | None:
    try:
        before = os.stat(path, follow_symlinks=False)
        if not stat.S_ISREG(before.st_mode):
            return None
        digest = get_full_hash(path)
        after = os.stat(path, follow_symlinks=False)
        if not digest or (before.st_size, before.st_mtime_ns, before.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino):
            return None
        return {"file_size_bytes": before.st_size, "file_mtime_ns": before.st_mtime_ns, "file_hash": digest}
    except OSError:
        return None
