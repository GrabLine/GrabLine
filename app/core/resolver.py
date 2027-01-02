"""The resolver: every URL, one route (proposal §5).

1. Smart Engine - does a yt-dlp site extractor recognize it? Full experience.
2. HLS/DASH manifest - FFmpeg reassembly.
3. Direct file - the segmented downloader.
4. Nothing - a friendly message, never a traceback.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from app.core import cloudlinks, friendly, landing, net
from app.core.errors import DownloadError
from app.core.models import JobKind
from app.core.probe import ProbeResult, probe
from app.engines import cloud
from app.engines.manifest import HlsVariant, parse_master_playlist
from app.engines.smart import MediaInfo, PlaylistInfo, SmartEngine

_MANIFEST_SUFFIXES = (".m3u8", ".mpd")
_MANIFEST_CONTENT_TYPES = (
    "application/vnd.apple.mpegurl",
    "application/x-mpegurl",
    "audio/mpegurl",
    "application/dash+xml",
)
_HLS_CONTENT_TYPES = _MANIFEST_CONTENT_TYPES[:3]  # dash+xml goes to FFmpeg unparsed
_HTML_CONTENT_TYPES = ("text/html", "application/xhtml+xml")
_HTML_MESSAGE = (
    "This address is a web page, not a downloadable file. For files, open it "
    "in your browser, wait for its download link, and click the website's "
    "download button with GrabLine browser interception enabled. If a video plays "
    "on it, let it play for a moment, then use the GrabLine button on the "
    "player or the toolbar popup. GrabLine grabs the stream the page loads."
)

#: Services whose media is DRM-protected end to end. Refused up front with an
#: honest, named message (proposal: no DRM circumvention, clear refusal) -
#: better than the confusing failure yt-dlp or the probe would produce.
_DRM_SERVICES: tuple[tuple[str, str], ...] = (
    (r"(^|\.)netflix\.com$", "Netflix"),
    (r"(^|\.)primevideo\.com$", "Prime Video"),
    (r"(^|\.)disneyplus\.com$", "Disney+"),
    (r"(^|\.)max\.com$", "Max"),
    (r"(^|\.)hulu\.com$", "Hulu"),
    (r"(^|\.)peacocktv\.com$", "Peacock"),
    (r"(^|\.)paramountplus\.com$", "Paramount+"),
    (r"(^|\.)crunchyroll\.com$", "Crunchyroll"),
    (r"(^|\.)spotify\.com$", "Spotify"),
    (r"(^|\.)music\.apple\.com$", "Apple Music"),
    (r"(^|\.)tidal\.com$", "TIDAL"),
    (r"(^|\.)deezer\.com$", "Deezer"),
    (r"^music\.amazon\.", "Amazon Music"),
)
#: Spotify podcasts are not DRM-protected; yt-dlp downloads them fine.
_SPOTIFY_PODCAST_PATHS = re.compile(r"^/(episode|show)/")


def _drm_refusal(url: str) -> str | None:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    for pattern, service in _DRM_SERVICES:
        if re.search(pattern, host):
            if service == "Spotify" and _SPOTIFY_PODCAST_PATHS.match(parts.path):
                return None
            return (
                f"{service} protects its media with DRM. GrabLine cannot and will "
                "not bypass DRM, so there is nothing it can download here."
            )
    return None


@dataclass(frozen=True)
class Resolution:
    """Where a URL routes. ``kind`` None means: nothing to download, see message."""

    url: str
    kind: JobKind | None
    media: MediaInfo | None = None  # set for SMART single videos
    playlist: PlaylistInfo | None = None  # set for SMART playlists (F1.7)
    probe: ProbeResult | None = None  # set for DIRECT
    message: str | None = None  # set when kind is None
    variants: tuple[HlsVariant, ...] = ()  # set for HLS master playlists (F2.1)
    #: A page led here, to another site than the one that was asked for.
    led_off_site: bool = False


def _hls_variants(
    url: str,
    proxy: str | None = None,
    headers: dict[str, str] | None = None,
    *,
    insecure: bool = False,
) -> tuple[HlsVariant, ...]:
    """Quality choices from a master playlist; empty for media playlists
    or when the manifest cannot be fetched (FFmpeg reports the real error).

    ``headers`` matters here: many stream CDNs check Referer/Cookie/User-Agent
    against the page that requested them and 403 (or serve an HTML error page)
    without it - the browser handoff already captured them, so they need to
    ride along into the manifest fetch, not just the direct-file probe.
    """
    request_headers = dict(headers or {})
    referer = net.default_referer(url)
    if referer:
        request_headers.setdefault("Referer", referer)
    try:
        with net.build_client(
            proxy=proxy,
            insecure=insecure,
            follow_redirects=True,
            http2=True,
            timeout=10,
            credential_origin=url,
            headers=request_headers,
        ) as client:
            response = client.get(url)
            if response.status_code != 200:
                return ()
            return parse_master_playlist(response.text, str(response.url))
    except httpx.HTTPError:
        return ()


def _why_not(error: str) -> str:
    """What to say when the server did not answer as hoped. "No media here" would
    be wrong for a dropped connection or a busy server: trying again helps there."""
    if "refused this download" in error:
        return error  # already says what to do about it
    plain = friendly.describe(error)
    if plain != error:
        return plain
    return f"No downloadable media was found at this address ({error})."


#: Links of a page that are asked about before giving up on it.
_MAX_LINKS = 3
#: Enough for any "your download starts soon" page, and never a whole file.
_MAX_PAGE_BYTES = 2_000_000


def _content_type(result: ProbeResult) -> str:
    return (result.content_type or "").split(";")[0].strip().lower()


def _is_page(result: ProbeResult) -> bool:
    return _content_type(result) in _HTML_CONTENT_TYPES


def _read_page(client: httpx.Client, result: ProbeResult) -> str:
    """The text of the web page ``result`` is about; empty when it cannot be read."""
    headers = {"User-Agent": result.user_agent} if result.user_agent else {}
    data = bytearray()
    try:
        with client.stream("GET", result.final_url, headers=headers) as response:
            if response.status_code != 200:
                return ""
            for chunk in response.iter_bytes():
                data += chunk
                if len(data) >= _MAX_PAGE_BYTES:
                    break
            return data.decode(response.charset_encoding or "utf-8", "replace")
    except (httpx.HTTPError, LookupError):
        return ""


def _is_file_host(url: str) -> bool:
    """Gofile is a plain file host. The video engine refuses it by name, and
    what it says about it would not help anyone get their file."""
    host = (urlsplit(url).hostname or "").lower()
    return host == "gofile.io" or host.endswith(".gofile.io")


class Resolver:
    def __init__(self, smart: SmartEngine | None = None) -> None:
        self.smart = smart or SmartEngine()

    def resolve(
        self,
        url: str,
        *,
        use_session: bool = False,
        session_browser: str = "chrome",
        proxy: str | None = None,
        headers: dict[str, str] | None = None,
        insecure: bool = False,
    ) -> Resolution:
        url = url.strip()
        scheme = urlsplit(url).scheme.lower()
        if scheme == "magnet":
            return Resolution(url=url, kind=JobKind.TORRENT)
        if scheme in cloud.CLOUD_SCHEMES:
            # ftp/ftps/sftp/scp/s3/webdav go to the cloud protocol engine.
            return Resolution(url=url, kind=JobKind.CLOUD)
        if scheme not in ("http", "https"):
            return Resolution(
                url=url,
                kind=None,
                message=(
                    "GrabLine can download http://, https://, magnet: and cloud "
                    "(ftp/ftps/sftp/scp/s3/webdav) addresses."
                ),
            )
        unsupported = cloudlinks.unsupported_cloud_reason(url)
        if unsupported is not None:
            return Resolution(url=url, kind=None, message=unsupported)
        # A cloud *share* link (Drive/Dropbox/OneDrive/Nextcloud) becomes a
        # plain direct URL and downloads through the normal segmented engine.
        direct = cloudlinks.direct_download_url(url)
        shared_file = cloudlinks.is_known_share(url)
        if direct is not None:
            headers = net.scoped_headers(headers, direct, url)
            url = direct
            scheme = urlsplit(url).scheme.lower()
        if urlsplit(url).path.lower().endswith(".torrent"):
            # A .torrent link opens as a torrent, not as a small saved file.
            return Resolution(url=url, kind=JobKind.TORRENT)

        refusal = _drm_refusal(url)
        if refusal is not None:
            return Resolution(url=url, kind=None, message=refusal)

        claimed: str | None = None  # what the site's video extractor had to say
        if not shared_file and not _is_file_host(url) and self.smart.matches(url):
            try:
                inspected = self.smart.inspect(
                    url,
                    use_session=use_session,
                    session_browser=session_browser,
                    proxy=proxy,
                    headers=headers,
                    insecure=insecure,
                )
            except DownloadError as exc:
                # A site extractor claimed the URL; its verdict is final -
                # falling through to sniffing would just fail less clearly.
                # Except for a picture: extractors only look for videos.
                claimed = str(exc)
                if not (landing.is_picture_page(url) or landing.has_file_ending(url)):
                    return Resolution(url=url, kind=None, message=claimed)
            else:
                if isinstance(inspected, PlaylistInfo):
                    return Resolution(url=url, kind=JobKind.SMART, playlist=inspected)
                return Resolution(url=url, kind=JobKind.SMART, media=inspected)

        path = urlsplit(url).path.lower()
        if path.endswith(_MANIFEST_SUFFIXES):
            variants = (
                _hls_variants(url, proxy, headers, insecure=insecure)
                if path.endswith(".m3u8")
                else ()
            )
            return Resolution(url=url, kind=JobKind.HLS, variants=variants)

        probe_headers = net.named_headers(url, headers)
        referer = net.default_referer(url)
        if referer and not net.is_own_user_agent(probe_headers):
            probe_headers.setdefault("Referer", referer)
        try:
            with net.build_client(
                proxy=proxy,
                # The resolve-time probe must follow the same TLS policy the
                # download will: otherwise an opted-in self-signed host is
                # rejected here and the download never gets to start.
                insecure=insecure,
                credential_origin=url,
                headers=probe_headers,
                follow_redirects=True,
                http2=True,
                timeout=httpx.Timeout(20.0, connect=10.0),
            ) as client:
                result = probe(client, url)
                page = _read_page(client, result) if _is_page(result) else ""
                found = self._follow(
                    client, url, landing.certain_links(page, result.final_url), stay=insecure
                )
                if found is not None:
                    return found
        except DownloadError as exc:
            return Resolution(url=url, kind=None, message=claimed or _why_not(str(exc)))
        content_type = _content_type(result)
        if content_type == "application/x-bittorrent":
            return Resolution(url=url, kind=JobKind.TORRENT)
        if content_type in _MANIFEST_CONTENT_TYPES:
            variants = (
                _hls_variants(url, proxy, headers, insecure=insecure)
                if content_type in _HLS_CONTENT_TYPES
                else ()
            )
            return Resolution(url=url, kind=JobKind.HLS, probe=result, variants=variants)
        if content_type in _HTML_CONTENT_TYPES:
            if claimed is not None:
                return Resolution(url=url, kind=None, message=claimed)
            # No site extractor claimed it and it's a web page, not a file. Before
            # giving up, let yt-dlp's generic extractor scrape the page for media
            # (og:video, <video>/<source>, JSON-LD, embedded m3u8) - this is how a
            # video on a site yt-dlp doesn't specifically support still downloads.
            scraped = self._try_generic(
                url,
                use_session=use_session,
                session_browser=session_browser,
                proxy=proxy,
                headers=headers,
                insecure=insecure,
            )
            if scraped is not None:
                return scraped
            with net.build_client(
                proxy=proxy,
                insecure=insecure,
                credential_origin=url,
                headers=probe_headers,
                follow_redirects=True,
                http2=True,
                timeout=httpx.Timeout(20.0, connect=10.0),
            ) as client:
                found = self._follow(
                    client, url, landing.likely_links(page, result.final_url), stay=insecure
                )
            if found is not None:
                return found
            # Saving a streaming site's page as lecture.html helps nobody.
            return Resolution(url=url, kind=None, message=_HTML_MESSAGE)
        return Resolution(url=url, kind=JobKind.DIRECT, probe=result)

    def _follow(
        self, client: httpx.Client, asked: str, links: list[str], *, stay: bool, again: bool = True
    ) -> Resolution | None:
        """The first of ``links`` that is a file. A link may lead to one more
        page of the same kind, as a "choose a mirror" step does. The page chose
        these addresses, not the person, so every step is checked."""

        def check(request: httpx.Request) -> None:
            if net.host_of(str(request.url)) != net.host_of(asked):
                net.refuse_if_link_local(str(request.url))

        hooks = client.event_hooks
        client.event_hooks = {**hooks, "request": [*hooks.get("request", []), check]}
        try:
            return self._first_file(client, asked, links, stay=stay, again=again)
        finally:
            client.event_hooks = hooks

    def _first_file(
        self, client: httpx.Client, asked: str, links: list[str], *, stay: bool, again: bool
    ) -> Resolution | None:
        for link in links[:_MAX_LINKS]:
            if asked.lower().startswith("https:") and link.lower().startswith("http:"):
                # A page opened over HTTPS must not lead to an open connection.
                link = "https:" + link[len("http:") :]
            off_site = net.host_of(link) != net.host_of(asked)
            if off_site and stay:
                continue
            try:
                if urlsplit(link).path.lower().endswith(".torrent"):
                    if off_site:
                        net.refuse_if_link_local(link)
                    return Resolution(url=link, kind=JobKind.TORRENT, led_off_site=off_site)
                result = probe(client, link)
            except (DownloadError, ValueError):
                continue
            content_type = _content_type(result)
            if content_type == "application/x-bittorrent":
                return Resolution(url=link, kind=JobKind.TORRENT, led_off_site=off_site)
            if content_type in _MANIFEST_CONTENT_TYPES:
                continue
            if content_type not in _HTML_CONTENT_TYPES:
                return Resolution(
                    url=link, kind=JobKind.DIRECT, probe=result, led_off_site=off_site
                )
            if again:
                try:
                    page = _read_page(client, result)
                except ValueError:
                    continue
                further = landing.certain_links(page, result.final_url)
                found = self._first_file(client, asked, further, stay=stay, again=False)
                if found is not None:
                    return found
        return None

    def _try_generic(
        self,
        url: str,
        *,
        use_session: bool,
        session_browser: str,
        proxy: str | None,
        headers: dict[str, str] | None = None,
        insecure: bool = False,
    ) -> Resolution | None:
        """Best-effort scrape of an unsupported page. None when nothing usable
        turns up, so the caller falls back to its plain 'this is a web page'
        message rather than surfacing a scary generic-extractor traceback."""
        try:
            inspected = self.smart.inspect(
                url,
                use_session=use_session,
                session_browser=session_browser,
                proxy=proxy,
                force_generic=True,
                headers=headers,
                insecure=insecure,
            )
        except DownloadError:
            return None
        if isinstance(inspected, PlaylistInfo):
            return Resolution(url=url, kind=JobKind.SMART, playlist=inspected)
        if inspected.options:
            return Resolution(url=url, kind=JobKind.SMART, media=inspected)
        return None
