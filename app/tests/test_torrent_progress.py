"""Progress while verified pieces are still queued for disk writes.

libtorrent's total_done counts a piece once its hash passes, before it is
written; is_finished waits for the write. On a slow or nearly full drive the
row used to sit at 100% "Downloading" for minutes. These fakes replay that
window without a real swarm.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.core.models import JobKind, JobStatus
from app.core.settings import Settings
from app.db.database import Database
from app.engines import torrent as torrent_engine
from app.engines.torrent import TorrentDownload, _bytes_on_disk

PIECE = 4 * 1024 * 1024
PIECES = 4
TOTAL = PIECE * (PIECES - 1) + 1000  # short last piece


class _Errc:
    def value(self) -> int:
        return 0


@dataclass
class _Status:
    total_done: int
    total_wanted: int
    is_finished: bool
    download_payload_rate: int = 0
    has_metadata: bool = True
    errc: _Errc = field(default_factory=_Errc)


class _Info:
    def num_pieces(self) -> int:
        return PIECES

    def piece_size(self, piece: int) -> int:
        return PIECE if piece < PIECES - 1 else 1000

    def name(self) -> str:
        return "movie"

    def total_size(self) -> int:
        return TOTAL

    def layout(self) -> Any:
        return SimpleNamespace(num_files=lambda: 0)


class _Handle:
    """All pieces hash-checked from the start; ``written`` of them on disk."""

    def __init__(self, steps: list[int]) -> None:
        self._steps = steps  # pieces on disk at each status() call
        self.written = 0

    def status(self) -> _Status:
        self.written = self._steps.pop(0) if self._steps else PIECES
        return _Status(TOTAL, TOTAL, is_finished=self.written == PIECES)

    def have_piece(self, piece: int) -> bool:
        return piece < self.written

    def torrent_file(self) -> _Info:
        return _Info()

    def pause(self) -> None:
        pass

    resume = pause

    def unset_flags(self, _flags: Any) -> None:
        pass


def test_bytes_on_disk_counts_written_pieces_and_never_reads_full() -> None:
    handle = _Handle([])
    handle.written = 2
    assert _bytes_on_disk(handle, TOTAL) == 2 * PIECE
    handle.written = PIECES
    assert _bytes_on_disk(handle, TOTAL) == TOTAL - 1


def test_bytes_on_disk_falls_back_when_libtorrent_read_fails() -> None:
    class Broken(_Handle):
        def torrent_file(self) -> Any:
            raise RuntimeError("invalid torrent handle used")

    assert _bytes_on_disk(Broken([]), TOTAL) == TOTAL - 1


def test_poll_shows_disk_progress_until_finished(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(torrent_engine, "_POLL_SECONDS", 0)
    monkeypatch.setattr(torrent_engine, "_PERSIST_SECONDS", 0)
    monkeypatch.setattr(torrent_engine.SESSION, "flush_disk", lambda handle: None)
    job = db.create_job("movie.torrent", str(tmp_path), "movie", kind=JobKind.TORRENT)
    task = TorrentDownload(db, job, settings=Settings(db))
    task._named = True  # skip the metadata rename

    seen: list[int] = []
    original = db.update_job_downloaded

    def record(job_id: int, downloaded: int) -> None:
        seen.append(downloaded)
        original(job_id, downloaded)

    monkeypatch.setattr(db, "update_job_downloaded", record)
    handle = _Handle([0, 1, 3, PIECES])

    assert task._poll(handle) is JobStatus.COMPLETED
    # While writes lag, the bar follows the disk and stays below 100%.
    assert seen[:3] == [0, PIECE, 3 * PIECE]
    assert all(value < TOTAL for value in seen[:3])
    fresh = db.get_job(job.id)
    assert fresh is not None
    assert fresh.status is JobStatus.COMPLETED
    assert fresh.downloaded == TOTAL
