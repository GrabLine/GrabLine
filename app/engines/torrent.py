"""The torrent engine, built on libtorrent (the library behind qBittorrent).

One shared session carries DHT, Peer Exchange, UPnP/NAT-PMP port mapping and
the rate limits; each GrabLine job is one torrent handle in it. A job is
COMPLETED when the data is on disk - seeding then continues in the background
until the seed-ratio limit (or immediately stops when seeding is off), so the
queue behaves like a download manager while the session behaves like a
torrent client.

Sources accepted: a magnet link, a local .torrent file, or an http(s) URL to
a .torrent (fetched with httpx first - clicking a .torrent link on a website
opens it here instead of saving a file).
"""

from __future__ import annotations

import contextlib
import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from app.core import diskspace, net
from app.core.errors import DownloadError
from app.core.models import Job, JobStatus
from app.core.settings import Settings
from app.db.database import Database

log = logging.getLogger(__name__)

_POLL_SECONDS = 0.5
_PERSIST_SECONDS = 0.3
_RATIO_TICK_SECONDS = 5.0
#: A torrent that moved nothing for this long (a dead magnet, no seeds) stops
#: holding a download slot. It keeps trying; others may start beside it.
_STALLED_SECONDS = 120.0
#: Stored as the error of a second download of a torrent that is still running
#: (app/core/friendly.py translates it).
ALREADY_HERE = "this torrent is already in your downloads"

#: Job option: indexes of the torrent's files that were already in the folder
#: before this job first ran. Those are the user's own and are never deleted.
_KEEP_OPTION = "existing_files"
_DHT_ROUTERS = "router.bittorrent.com:6881,router.utorrent.com:6881,dht.transmissionbt.com:6881"


def _lt() -> Any:
    """Import libtorrent lazily so the app starts even if the wheel is
    missing; the first torrent action then raises a friendly error."""
    try:
        import libtorrent
    except ImportError as exc:  # pragma: no cover - packaging problem
        raise DownloadError(
            "torrent support needs the libtorrent package (pip install libtorrent)"
        ) from exc
    return libtorrent


def _bytes_on_disk(handle: Any, total: int) -> int:
    """Bytes of the pieces libtorrent has written to disk, capped just below
    ``total`` so the bar never reads 100% before the job is COMPLETED.

    ``have_piece`` is true only once a piece is hash-checked and flushed, unlike
    ``total_done``. A piece that spans a skipped file counts in full, hence the
    cap. Only called for the short tail after every piece passed its check."""
    cap = max(total - 1, 0)
    try:
        info = handle.torrent_file()
        if info is None:
            return cap
        written = sum(
            int(info.piece_size(piece))
            for piece in range(int(info.num_pieces()))
            if handle.have_piece(piece)
        )
    except Exception:  # opaque libtorrent read; progress text is not worth a failure
        log.debug("on-disk progress read failed", exc_info=True)
        return cap
    return min(written, cap)


@dataclass(frozen=True)
class TorrentFileEntry:
    index: int  # the libtorrent file index - priorities align to this
    path: str
    size: int


@dataclass(frozen=True)
class TorrentMeta:
    name: str
    total_size: int
    files: tuple[TorrentFileEntry, ...]
    comment: str = ""
    trackers: tuple[str, ...] = ()
    num_raw_files: int = 0  # including hidden pad files - priority list length
    #: Lowercase hex info-hash, v1 for preference - the one to show and store.
    info_hash: str = ""
    #: Every hash form this torrent answers to; see :func:`hash_forms`.
    info_hashes: tuple[str, ...] = ()

    def priorities_for(self, skipped: set[int]) -> list[int]:
        """A full libtorrent priority list: normal (4) everywhere, 0 for the
        real-file indices in ``skipped``."""
        priorities = [4] * max(self.num_raw_files, len(self.files))
        for index in skipped:
            if 0 <= index < len(priorities):
                priorities[index] = 0
        return priorities


def is_torrent_source(text: str) -> bool:
    """Does this string belong to the torrent engine? (magnet URI, .torrent
    path or URL)."""
    stripped = text.strip()
    if stripped.lower().startswith("magnet:"):
        return "xt=" in stripped
    return stripped.lower().split("?")[0].endswith(".torrent")


def magnet_display_name(magnet: str) -> str | None:
    """The dn= parameter of a magnet link, if present."""
    from urllib.parse import parse_qs, unquote, urlsplit

    query = parse_qs(urlsplit(magnet).query)
    names = query.get("dn")
    return unquote(names[0]) if names else None


