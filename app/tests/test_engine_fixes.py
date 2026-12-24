"""Regressions for the engine problems found in the December 2026 audit."""

from __future__ import annotations

import os
import sys
import time
from functools import partial
from pathlib import Path

import pytest

from app.core import cloudlinks, diskspace
from app.core.downloader import SegmentedDownload
from app.core.errors import DownloadError
from app.core.manager import DownloadManager
from app.core.models import JobKind, JobStatus
from app.core.ratelimit import RateLimiter
from app.core.settings import Settings
from app.db.database import Database
from app.engines.hls import HlsDownload
from app.engines.smart import option_for_label
from app.tests.conftest import sha256_file, wait_for
from app.tests.media_fixtures import FFMPEG, make_hls
from app.tests.media_server import MediaServer, payload, sha256
from app.tests.network_ports import torrent_port

MB = 1024 * 1024


def _settled(db: Database, job_id: int) -> bool:
    return _status(db, job_id) in (JobStatus.COMPLETED, JobStatus.FAILED)


def _status(db: Database, job_id: int) -> JobStatus:
    job = db.get_job(job_id)
    assert job is not None
    return job.status


# ------------------------------------------------- pause, retry and restart


def test_running_downloads_continue_after_a_restart(server: MediaServer, db: Database, dest: Path):
    data = payload(3 * MB, 5)
    url = server.add("/run.bin", data, chunk_size=32 * 1024, delay_per_chunk=0.03)
    paused_url = server.add("/held.bin", data, chunk_size=32 * 1024, delay_per_chunk=0.03)
    manager = DownloadManager(db, max_concurrent=2)
    running = manager.add_url(url, dest)
    held = manager.add_url(paused_url, dest)
    wait_for(lambda: db.job_downloaded(running.id) > 0 and db.job_downloaded(held.id) > 0)
    manager.pause(held.id)  # the user's own pause must survive the restart
    wait_for(lambda: _status(db, held.id) is JobStatus.PAUSED)
    manager.shutdown()
    assert _status(db, running.id) is JobStatus.PAUSED

    assert db.requeue_unfinished() == 1
    assert _status(db, running.id) is JobStatus.QUEUED
    assert _status(db, held.id) is JobStatus.PAUSED

    again = DownloadManager(db, max_concurrent=2)
    try:
        wait_for(lambda: _status(db, running.id) is JobStatus.COMPLETED, timeout=60)
    finally:
        again.shutdown()
    assert sha256_file(dest / "run.bin") == sha256(data)


def test_downloads_a_dead_process_left_running_are_queued(db: Database, dest: Path):
    job = db.create_job("http://x.test/a", str(dest), "a")
    db.set_job_status(job.id, JobStatus.DOWNLOADING)
    assert db.requeue_unfinished() == 1
    assert _status(db, job.id) is JobStatus.QUEUED


def test_pausing_a_schedule_paused_download_keeps_it_paused(db: Database, dest: Path):
    manager = DownloadManager(db, max_concurrent=0)
    try:
        job = manager.add_url("http://x.test/a.bin", dest)
        db.set_job_status(job.id, JobStatus.PAUSED)
        db.set_auto_resume(job.id)
        manager._paused_by_schedule.add(job.id)
        manager.pause(job.id)
        time.sleep(1.2)  # two scheduler passes with the window open
        assert _status(db, job.id) is JobStatus.PAUSED
        assert db.requeue_unfinished() == 0
    finally:
        manager.shutdown()


def test_pause_stops_a_failed_download_waiting_for_its_retry(db: Database, dest: Path):
    manager = DownloadManager(db, max_concurrent=0)
    try:
        job = manager.add_url("http://x.test/a.bin", dest)
        db.set_job_status(job.id, JobStatus.FAILED, error="connection reset")
        assert manager._schedule_retry(job.id)
        assert next(v for v in manager.snapshot() if v.id == job.id).unsettled
        manager.pause(job.id)
        assert _status(db, job.id) is JobStatus.PAUSED
        assert job.id not in manager._retry_at
        assert not next(v for v in manager.snapshot() if v.id == job.id).unsettled
    finally:
        manager.shutdown()


