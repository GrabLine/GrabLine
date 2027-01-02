"""Faults found by downloading from real sites (scripts/site_check.py)."""

from __future__ import annotations

import gzip
import http.server
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest

from app.core import cloudlinks, landing, naming, net
from app.core.downloader import SegmentedDownload
from app.core.errors import DownloadError
from app.core.models import JobKind, JobStatus
from app.core.probe import _filename_from_disposition, probe
from app.core.resolver import Resolution, Resolver, _why_not
from app.db.database import Database
from app.engines import cloud, smart
from app.engines.smart import _looks_like_auth_wall, curate_formats, friendly_error
from app.tests.media_server import payload
from app.ui.batch_dialog import BatchImportThread


@pytest.mark.parametrize(
    ("page", "file"),
    [
        (
            "https://github.com/octocat/Hello-World/blob/master/README",
            "https://github.com/octocat/Hello-World/raw/master/README",
        ),
        (
            "https://huggingface.co/gpt2/blob/main/config.json",
            "https://huggingface.co/gpt2/resolve/main/config.json",
        ),
        (
            "https://gitlab.com/group/sub/project/-/blob/main/a.txt?ref_type=heads",
            "https://gitlab.com/group/sub/project/-/raw/main/a.txt",
        ),
        (
            "https://codeberg.org/forgejo/forgejo/src/branch/forgejo/README.md",
            "https://codeberg.org/forgejo/forgejo/raw/branch/forgejo/README.md",
        ),
        (
            "https://docs.google.com/document/d/abc_1/edit?usp=sharing",
            "https://docs.google.com/document/d/abc_1/export?format=docx",
        ),
        (
            "https://docs.google.com/spreadsheets/u/0/d/abc/edit#gid=0",
            "https://docs.google.com/spreadsheets/d/abc/export?format=xlsx",
        ),
        (
            "https://docs.google.com/presentation/d/abc/edit",
            "https://docs.google.com/presentation/d/abc/export/pptx",
        ),
        ("https://pixeldrain.com/u/AbC123", "https://pixeldrain.com/api/file/AbC123?download"),
    ],
)
def test_a_files_page_leads_to_the_file(page: str, file: str) -> None:
    assert cloudlinks.direct_download_url(page) == file
    assert cloudlinks.is_known_share(page)


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/GrabLine/grabline",
        "https://github.com/GrabLine/grabline/tree/main/app",
        "https://docs.google.com/document/d/e/2PACX-x/pub",
        "https://codeberg.org/forgejo/forgejo/src/branch/forgejo/docs",
        "https://www.youtube.com/watch?v=aqz-KE-bpKQ",
    ],
)
def test_other_pages_are_left_alone(url: str) -> None:
    assert cloudlinks.direct_download_url(url) is None
    assert not cloudlinks.is_known_share(url)


def test_names_get_the_right_ending() -> None:
    epub = naming.filename_with_type("11.epub3.images", "application/epub+zip")
    assert epub == "11.epub3.images.epub"
    assert naming.filename_with_type("notes.md", "text/plain") == "notes.md"
    assert naming.filename_with_type("photo.jpeg", "image/jpeg") == "photo.jpeg"
    assert naming.without_media_extension("holiday.MP4") == "holiday"
    assert naming.without_media_extension("Mr. Smith") == "Mr. Smith"
    assert naming.without_media_extension(".mp4") == ".mp4"


def test_formats_without_details_are_still_offered() -> None:
    plain = {"formats": [{"format_id": "0", "url": "https://x/a.mp4", "ext": "mp4"}]}
    assert curate_formats(plain)
    assert curate_formats({"url": "https://x/a.mp4", "ext": "mp4", "title": "a"})
    assert curate_formats({"formats": [{"format_id": "a", "url": "https://x/a", "ext": "mp3"}]})
    assert curate_formats({"formats": []}) == ()


def test_errors_are_plain_and_never_blank() -> None:
    assert friendly_error("\x1b[0;31mERROR:\x1b[0m broken") == "broken"
    assert friendly_error("ERROR: \r[download] Got error: reset") == "[download] Got error: reset"
    assert friendly_error("ERROR: ").strip()
    for wall in (
        "[vimeo] 1: The web client only works when logged-in. Use --cookies, --password",
        "[Reddit] x: Account authentication is required. Use --cookies-from-browser",
    ):
        assert _looks_like_auth_wall(wall)
        assert "sign in" in friendly_error(wall).lower()
        assert "--" not in friendly_error(wall)