def fetch_torrent_bytes(source: str, proxy: str | None = None, *, insecure: bool = False) -> bytes:
    """The raw .torrent contents for a local path or http(s) URL.

    Goes through net.build_client so the fetch carries the same proxy,
    browser-like User-Agent and certificate policy as every other HTTP request
    the app makes - a .torrent hosted on a self-signed tracker the user has
    allowed should not be the one request that still refuses to load."""
    if source.lower().startswith(("http://", "https://")):
        try:
            with net.build_client(
                proxy=proxy or None, insecure=insecure, follow_redirects=True, timeout=30
            ) as client:
                response = client.get(source)
                response.raise_for_status()
        except httpx.HTTPError as exc:
            raise DownloadError(f"could not fetch the .torrent file ({exc})") from exc
        return response.content
    path = Path(source)
    if not path.is_file():
        raise DownloadError(f"torrent file not found: {source}")
    return path.read_bytes()


def parse_torrent(data: bytes) -> TorrentMeta:
    """Name, files and sizes from raw .torrent bytes (the add dialog's
    preview and the file-priority list)."""
    lt = _lt()
    try:
        params = lt.load_torrent_buffer(data)
        info = params.ti
    except (RuntimeError, ValueError) as exc:
        raise DownloadError(f"not a valid torrent file ({exc})") from exc
    # layout/list_files are new in 2.1; keep support for the 2.0 wheels.
    layout = getattr(info, "layout", None)
    storage = layout() if layout is not None else info.files()
    # Hybrid v1/v2 torrents carry hidden .pad alignment files - skip them but
    # keep the real libtorrent index so priorities still line up.
    files = tuple(
        TorrentFileEntry(i, storage.file_path(i), storage.file_size(i))
        for i in range(storage.num_files())
        if not storage.file_flags(i) & lt.file_storage.flag_pad_file
    )
    hashes = _info_hashes_of(info)
    return TorrentMeta(
        name=str(info.name()),
        total_size=sum(entry.size for entry in files),
        files=files,
        comment=str(getattr(params, "comment", None) or info.comment() or ""),
        trackers=tuple(params.trackers),
        num_raw_files=int(storage.num_files()),
        info_hash=hashes[0] if hashes else "",
        info_hashes=hashes,
    )


def hash_forms(*values: str) -> tuple[str, ...]:
    """Normalise info-hashes to every form the rest of the app may be holding.

    One torrent has more than one true name. A hybrid v1/v2 torrent has a
    SHA-1 hash (what a magnet link's ``btih`` carries) *and* a SHA-256 one
    (its ``btmh``), and libtorrent reports the SHA-256 one truncated to 20
    bytes on a live handle - which is what a running job has stored on it.
    Comparing one chosen form against another is how "already queued" quietly
    stops working, so the duplicate check compares whole sets and this is what
    builds them: lowercased, all-zero placeholders dropped, and every 64-hex
    v2 hash accompanied by its 40-hex truncation.
    """
    forms: list[str] = []
    for value in values:
        text = (value or "").strip().lower()
        if not text or set(text) == {"0"}:
            continue
        for form in (text, text[:40] if len(text) == 64 else ""):
            if form and form not in forms:
                forms.append(form)
    return tuple(forms)


def _info_hashes_of(info: Any) -> tuple[str, ...]:
    """Every hash form of a libtorrent ``torrent_info``, v1 first.

    libtorrent 2.x moved this behind ``info_hashes()`` and made the old
    ``info_hash()`` return the *best* (v2, truncated) hash, so both are read.
    An unknown hash is simply absent, never a guess: these are duplicate keys.
    """
    v1 = v2 = best = ""
    getter = getattr(info, "info_hashes", None)
    if getter is not None:
        try:
            pair = getter()
            v1, v2 = str(getattr(pair, "v1", "")), str(getattr(pair, "v2", ""))
        except Exception:  # opaque libtorrent binding error
            log.debug("info_hashes read failed", exc_info=True)
    legacy = getattr(info, "info_hash", None)
    if legacy is not None:
        try:
            best = str(legacy())
        except Exception:
            log.debug("info_hash read failed", exc_info=True)
    return hash_forms(v1, v2, best)


def info_hashes_from_data(data: bytes) -> tuple[str, ...]:
    """Every hash form of raw .torrent bytes (the batch importer's duplicate
    key). Raises DownloadError when the bytes are not a torrent."""
    lt = _lt()
    try:
        info = lt.torrent_info(lt.bdecode(data))
    except (RuntimeError, ValueError) as exc:
        raise DownloadError(f"not a valid torrent file ({exc})") from exc
    return _info_hashes_of(info)