def test_start_after_a_download_that_failed_for_good_still_starts(db: Database, dest: Path):
    from datetime import datetime

    manager = DownloadManager(db, max_concurrent=0)
    try:
        first = manager.add_url("http://x.test/a.bin", dest)
        second = manager.add_url("http://x.test/b.bin", dest)
        manager.set_job_after(second.id, first.id)
        db.set_job_status(first.id, JobStatus.FAILED, error="http 404")

        def allowed() -> bool:
            jobs = {job.id: job for job in db.list_jobs()}
            return manager._job_allowed(jobs[second.id], {}, jobs, {}, {}, datetime.now())

        assert allowed()
        manager._retry_at[first.id] = time.monotonic() + 600  # a retry is coming
        assert not allowed()
    finally:
        manager._retry_at.clear()
        manager.shutdown()


def test_an_edit_during_a_download_survives_the_engines_own_notes(db: Database, dest: Path):
    job = db.create_job("http://x.test/a.bin", str(dest), "a.bin")
    task = SegmentedDownload(db, job, connections=4)  # holds the options as of now
    db.patch_job_options(job.id, {"tags": "work", "notes": "keep"})
    task._persist_learned_connections(2)
    fresh = db.get_job(job.id)
    assert fresh is not None
    assert fresh.options == {"tags": "work", "notes": "keep", "learned_connections": 2}


# -------------------------------------------------------------- disk space


@pytest.mark.skipif(sys.platform != "win32", reason="NTFS sparse files")
def test_reserving_a_large_file_writes_nothing_and_ends_up_ordinary(db: Database, dest: Path):

    job = db.create_job("http://x.test/a.iso", str(dest), "a.iso")
    job.total_size = 512 * MB
    task = SegmentedDownload(db, job, connections=1)
    started = time.monotonic()
    task._preallocate(job.part_path)
    assert time.monotonic() - started < 2
    assert job.part_path.stat().st_size == 512 * MB
    assert diskspace.allocated_bytes(job.part_path) < MB


@pytest.mark.skipif(sys.platform != "win32", reason="NTFS sparse files")
def test_a_finished_download_is_not_left_sparse(server: MediaServer, db: Database, dest: Path):
    data = payload(2 * MB, 8)
    job = db.create_job(server.add("/a.iso", data), str(dest), "a.iso")
    assert SegmentedDownload(db, job, connections=4).run() is JobStatus.COMPLETED
    # Windows refuses to mount sparse ISOs.
    attributes = getattr(os.stat(dest / "a.iso"), "st_file_attributes", 0)
    assert not attributes & 0x200  # FILE_ATTRIBUTE_SPARSE_FILE
    assert sha256_file(dest / "a.iso") == sha256(data)


def test_space_already_taken_by_the_part_file_is_not_asked_for_again(db: Database, dest: Path):
    job = db.create_job("http://x.test/a.bin", str(dest), "a.bin")
    task = SegmentedDownload(db, job, connections=1)
    job.part_path.write_bytes(b"\0" * (4 * MB))  # really on disk
    assert task._bytes_still_needed(job.part_path, 4 * MB) == 0
    assert task._bytes_still_needed(job.part_path, 5 * MB) <= MB


def test_a_full_drive_is_a_plain_permanent_error(dest: Path, monkeypatch: pytest.MonkeyPatch):
    from app.core.manager import _is_transient_error

    monkeypatch.setattr(diskspace, "free_bytes", lambda _folder: 100 * MB)
    diskspace.ensure_space(dest, 10 * MB)
    with pytest.raises(DownloadError) as caught:
        diskspace.ensure_space(dest, 3 * 1024 * MB)
    assert "3.0 GB still needed, 100.0 MB free" in str(caught.value)
    assert not _is_transient_error(str(caught.value))


# ---------------------------------------------------------------- torrents


@pytest.fixture()
def seeded(tmp_path: Path):
    """A two-file torrent and a local seeder for it."""
    lt = pytest.importorskip("libtorrent")
    from app.engines.torrent import create_torrent_file

    source = tmp_path / "seed" / "pack"
    source.mkdir(parents=True)
    (source / "mine.bin").write_bytes(payload(300_000, 1))
    (source / "new.bin").write_bytes(payload(3 * MB, 2))
    data = create_torrent_file(source)
    seeder = lt.session(
        {
            "listen_interfaces": f"127.0.0.1:{torrent_port()}",
            "enable_dht": False,
            "enable_upnp": False,
            "enable_natpmp": False,
            "enable_lsd": False,
            "upload_rate_limit": 0,
        }
    )
    params = lt.add_torrent_params()
    params.ti = lt.torrent_info(lt.bdecode(data))
    params.save_path = str(source.parent)
    handle = seeder.add_torrent(params)
    wait_for(lambda: handle.status().is_seeding, interval=0.1)
    yield source, data, seeder, handle
    seeder.remove_torrent(handle)