@pytest.fixture()
def packing_server() -> Any:
    """Packs every answer with gzip, whatever the request asked for."""
    data = payload(300_000, 5)

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body = data if self.path.endswith(".tar.gz") else gzip.compress(data)
            self.send_response(200)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args: Any) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", data
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("name", ["data.bin", "code.tar.gz"])
def test_a_packed_download_is_unpacked(
    packing_server: Any, db: Database, dest: Path, name: str
) -> None:
    # A .tar.gz with the same label is the file itself and stays as it is.
    from app.core.downloader import SegmentedDownload

    base, data = packing_server
    job = db.create_job(f"{base}/{name}", str(dest), name)
    assert SegmentedDownload(db, job, connections=4).run() is JobStatus.COMPLETED
    assert (dest / name).read_bytes() == data


def test_a_given_sftp_password_is_the_only_login_tried(monkeypatch: pytest.MonkeyPatch) -> None:
    import paramiko

    seen: dict[str, Any] = {}

    def connect(_self: Any, *_args: Any, **kwargs: Any) -> None:
        seen.update(kwargs)
        raise OSError("stop here")

    monkeypatch.setattr(paramiko.SSHClient, "connect", connect)
    with pytest.raises(Exception, match="stop here"), cloud_client():
        pass
    assert seen["look_for_keys"] is False
    assert seen["allow_agent"] is False


def cloud_client() -> Any:
    return cloud._sftp_client("sftp://demo:secret@example.com/readme.txt", None)


def _flaky(faults: list[Exception]) -> httpx.Client:
    def answer(request: httpx.Request) -> httpx.Response:
        if faults:
            raise faults.pop(0)
        return httpx.Response(206, headers={"Content-Range": "bytes 0-0/10"}, content=b"x")

    return httpx.Client(transport=httpx.MockTransport(answer))


def test_one_dropped_connection_is_asked_again():
    for fault in (httpx.ConnectTimeout("slow"), httpx.ReadError("reset")):
        with _flaky([fault]) as client:
            assert probe(client, "https://x.test/a.bin").total_size == 10
    with _flaky([httpx.ReadTimeout("slow")] * 2) as client, pytest.raises(DownloadError):
        probe(client, "https://x.test/a.bin")
    with _flaky([httpx.ConnectError("no such host")]) as client, pytest.raises(DownloadError):
        probe(client, "https://x.test/a.bin")


def test_a_busy_or_silent_server_is_not_called_empty():
    assert "too many requests" in _why_not("server responded with HTTP 429")
    assert "Try again" in _why_not("could not reach server: The handshake operation timed out")
    assert _why_not("the server refused this download (HTTP 403). Do this.").endswith("Do this.")


def test_wikimedia_is_asked_under_our_own_name_with_few_connections(tmp_path: Path):
    url = "https://upload.wikimedia.org/a/big.jpg"
    sent = net.named_headers(url, {"user-agent": "Mozilla/5.0", "Referer": "r", "Cookie": "c"})
    assert sent == {"Cookie": "c", "User-Agent": net.OWN_USER_AGENT}
    assert net.named_headers("https://notwikimedia.org/a", {"Referer": "r"}) == {"Referer": "r"}
    db = Database(tmp_path / "t.db")
    try:
        job = db.create_job(url, str(tmp_path), "big.jpg")
        task = SegmentedDownload(db, job, connections=8)
        assert task.connections == net.POLITE_CONNECTIONS
        assert task._client.headers["User-Agent"] == net.OWN_USER_AGENT
        assert "Referer" not in task._client.headers
    finally:
        db.close()


VLC_PAGE = """<!-- <a href="/old/vlc.zip">vlc</a> -->
<meta http-equiv="refresh" content="5;URL='https://mirror.example/a/vlc.zip'" />
<a href="https://other.example/b/vlc.zip">mirror</a><a href="https://other.example/news">news</a>"""


def test_a_mirror_page_leads_to_the_file_that_was_asked_for() -> None:
    assert landing.certain_links(VLC_PAGE, "https://get.example/vlc.zip") == [
        "https://mirror.example/a/vlc.zip",
        "https://other.example/b/vlc.zip",
    ]