def info_hashes_from_magnet(magnet: str) -> tuple[str, ...]:
    """Every hash form in a magnet link's ``xt`` parameters.

    Parsed here rather than through libtorrent so the batch importer can key
    magnets before the session is up, and so a malformed link is a skipped row
    instead of an exception mid-import. Base32 hashes (the older 32-character
    form) are decoded to hex, since the same torrent must not count twice for
    being written in the other notation.
    """
    import base64
    import binascii
    from urllib.parse import parse_qs, urlsplit

    if not magnet.strip().lower().startswith("magnet:"):
        return ()
    found: list[str] = []
    for value in parse_qs(urlsplit(magnet.strip()).query).get("xt", []):
        lowered = value.strip().lower()
        if lowered.startswith("urn:btih:"):
            digest = lowered[len("urn:btih:") :]
            if len(digest) == 40 and all(c in "0123456789abcdef" for c in digest):
                found.append(digest)
            elif len(digest) == 32:
                with contextlib.suppress(ValueError, binascii.Error):
                    found.append(binascii.hexlify(base64.b32decode(digest.upper())).decode())
        elif lowered.startswith("urn:btmh:1220"):  # BitTorrent v2, SHA-256
            digest = lowered[len("urn:btmh:1220") :]
            if len(digest) == 64 and all(c in "0123456789abcdef" for c in digest):
                found.append(digest)
    return hash_forms(*found)


def info_hash_from_magnet(magnet: str) -> str:
    """The magnet's primary (v1 for preference) info-hash, or an empty
    string. The full set is :func:`info_hashes_from_magnet`."""
    forms = info_hashes_from_magnet(magnet)
    return forms[0] if forms else ""


def magnet_from_torrent(data: bytes) -> str:
    """The magnet link equivalent of a .torrent (Copy magnet link)."""
    lt = _lt()
    try:
        info = lt.torrent_info(lt.bdecode(data))
    except (RuntimeError, ValueError) as exc:
        raise DownloadError(f"not a valid torrent file ({exc})") from exc
    return str(lt.make_magnet_uri(info))


def create_torrent_file(
    source: Path,
    *,
    trackers: tuple[str, ...] = (),
    web_seeds: tuple[str, ...] = (),
    comment: str = "",
    private: bool = False,
) -> bytes:
    """Build a .torrent for a file or folder (torrent creation)."""
    lt = _lt()
    if not source.exists():
        raise DownloadError(f"nothing to share at {source}")
    list_files = getattr(lt, "list_files", None)
    if list_files is not None:
        storage = list_files(str(source))
        file_count = len(storage)
    else:
        storage = lt.file_storage()
        lt.add_files(storage, str(source))
        file_count = storage.num_files()
    if file_count == 0:
        raise DownloadError("the folder is empty, nothing to share")
    creator = lt.create_torrent(storage)
    creator.set_creator("GrabLine")
    if comment:
        creator.set_comment(comment)
    creator.set_priv(private)
    for tier, tracker in enumerate(trackers):
        creator.add_tracker(tracker, tier)
    for seed in web_seeds:
        creator.add_url_seed(seed)
    lt.set_piece_hashes(creator, str(source.parent))
    return bytes(lt.bencode(creator.generate()))


#: libtorrent proxy_type enum values (from the settings_pack docs).
_PROXY_TYPES = {"socks4": 1, "socks5": 2, "http": 3}


def _proxy_settings(proxy: str | None) -> dict[str, Any]:
    """Translate GrabLine's proxy URL into libtorrent session settings, so
    torrent peer/tracker traffic goes through the same proxy as everything
    else. SOCKS5/SOCKS4/HTTP are supported (with auth)."""
    if not proxy:
        return {}
    from urllib.parse import urlsplit

    parts = urlsplit(proxy)
    scheme = parts.scheme.lower().rstrip("h")  # socks5h -> socks5
    kind = _PROXY_TYPES.get("socks5" if scheme == "socks4a" else scheme)
    if kind is None or not parts.hostname:
        return {}
    pack: dict[str, Any] = {
        "proxy_type": kind,
        "proxy_hostname": parts.hostname,
        "proxy_port": parts.port or (1080 if scheme.startswith("socks") else 8080),
        "proxy_peer_connections": True,
        "proxy_tracker_connections": True,
    }
    if parts.username:
        pack["proxy_username"] = parts.username
        pack["proxy_password"] = parts.password or ""
    return pack


@dataclass(frozen=True)
class TorrentStats:
    """A live swarm snapshot for one torrent, for the detail panel's Peers tab.
    ``swarm_seeds``/``swarm_peers`` are -1 until a tracker has reported them."""

    seeds: int  # seeds we're connected to
    peers: int  # leechers we're connected to
    swarm_seeds: int  # seeds in the whole swarm (tracker scrape)
    swarm_peers: int
    down_rate: float
    up_rate: float
    downloaded: int  # bytes we have (libtorrent total_done / all-time)
    uploaded: int
    ratio: float
    seeding: bool