def _torrent_settings(db: Database) -> Settings:
    settings = Settings(db)
    settings.torrent_port = torrent_port()
    settings.torrent_dht = settings.torrent_upnp = settings.torrent_natpmp = False
    return settings


@pytest.mark.parametrize("use_magnet", [False, True])
def test_cancelling_a_torrent_keeps_files_that_were_already_there(
    db: Database, tmp_path: Path, seeded, use_magnet: bool
):
    from app.engines.torrent import magnet_from_torrent

    source, data, seeder, handle = seeded
    handle.set_upload_limit(200_000)  # slow enough to cancel half-way
    dest = tmp_path / "dl"
    (dest / "pack").mkdir(parents=True)
    own = (source / "mine.bin").read_bytes()
    (dest / "pack" / "mine.bin").write_bytes(own)
    torrent = tmp_path / "pack.torrent"
    torrent.write_bytes(data)
    manager = DownloadManager(db, settings=_torrent_settings(db), max_concurrent=1)
    try:
        job = manager.add_torrent(
            magnet_from_torrent(data) if use_magnet else str(torrent),
            dest_dir=dest,
            options={"peers": [f"127.0.0.1:{seeder.listen_port()}"]},
        )
        wait_for(lambda: (dest / "pack" / "new.bin").exists(), timeout=60, interval=0.05)
        manager.cancel(job.id)
        wait_for(lambda: _status(db, job.id) is JobStatus.CANCELLED, interval=0.05)
        assert (dest / "pack" / "mine.bin").read_bytes() == own
        assert not (dest / "pack" / "new.bin").exists()  # its own data does go
    finally:
        manager.shutdown()


def test_removing_a_seeding_torrent_ends_the_seeding(db: Database, tmp_path: Path, seeded):
    from app.engines.torrent import SESSION

    _source, data, seeder, _handle = seeded
    dest = tmp_path / "dl"
    dest.mkdir()
    torrent = tmp_path / "pack.torrent"
    torrent.write_bytes(data)
    manager = DownloadManager(db, settings=_torrent_settings(db), max_concurrent=1)
    try:
        job = manager.add_torrent(
            str(torrent),
            dest_dir=dest,
            options={"peers": [f"127.0.0.1:{seeder.listen_port()}"]},
        )
        wait_for(lambda: _status(db, job.id) is JobStatus.COMPLETED, timeout=60, interval=0.1)
        done = db.get_job(job.id)
        assert done is not None
        info_hash = str(done.options["info_hash"])
        assert SESSION.find(info_hash) is not None
        manager.remove(job.id, force=True)
        wait_for(lambda: SESSION.find(info_hash) is None, interval=0.1)
        assert (dest / "pack" / "new.bin").stat().st_size == 3 * MB  # finished files stay
    finally:
        manager.shutdown()


def test_a_stalled_torrent_gives_its_slot_away(db: Database, dest: Path):
    class Task:
        bytes_downloaded = 0

        def __init__(self, stalled: bool) -> None:
            self.stalled = stalled

    manager = DownloadManager(db, max_concurrent=2)
    manager.shutdown()
    manager._active = {1: Task(True), 2: Task(False)}  # type: ignore[dict-item]
    assert manager._slots_used() == 1
    manager._active = {n: Task(True) for n in range(5)}  # type: ignore[misc]
    assert manager._slots_used() == 3  # never more than one extra set
    manager._active = {}


# ------------------------------------------------------- videos and streams


@pytest.mark.skipif(FFMPEG is None, reason="needs FFmpeg")
def test_a_second_video_with_the_same_title_is_downloaded_too(
    server: MediaServer, db: Database, dest: Path, tmp_path: Path
):
    import subprocess

    bodies = []
    for index, size in enumerate(("160x120", "320x240")):
        clip = tmp_path / f"{index}.mp4"
        subprocess.run(
            f"{FFMPEG}|-y|-loglevel|error|-f|lavfi|-i|testsrc=s={size}:d=2|-pix_fmt|yuv420p|{clip}".split(
                "|"
            ),
            check=True,
        )
        bodies.append(clip.read_bytes())
    settings = Settings(db)
    settings.auto_retry = False
    settings.ffmpeg_path = str(FFMPEG)
    manager = DownloadManager(db, settings=settings, max_concurrent=1)
    names = []
    try:
        for index, body in enumerate(bodies):
            url = server.add(f"/{index}/Clip.mp4", body, content_type="video/mp4")
            option = option_for_label("best")
            assert option is not None
            job = manager.add_smart_entry(url, "Clip", option, dest_dir=dest)
            wait_for(partial(_settled, db, job.id), timeout=60)
            done = db.get_job(job.id)
            assert done is not None and done.status is JobStatus.COMPLETED, done
            names.append(done.filename)
    finally:
        manager.shutdown()
    assert names == ["Clip.mp4", "Clip (1).mp4"]
    assert (dest / names[1]).stat().st_size > (dest / names[0]).stat().st_size