@pytest.mark.parametrize(
    ("page", "url", "links"),
    [
        (
            '<meta property="og:image" content="https://i.imgur.com/21y.png?fb">',
            "https://imgur.com/21y",
            ["https://i.imgur.com/21y.png"],
        ),
        (
            '<meta property="og:image" content="https://i.example/small.jpg">',
            "https://blog.example/post",
            [],  # every web page has a picture for link previews
        ),
        (
            '<meta property="og:image" content="https://i.postimg.cc/s/a.jpg">'
            '<a id="download" href="https://i.postimg.cc/l/a.jpg?dl=1&amp;x=2">Download</a>',
            "https://postimg.cc/abc",
            ["https://i.postimg.cc/l/a.jpg?dl=1&x=2", "https://i.postimg.cc/s/a.jpg"],
        ),
        (
            '{"fileUrl":"https:\\/\\/files.freemusicarchive.org\\/a.mp3"}',
            "https://freemusicarchive.org/music/a/b/",
            ["https://files.freemusicarchive.org/a.mp3"],
        ),
    ],
)
def test_what_a_page_says_about_its_file(page: str, url: str, links: list[str]) -> None:
    assert landing.certain_links(page, url) == links


def test_a_download_button_and_a_script_that_goes_to_the_file() -> None:
    url = "https://files.example/downloading/"
    assert landing.likely_links('<a href="/f/1" download>Save</a>', url) == [
        "https://files.example/f/1"
    ]
    two = '<a href="/f/1" download>One</a><a href="/f/2" download>Two</a>'
    assert landing.likely_links(two, url) == []
    script = (
        'Your download starts soon <script>window.location = "/redir/?a=1";'
        'location.href="https://adverts.example/x.exe"</script>'
    )
    assert landing.likely_links(script, url) == ["https://files.example/redir/?a=1"]


def test_a_broken_page_is_read_quickly() -> None:
    for page in ("<!--" * 200_000, "<a " * 300_000, '<a href="' * 100_000, "<a href=//[bad>x"):
        landing.certain_links(page, "https://files.example/a.zip")
        landing.likely_links(page + "download", "https://files.example/a.zip")


class _Pages(http.server.BaseHTTPRequestHandler):
    """/tool.zip is a page that forwards to a mirror step, which forwards to the file."""

    def do_GET(self) -> None:
        pages = {
            "/tool.zip": '<meta http-equiv="refresh" content="0; url=/step">',
            "/step": '<meta http-equiv="refresh" content="0; url=/files/tool.zip">',
            "/article": '<meta http-equiv="refresh" content="300; url=/article2">',
            "/article2": "<p>More news</p>",
        }
        body = pages.get(self.path, "").encode() or payload(5000)
        kind = "text/html" if self.path in pages else "application/zip"
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: Any) -> None:
        pass


def test_the_resolver_follows_a_download_page_to_its_file(monkeypatch: pytest.MonkeyPatch) -> None:
    resolver = Resolver()
    monkeypatch.setattr(resolver, "_try_generic", lambda *_a, **_k: None)
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Pages) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_port}"
        found = resolver.resolve(f"{base}/tool.zip")
        assert (found.kind, found.url) == (JobKind.DIRECT, f"{base}/files/tool.zip")
        # A page that only leads to other pages is still no file.
        assert resolver.resolve(f"{base}/article").kind is None
        server.shutdown()


def test_a_picture_the_video_engine_refuses_is_still_a_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolver = Resolver()
    monkeypatch.setattr(resolver.smart, "matches", lambda _url: True)

    def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise DownloadError("not a video")

    monkeypatch.setattr(resolver.smart, "inspect", refuse)
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Pages) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_port}"
        assert resolver.resolve(f"{base}/files/photo.zip").kind is JobKind.DIRECT
        assert resolver.resolve(f"{base}/article").message == "not a video"
        server.shutdown()


def test_a_path_in_the_servers_file_name_is_dropped() -> None:
    assert _filename_from_disposition('attachment; filename="/0707.mp3"') == "0707.mp3"
    assert _filename_from_disposition("attachment") is None


def test_sourceforge_project_pages() -> None:
    latest = "https://sourceforge.net/projects/sevenzip/files/latest/download"
    assert cloudlinks.direct_download_url("https://sourceforge.net/projects/sevenzip/") == latest
    assert cloudlinks.direct_download_url("https://sourceforge.net/projects/sevenzip/files/") == (
        latest
    )
    assert cloudlinks.direct_download_url("https://sourceforge.net/projects/a/files/b/") is None


def test_an_accepted_certificate_keeps_the_download_on_its_own_site() -> None:
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Pages) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        link = f"http://127.0.0.1:{server.server_port}/files/tool.zip"
        with net.build_client() as client:
            hooks = len(client.event_hooks["request"])
            follow = Resolver()._follow
            assert follow(client, "http://127.0.0.1/", [link], stay=True) is not None
            assert follow(client, "http://nas.local/", [link], stay=True) is None
            found = follow(client, "http://nas.local/", [link], stay=False)
            assert found is not None and found.led_off_site
            # No open connection from a page that came over HTTPS.
            assert follow(client, "https://nas.local/", [link], stay=False) is None
            metadata = "http://169.254.1.1/a"
            assert follow(client, "http://nas.local/", [metadata], stay=False) is None
            assert len(client.event_hooks["request"]) == hooks
        server.shutdown()