class TorrentSession:
    """The one libtorrent session shared by every torrent job."""

    def __init__(self) -> None:
        self._session: Any = None
        self._lock = threading.Lock()
        self._flush_lock = threading.Lock()
        self._running: dict[str, int] = {}  # info-hash form -> the running job's id
        self._settings: Settings | None = None
        self._ticker: threading.Thread | None = None
        #: The manager's current global cap (schedule and polite mode applied);
        #: None until it has said anything, then the plain setting is used.
        self._global_rate: int | None = None

    def set_global_rate(self, bytes_per_sec: int) -> None:
        """Follow the app-wide limit live, including the full-speed window."""
        with self._lock:
            if self._global_rate == bytes_per_sec:
                return
            self._global_rate = bytes_per_sec
            if self._session is not None and self._settings is not None:
                self._session.apply_settings(self._pack(self._settings))

    def find(self, info_hash_hex: str) -> Any:
        """The live handle for this info-hash, or None."""
        target = info_hash_hex.strip().lower()
        with self._lock:
            session = self._session
        if session is None or not target:
            return None
        try:
            for handle in session.get_torrents():
                if str(handle.status().info_hash).lower() == target:
                    return handle
        except Exception:  # opaque libtorrent read
            log.debug("torrent lookup failed", exc_info=True)
        return None

    def configure(self, settings: Settings) -> None:
        """Apply (or re-apply, live) the GrabLine settings to the session."""
        with self._lock:
            self._settings = settings
            if self._session is not None:
                self._session.apply_settings(self._pack(settings))

    def _pack(self, settings: Settings) -> dict[str, Any]:
        port = settings.torrent_port
        rate = self._global_rate
        if rate is None:
            rate = settings.speed_limit_kbps * 1024
        pack = {
            "listen_interfaces": f"0.0.0.0:{port},[::]:{port}",
            "enable_dht": settings.torrent_dht,
            "enable_lsd": True,  # local peer discovery
            "enable_upnp": settings.torrent_upnp,
            "enable_natpmp": settings.torrent_natpmp,
            # When fair-speed is on, per-torrent handle limits own the split so
            # a session-wide cap would fight the equal-share rebalance.
            "download_rate_limit": 0 if settings.fair_speed else rate,
            "upload_rate_limit": settings.torrent_upload_kbps * 1024,
            "dht_bootstrap_nodes": _DHT_ROUTERS,
            "user_agent": "GrabLine",
            # HTTPS trackers and web seeds get the same answer as the rest of
            # the app: verified, unless the user turned that off in
            # Settings -> Security. (Per-download overrides do not reach here -
            # the session is shared by every torrent, so only the global
            # setting can safely apply to it.)
            "validate_https_trackers": not settings.insecure_ssl,
        }
        # Peer encryption (Settings -> Torrent): prefer = enabled either way,
        # require = encrypted peers only, off = plaintext only.
        enc = {"prefer": (1, 1), "require": (0, 0), "off": (2, 2)}[settings.torrent_encryption]
        pack["out_enc_policy"], pack["in_enc_policy"] = enc
        pack.update(_proxy_settings(settings.proxy))
        return pack

    def session(self) -> Any:
        with self._lock:
            if self._session is None:
                lt = _lt()
                settings = self._settings
                if settings is None:
                    raise DownloadError("torrent session used before configure()")
                self._session = lt.session(self._pack(settings))
                self._ticker = threading.Thread(
                    target=self._tick, name="gl-torrent-ratio", daemon=True
                )
                self._ticker.start()
            return self._session

    def add(self, params: Any) -> Any:
        lt = _lt()
        # Re-adding the same torrent (a resume) must return the live handle,
        # not raise - clear the duplicate-is-error flag. GrabLine owns the
        # queue; libtorrent auto-management must not silently queue active jobs
        # or resume handles that the user explicitly paused.
        params.flags &= ~(lt.torrent_flags.duplicate_is_error | lt.torrent_flags.auto_managed)
        return self.session().add_torrent(params)

    def claim(self, forms: tuple[str, ...], job_id: int) -> bool:
        """Reserve a torrent for one running job. libtorrent holds a torrent
        once however often it is added, so a second job for it would share the
        handle, and cancelling either one pulled it from under the other."""
        with self._lock:
            if any(self._running.get(form, job_id) != job_id for form in forms):
                return False
            self._running.update(dict.fromkeys(forms, job_id))
            return True

    def release(self, job_id: int) -> None:
        with self._lock:
            self._running = {k: v for k, v in self._running.items() if v != job_id}

    def remove(self, handle: Any, *, delete_files: bool = False) -> None:
        lt = _lt()
        with self._lock:
            if self._session is None:
                return
            if delete_files:
                self._session.remove_torrent(handle, lt.session.delete_files)
            else:
                self._session.remove_torrent(handle)

    def flush_disk(self, handle: Any, *, timeout: float = 60.0) -> None:
        """Wait for the disk acknowledgement before exposing completed files.

        is_finished includes verified pieces still queued for disk writes.
        Serializing flush requests also prevents concurrent jobs from consuming
        one another's cache_flushed_alert from the session's shared alert queue.
        """
        lt = _lt()
        with self._flush_lock:
            session = self.session()
            categories = getattr(lt, "alert_category", None)
            storage = (
                categories.storage
                if categories is not None
                else lt.alert.category_t.storage_notification
            )
            session.apply_settings(
                {"alert_mask": int(session.get_settings()["alert_mask"]) | int(storage)}
            )
            session.pop_alerts()  # discard acknowledgements from earlier requests
            handle.flush_cache()
            deadline = time.monotonic() + timeout
            while True:
                for alert in session.pop_alerts():
                    if getattr(alert, "handle", None) != handle:
                        continue
                    if isinstance(alert, lt.file_error_alert):
                        raise DownloadError(str(alert.message()))
                    if isinstance(alert, lt.cache_flushed_alert):
                        error = handle.status().errc
                        if error.value():
                            raise DownloadError(str(error.message()))
                        return
                if time.monotonic() >= deadline:
                    raise DownloadError("timed out waiting for torrent data to reach disk")
                session.wait_for_alert(100)

    def upload_rate(self) -> float:
        """Total bytes/sec this process is currently uploading to peers (the
        dashboard's upload graph); 0 when no session or nothing seeding."""
        with self._lock:
            session = self._session
        if session is None:
            return 0.0
        try:
            return float(sum(h.status().upload_rate for h in session.get_torrents()))
        except Exception:  # libtorrent's binding exceptions are opaque; a bad
            # handle read must not break the dashboard, but leave a trace.
            log.debug("upload-rate read failed", exc_info=True)
            return 0.0

    def stats_for(self, info_hash_hex: str) -> TorrentStats | None:
        """Live swarm stats for the torrent with this info-hash, or None if it
        isn't in the session (not downloading and not seeding). Matched by
        iterating the handles, so it works long after the download task ended."""
        target = info_hash_hex.strip().lower()
        if not target:
            return None
        with self._lock:
            session = self._session
        if session is None:
            return None
        try:
            for handle in session.get_torrents():
                status = handle.status()
                if str(status.info_hash).lower() != target:
                    continue
                uploaded = int(status.all_time_upload)
                done = int(status.total_done)
                # After pause-on-complete, libtorrent 2.x sometimes reports
                # all_time_download as 0 even though total_done / payload are
                # correct. Prefer the larger of the reliable counters.
                downloaded = max(
                    int(status.all_time_download),
                    int(status.total_payload_download),
                    done,
                )
                return TorrentStats(
                    seeds=int(status.num_seeds),
                    peers=int(status.num_peers),
                    swarm_seeds=int(status.num_complete),
                    swarm_peers=int(status.num_incomplete),
                    down_rate=float(status.download_rate),
                    up_rate=float(status.upload_rate),
                    downloaded=downloaded,
                    uploaded=uploaded,
                    ratio=uploaded / max(done, 1),  # same definition the ratio limit uses
                    seeding=bool(status.is_seeding),
                )
        except Exception:  # libtorrent's exceptions are opaque; a bad read must
            # never break the detail panel, but leave a trace.
            log.debug("torrent stats read failed", exc_info=True)
        return None

    def detach(self) -> None:
        """Drop the Settings pointer so the ratio ticker cannot touch a DB
        that tests (or a shutting-down app) have already closed. The libtorrent
        session itself stays up for process lifetime."""
        with self._lock:
            self._settings = None

    def _tick(self) -> None:
        """Seed-ratio enforcement: pause any seeding torrent whose ratio
        passed the limit (0 = seed forever)."""
        while True:
            time.sleep(_RATIO_TICK_SECONDS)
            # Settings reads + libtorrent reads share one try: the Settings
            # object may outlive a closed SQLite connection (test teardown /
            # app exit), and libtorrent's binding exceptions are opaque.
            try:
                settings = self._settings
                session = self._session
                if session is None or settings is None:
                    continue
                limit = settings.torrent_ratio_limit
                minutes = settings.torrent_seed_minutes
                if not settings.torrent_seed or (limit <= 0 and minutes <= 0):
                    continue
                for handle in session.get_torrents():
                    status = handle.status()
                    if not status.is_seeding or status.paused:
                        continue
                    done = max(int(status.total_done), 1)
                    if limit > 0 and int(status.all_time_upload) / done >= limit:
                        handle.pause()
                        continue
                    # Seeding-time limit (Settings -> Torrent): stop after N minutes.
                    if minutes > 0 and int(status.seeding_duration) >= minutes * 60:
                        handle.pause()
            except Exception:
                log.debug("seed-ratio tick failed", exc_info=True)