@pytest.mark.skipif(FFMPEG is None, reason="needs FFmpeg")
def test_a_stream_is_not_saved_without_its_sound(
    server: MediaServer, db: Database, dest: Path, tmp_path: Path
):
    for name, content in make_hls(tmp_path / "video", seconds=2).items():
        kind = "application/vnd.apple.mpegurl" if name.endswith(".m3u8") else "video/mp2t"
        server.add(f"/video/{name}", content, content_type=kind)
    job = db.create_job(
        server.url("/master.m3u8"),
        str(dest),
        "talk.mp4",
        kind=JobKind.HLS,
        options={
            "variant_url": server.url("/video/index.m3u8"),
            "audio_url": server.url("/gone/audio.m3u8"),
        },
    )
    status = HlsDownload(db, job, ffmpeg_path=FFMPEG, max_attempts=1).run()
    assert status is JobStatus.FAILED
    assert not (dest / "talk.mp4").exists()


@pytest.mark.skipif(FFMPEG is None, reason="needs FFmpeg")
def test_streams_respect_a_speed_limit(
    server: MediaServer, db: Database, dest: Path, tmp_path: Path
):
    files = make_hls(tmp_path / "video", seconds=2)
    total = sum(len(body) for name, body in files.items() if not name.endswith(".m3u8"))
    for name, content in files.items():
        kind = "application/vnd.apple.mpegurl" if name.endswith(".m3u8") else "video/mp2t"
        server.add(f"/video/{name}", content, content_type=kind)
    job = db.create_job(server.url("/video/index.m3u8"), str(dest), "talk.mp4", kind=JobKind.HLS)
    limiter = RateLimiter(total // 2)  # one second of burst, one second of waiting
    started = time.monotonic()
    assert HlsDownload(db, job, ffmpeg_path=FFMPEG, limiters=(limiter,)).run() is (
        JobStatus.COMPLETED
    )
    assert time.monotonic() - started >= 0.8


# ------------------------------------------------------------------- cloud


def test_listed_names_survive_url_syntax_characters():
    from urllib.parse import unquote, urlsplit

    from app.engines.cloud import _child_url, suggested_filename

    url = _child_url("sftp://nas", "/a b", "50% #1?.bin")
    assert unquote(urlsplit(url).path) == "/a b/50% #1?.bin"
    assert suggested_filename(url) == "50% #1?.bin"


def test_reddit_share_links_are_left_alone():
    share = "https://www.reddit.com/r/videos/s/AbC123xyz"
    assert cloudlinks.direct_download_url(share) in (None, share)


def test_a_cancelled_torrent_is_flushed_before_its_files_are_deleted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """On a slow drive, a write still waiting inside libtorrent put a file back
    after it was deleted. So: stop, let the writes finish, remove, delete."""
    pytest.importorskip("libtorrent")
    from types import SimpleNamespace

    from app.engines import torrent

    steps: list[str] = []
    late = tmp_path / "new.bin"
    late.write_bytes(b"start")

    def flush(_handle: object, *, timeout: float) -> None:
        steps.append("flush")
        late.write_bytes(b"the late write")

    handle = SimpleNamespace(pause=lambda: steps.append("pause"), torrent_file=lambda: object())
    monkeypatch.setattr(torrent, "_torrent_files", lambda _info: [(0, "mine.bin"), (1, "new.bin")])
    monkeypatch.setattr(torrent.SESSION, "flush_disk", flush)
    monkeypatch.setattr(torrent.SESSION, "remove", lambda _handle: steps.append("remove"))
    (tmp_path / "mine.bin").write_bytes(b"mine")
    job = SimpleNamespace(dest_dir=str(tmp_path), options={"existing_files": [0]})
    torrent.remove_torrent(handle, job, delete_files=True)  # type: ignore[arg-type]
    assert steps == ["pause", "flush", "remove"]
    assert [path.name for path in tmp_path.iterdir()] == ["mine.bin"]
