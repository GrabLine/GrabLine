"""Free-space checks shared by every download engine.

The direct downloader always refused to start a file that could not fit. The
video, stream, torrent and cloud engines wrote until the drive was full, which
breaks far more than the download. They all ask here now.
"""

from __future__ import annotations

import errno
import shutil
import sys
import time
from pathlib import Path

from app.core.errors import DownloadError

#: Never fill a drive to the brim (S6).
MARGIN = 64 * 1024 * 1024


def free_bytes(folder: Path) -> int | None:
    """Free space on the drive holding ``folder``; None when it cannot be read
    (some network shares), which must never block a download."""
    for candidate in (folder, *folder.parents):
        try:
            return shutil.disk_usage(candidate).free
        except FileNotFoundError:
            continue  # not created yet: its parent is on the same drive
        except OSError:
            return None
    return None


def allocated_bytes(path: Path) -> int:
    """Bytes ``path`` really occupies on disk, which for a sparse or reserved
    file has nothing to do with its apparent size. 0 when it does not exist."""
    if sys.platform == "win32":
        from app.core import winfile

        return winfile.allocated_size(str(path))
    else:
        try:
            return path.stat().st_blocks * 512
        except OSError:
            return 0


def _readable(size: int) -> str:
    value = float(max(0, size))
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024:
            return f"{value:.0f} {unit}" if unit in ("B", "KB") else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def ensure_space(folder: Path, needed: int) -> None:
    """Raise when ``needed`` more bytes would not fit next to the margin."""
    free = free_bytes(folder)
    if free is not None and free < needed + MARGIN:
        # "not enough free disk" is what marks this failure as permanent: see
        # manager._PERMANENT_ERROR_MARKERS.
        raise DownloadError(
            "not enough free disk space for this download "
            f"({_readable(needed)} still needed, {_readable(free)} free)"
        )


class SpaceGuard:
    """Rate-limited "is the drive about to fill up?" check for engines that do
    not know the final size up front. Cheap enough to call per chunk."""

    INTERVAL = 2.0

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._next = 0.0

    def check(self) -> None:
        now = time.monotonic()
        if now < self._next:
            return
        self._next = now + self.INTERVAL
        ensure_space(self._folder, 0)


def failure_text(folder: str | Path, exc: OSError) -> str:
    """The stored error for a file operation that failed while downloading."""
    try:
        Path(folder).mkdir(parents=True, exist_ok=True)
    except PermissionError:
        return f"permission denied: {folder}"
    except OSError:
        return f"the download folder is not available: {folder}"
    if exc.errno in (errno.ENOSPC, errno.EACCES, errno.EPERM, errno.EROFS):
        return str(exc)
    return "unexpected internal error (see log)"