#: Module-level singleton - DHT, port mappings and peers live process-wide.
SESSION = TorrentSession()


def _torrent_files(info: Any) -> list[tuple[int, str]]:
    """(index, relative path) of every real file in a torrent."""
    lt = _lt()
    layout = getattr(info, "layout", None)
    storage = layout() if layout is not None else info.files()
    return [
        (index, str(storage.file_path(index)))
        for index in range(storage.num_files())
        if not storage.file_flags(index) & lt.file_storage.flag_pad_file
    ]


def _existing_files(info: Any, folder: Path) -> list[int]:
    """Indexes of the torrent's files that are already in ``folder``."""
    return [index for index, name in _torrent_files(info) if (folder / name).exists()]


def _space_needed(info: Any, folder: Path, priorities: Any) -> int:
    """Bytes the wanted files will still add to the drive, given what they
    already occupy there (a resumed or partly downloaded torrent)."""
    lt = _lt()
    layout = getattr(info, "layout", None)
    storage = layout() if layout is not None else info.files()
    wanted = list(priorities or ())
    needed = 0
    for index in range(storage.num_files()):
        if storage.file_flags(index) & lt.file_storage.flag_pad_file:
            continue
        if index < len(wanted) and int(wanted[index]) == 0:
            continue
        held = diskspace.allocated_bytes(folder / str(storage.file_path(index)))
        needed += max(0, int(storage.file_size(index)) - held)
    return needed