@pytest.mark.parametrize("insecure", [False, True])
def test_an_imported_list_uses_the_address_of_the_file(insecure: bool) -> None:
    added: list[str] = []
    manager = SimpleNamespace(
        add_url=lambda url, **_kw: added.append(url),
        add_torrent=lambda url, **_kw: added.append(url),
    )
    settings = SimpleNamespace(
        use_browser_session=False,
        session_browser="",
        insecure_ssl=False,
        proxy_for=lambda _url: None,
    )
    thread: Any = BatchImportThread(cast(Any, manager), cast(Any, settings), [], insecure=insecure)
    page = "https://drive.google.com/file/d/abc/view"
    for found in (
        Resolution(url="https://files.example/a.zip", kind=JobKind.DIRECT),
        Resolution(url="magnet:?xt=urn:btih:abc", kind=JobKind.TORRENT),
    ):
        resolver: Any = SimpleNamespace(resolve=lambda *_a, _r=found, **_k: _r)
        assert thread._queue_one(resolver, page) is None
    file = page if insecure else "https://files.example/a.zip"
    assert added == [file, "magnet:?xt=urn:btih:abc"]


# ---------------------------------------------------------------------- Vimeo


@pytest.mark.parametrize(
    ("address", "player", "page"),
    [
        ("vimeo.com/1084537", "video/1084537", "1084537"),
        ("vimeo.com/1084537?share=copy", "video/1084537", "1084537"),
        ("vimeo.com/channels/staffpicks/22439234", "video/22439234", "22439234"),
        ("vimeo.com/76979871/8272103f6e", "video/76979871?h=8272103f6e", "76979871/8272103f6e"),
        ("player.vimeo.com/video/1084537", "video/1084537", "1084537"),
        (
            "player.vimeo.com/video/76979871?a=1&h=8272103f6e&b=2",
            "video/76979871?h=8272103f6e",
            "76979871/8272103f6e",
        ),
    ],
)
def test_vimeo_page_leads_to_its_player(address: str, player: str, page: str) -> None:
    assert smart.vimeo_player(f"https://{address}") == (
        f"https://player.vimeo.com/{player}",
        f"https://vimeo.com/{page}",
    )


@pytest.mark.parametrize(
    "address", ["vimeo.com/ondemand/film/76979871", "vimeo.com/staffpicks", "notvimeo.com/1084537"]
)
def test_other_addresses_have_no_vimeo_player(address: str) -> None:
    assert smart.vimeo_player(f"https://{address}") is None


class _FakeYdl:
    def __init__(self, refusal: str = "", referer: str = "") -> None:
        self.refusal = refusal
        self.params = {"http_headers": {"Referer": referer}} if referer else {}
        self.asked: list[str] = []
        self.smuggled: list[str] = []

    def extract_info(self, url: str, download: bool) -> dict[str, str]:
        import yt_dlp

        self.asked.append(url.split("#", 1)[0])
        if "#" in url:
            self.smuggled.append(url)
        if self.refusal and "player." in url:
            raise yt_dlp.utils.DownloadError(self.refusal)
        return {"id": "1"}


_PAGE, _PLAYER = "https://vimeo.com/1", "https://player.vimeo.com/video/1"


@pytest.mark.parametrize(
    ("ydl", "signed_in", "asked"),
    [
        (_FakeYdl(), False, [_PLAYER]),
        (_FakeYdl("HTTP Error 403: Forbidden"), False, [_PLAYER, _PAGE]),
        (_FakeYdl(), True, [_PAGE]),
    ],
)
def test_vimeo_asks_the_page_when_the_player_refuses(
    ydl: _FakeYdl, signed_in: bool, asked: list[str]
) -> None:
    smart._ask_site(ydl, _PAGE, download=False, signed_in=signed_in)
    assert ydl.asked == asked


def test_a_protected_vimeo_video_is_not_asked_for_again() -> None:
    import yt_dlp

    ydl = _FakeYdl("This format is DRM protected")
    with pytest.raises(yt_dlp.utils.DownloadError, match="DRM"):
        smart._ask_site(ydl, _PAGE, download=True, signed_in=False)
    assert ydl.asked == [_PLAYER]


def test_a_vimeo_player_on_another_site_keeps_that_page() -> None:
    ydl = _FakeYdl(referer="https://site.example/film")
    smart._ask_site(ydl, _PLAYER, download=False, signed_in=False)
    assert ydl.smuggled == []