def _delete_files(folder: Path, files: list[str], info_hash: str) -> None:
    """Delete a cancelled torrent's own files and the folders that leaves empty.

    libtorrent lets go of a removed torrent's files a moment later, and Windows
    refuses to delete an open file, so this keeps trying for a few seconds.
    """
    root = folder.resolve()
    targets = [root / name for name in files]
    if info_hash:
        targets.append(root / f".{info_hash}.parts")
    # Names come from the torrent: never step outside the download folder.
    targets = [path for path in targets if path.resolve().is_relative_to(root)]
    wanted = targets
    deadline = time.monotonic() + 10.0
    while targets:
        left = []
        for path in targets:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                left.append(path)
        targets = left
        if time.monotonic() >= deadline:
            break
        time.sleep(0.2)
        if not targets:
            # A block still on its way to the disk puts a deleted file back.
            time.sleep(0.5)
            targets = [path for path in wanted if path.exists()]
    if targets:
        log.warning("could not delete %d file(s) of a cancelled torrent", len(targets))
    parents = {
        parent
        for name in files
        for parent in (root / name).parents
        if parent != root and parent.is_relative_to(root)
    }
    for parent in sorted(parents, key=lambda path: len(path.parts), reverse=True):
        with contextlib.suppress(OSError):
            parent.rmdir()  # only ever removes an empty folder


def remove_torrent(handle: Any, job: Job, *, delete_files: bool) -> None:
    """Take a torrent out of the session, optionally with the data this job
    downloaded. Files that were in the folder before the job are kept: adding
    a torrent over data you already have (to check or seed it) and then
    cancelling used to delete that data."""
    own: list[str] = []
    info_hash = str(job.options.get("info_hash") or "")
    if delete_files:
        info = handle.torrent_file()
        keep = job.options.get(_KEEP_OPTION)
        if info is not None and keep is not None:
            kept = {int(index) for index in keep}
            own = [name for index, name in _torrent_files(info) if index not in kept]
    if own:
        # Stop it and let what was already received reach the disk: a write
        # still waiting on a slow drive would put a deleted file back.
        try:
            handle.pause()
            SESSION.flush_disk(handle, timeout=10.0)
        except Exception as exc:  # a full or missing drive: delete what is there
            log.info("a cancelled torrent's data was not flushed: %s", exc)
    SESSION.remove(handle)
    if own:
        _delete_files(Path(job.dest_dir), own, info_hash)


def forget_job(job: Job, *, delete_files: bool) -> None:
    """Drop a job that is not running from the session: stops seeding, and with
    ``delete_files`` clears an unfinished download. Runs in the background -
    waiting for the files to be released must not hold up the window."""
    handle = SESSION.find(str(job.options.get("info_hash") or ""))
    if handle is None:
        return

    def work() -> None:
        try:
            remove_torrent(handle, job, delete_files=delete_files)
        except Exception:  # opaque libtorrent errors; nothing more to do
            log.warning("could not remove torrent job %s", job.id, exc_info=True)

    threading.Thread(target=work, name="gl-torrent-remove", daemon=True).start()


@dataclass
class _State:
    downloaded: int = 0
    total: int | None = None


class TorrentDownload:
    """Runs one torrent job. One-shot object, like the other engine tasks.

    Job options (job.options):
        sequential: bool           stream-friendly in-order pieces
        first_last: bool           fetch first+last pieces of each file early
        file_priorities: [int]     0=skip, 1..7 per file index
        peers: ["ip:port"]         extra peers to try (also the test hook)
    """

    def __init__(self, db: Database, job: Job, *, settings: Settings) -> None:
        self.db = db
        self.job = job
        self.settings = settings
        self._pause_event = threading.Event()
        self._cancel_event = threading.Event()
        self._state = _State(downloaded=job.downloaded)
        self._named = False
        self._handle: Any = None
        self._download_limit = 0  # bytes/sec; 0 = unlimited
        self._last_progress = time.monotonic()

    # ------------------------------------------------------------- control

    def pause(self) -> None:
        self._pause_event.set()

    def cancel(self) -> None:
        self._cancel_event.set()

    def set_download_limit(self, bytes_per_sec: int) -> None:
        """Live fair-speed / global cap for this torrent (0 = unlimited)."""
        self._download_limit = max(0, int(bytes_per_sec))
        handle = self._handle
        if handle is not None:
            with contextlib.suppress(Exception):
                handle.set_download_limit(self._download_limit)

    @property
    def bytes_downloaded(self) -> int:
        return self._state.downloaded

    @property
    def stalled(self) -> bool:
        """Nothing arrived for a while. The manager then stops counting this
        torrent against the download slots."""
        return time.monotonic() - self._last_progress >= _STALLED_SECONDS

    # ----------------------------------------------------------------- run

    def run(self) -> JobStatus:
        lt = _lt()
        self.db.set_job_status(self.job.id, JobStatus.DOWNLOADING)
        SESSION.configure(self.settings)
        try:
            params = self._build_params(lt)
        except DownloadError as exc:
            self.db.set_job_status(self.job.id, JobStatus.FAILED, error=str(exc))
            return JobStatus.FAILED
        info = getattr(params, "ti", None)
        forms = _info_hashes_of(info) if info else info_hashes_from_magnet(self.job.url)
        if not SESSION.claim(forms, self.job.id):
            self.db.set_job_status(self.job.id, JobStatus.FAILED, error=ALREADY_HERE)
            return JobStatus.FAILED
        try:
            return self._run_owned(lt, params, forms)
        finally:
            SESSION.release(self.job.id)

    def _run_owned(self, lt: Any, params: Any, forms: tuple[str, ...]) -> JobStatus:
        """The transfer itself, once no other running job has this torrent."""
        for form in forms:
            # A finished or paused job may have left the torrent in the session,
            # still tied to that job's folder: this one goes where it was told.
            old = SESSION.find(form)
            if old is not None and Path(old.status().save_path) != Path(self.job.dest_dir):
                SESSION.remove(old)
        handle = SESSION.add(params)
        self._handle = handle
        self._last_progress = time.monotonic()
        with contextlib.suppress(Exception):
            handle.clear_error()  # a retry starts clean, not on the old error
        handle.unset_flags(lt.torrent_flags.auto_managed)
        handle.resume()  # a re-added (resumed) torrent may still be paused
        with contextlib.suppress(Exception):
            handle.set_download_limit(self._download_limit)
        self._persist_info_hash(handle)
        self._apply_options(lt, handle)
        for peer in self.job.options.get("peers") or ():
            host, _, port = str(peer).rpartition(":")
            if host and port.isdigit():
                handle.connect_peer((host, int(port)))
        return self._poll(handle)

    def _build_params(self, lt: Any) -> Any:
        source = self.job.url
        if source.lower().startswith("magnet:"):
            try:
                params = lt.parse_magnet_uri(source)
            except RuntimeError as exc:
                raise DownloadError(f"not a valid magnet link ({exc})") from exc
        else:
            params = lt.add_torrent_params()
            params.ti = lt.torrent_info(
                lt.bdecode(
                    fetch_torrent_bytes(
                        source,
                        self.settings.proxy,
                        insecure=self.settings.insecure_ssl,
                    )
                )
            )
        params.save_path = self.job.dest_dir
        if self.job.options.get(_KEEP_OPTION) is None:
            info = getattr(params, "ti", None)
            if info is not None:
                self._note_existing_files(info)
            else:
                # A magnet only learns its file list from the swarm. Hold it at
                # that point so the folder can be looked at before anything is
                # written into it (released in _on_metadata).
                params.flags |= lt.torrent_flags.upload_mode
        return params

    def _note_existing_files(self, info: Any) -> None:
        existing = _existing_files(info, Path(self.job.dest_dir))
        self.job.options = self.db.patch_job_options(self.job.id, {_KEEP_OPTION: existing})

    def _persist_info_hash(self, handle: Any) -> None:
        """Record the torrent's info-hash on the job so the detail panel can find
        this handle's live stats later - including while it seeds, after this
        task has returned."""
        try:
            info_hash = str(handle.status().info_hash)
        except Exception:  # opaque libtorrent read; not worth failing the job
            return
        if not info_hash or set(info_hash) == {"0"}:  # unknown (v2-only magnet)
            return
        if self.job.options.get("info_hash") == info_hash:
            return
        self.job.options = self.db.patch_job_options(self.job.id, {"info_hash": info_hash})

    def _apply_options(self, lt: Any, handle: Any) -> None:
        options = self.job.options
        if options.get("sequential"):
            handle.set_flags(lt.torrent_flags.sequential_download)
        priorities = options.get("file_priorities")
        if priorities and handle.status().has_metadata:
            handle.prioritize_files([int(p) for p in priorities])

    def _first_last_pieces(self, handle: Any) -> None:
        """Bump the first and last pieces so previews/streaming start fast."""
        info = handle.torrent_file()
        if info is None:
            return
        last = info.num_pieces() - 1
        for piece in {0, last} | {min(1, last), max(last - 1, 0)}:
            handle.piece_priority(piece, 7)

    def _poll(self, handle: Any) -> JobStatus:
        lt = _lt()
        last_persist = 0.0
        metadata_seen = False
        writing_logged = False
        while True:
            if self._cancel_event.is_set():
                remove_torrent(handle, self.job, delete_files=True)
                self.db.update_job_downloaded(self.job.id, 0)
                self.db.set_job_status(self.job.id, JobStatus.CANCELLED)
                return JobStatus.CANCELLED
            if self._pause_event.is_set():
                handle.pause()
                self.db.update_job_downloaded(self.job.id, self._state.downloaded)
                self.db.set_job_status(self.job.id, JobStatus.PAUSED)
                return JobStatus.PAUSED

            status = handle.status()
            if status.errc.value() != 0:
                message = str(status.errc.message())
                self.db.set_job_status(self.job.id, JobStatus.FAILED, error=message)
                return JobStatus.FAILED

            if status.has_metadata and not metadata_seen:
                metadata_seen = True
                self._last_progress = time.monotonic()
                try:
                    self._on_metadata(lt, handle)
                    info = handle.torrent_file()
                    if info is not None:
                        folder = Path(self.job.dest_dir)
                        priorities = self.job.options.get("file_priorities")
                        diskspace.ensure_space(folder, _space_needed(info, folder, priorities))
                except DownloadError as exc:
                    handle.pause()
                    self.db.set_job_status(self.job.id, JobStatus.FAILED, error=str(exc))
                    return JobStatus.FAILED

            done = int(status.total_done)
            total = int(status.total_wanted)
            if total > 0:
                self._state.total = total
                if done >= total and not status.is_finished:
                    # total_done counts hash-checked pieces, including ones
                    # still queued for disk writes; is_finished waits for the
                    # writes. On a slow or nearly full drive that tail can last
                    # minutes, and the row sat at 100% "Downloading". Show
                    # what is really on disk until libtorrent says it's done.
                    if not writing_logged:
                        writing_logged = True
                        log.info("torrent job %s: pieces verified, writing to disk", self.job.id)
                    done = _bytes_on_disk(handle, total)
            now = time.monotonic()
            if done > self._state.downloaded or status.download_payload_rate > 0:
                self._last_progress = now
            self._state.downloaded = done
            if now - last_persist >= _PERSIST_SECONDS:
                last_persist = now
                self.db.update_job_downloaded(self.job.id, self._state.downloaded)
                if self._state.total:
                    self.db.update_job_total(self.job.id, self._state.total)

            if status.has_metadata and status.is_finished:
                return self._finish(handle)
            time.sleep(_POLL_SECONDS)

    def _on_metadata(self, lt: Any, handle: Any) -> None:
        """Metadata arrived (instant for .torrent, later for magnets): name
        the job properly and apply the file/piece options that need it."""
        info = handle.torrent_file()
        if info is not None and not self._named:
            self._named = True
            self.db.update_job_filename(self.job.id, str(info.name()))
            self.db.update_job_total(self.job.id, int(info.total_size()))
        if info is not None and self.job.options.get(_KEEP_OPTION) is None:
            self._note_existing_files(info)
            handle.unset_flags(lt.torrent_flags.upload_mode)
            handle.resume()
        priorities = self.job.options.get("file_priorities")
        if priorities:
            handle.prioritize_files([int(p) for p in priorities])
        if self.job.options.get("first_last"):
            self._first_last_pieces(handle)

    def _finish(self, handle: Any) -> JobStatus:
        try:
            SESSION.flush_disk(handle)
        except DownloadError as exc:
            self.db.set_job_status(self.job.id, JobStatus.FAILED, error=str(exc))
            return JobStatus.FAILED
        self.db.update_job_downloaded(self.job.id, self._state.downloaded)
        if self._state.total:
            self.db.update_job_total(self.job.id, self._state.total)
        if not self.settings.torrent_seed:
            handle.pause()  # data done, no seeding wanted
        self.db.set_job_status(self.job.id, JobStatus.COMPLETED)
        return JobStatus.COMPLETED
