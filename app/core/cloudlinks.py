"""Turn a cloud *share* link into a direct-download URL the normal segmented
engine can fetch - so a Google Drive / Dropbox / OneDrive / Nextcloud / Box
link you were sent downloads at full speed with resume, no account needed.

These are public-share transforms only. Private, whole-account access
(OAuth) is deliberately not here: an open-source app can't ship the client
secrets each provider's OAuth requires. Credentialed access lives in the
protocol engine instead (SFTP/FTP/WebDAV/S3 - see app.engines.cloud).
"""

from __future__ import annotations

import base64
import re
from urllib.parse import SplitResult, parse_qs, urlencode, urlsplit, urlunsplit

_DRIVE_ID = re.compile(r"/file/d/([-\w]+)")
_DRIVE_HOSTS = {"drive.google.com", "docs.google.com"}
_DRIVE_CONTENT_HOST = "drive.usercontent.google.com"


def _is_provider_host(parts: SplitResult, domain: str) -> bool:
    host = (parts.hostname or "").lower()
    return host == domain or host.endswith("." + domain)


def _google_drive(url: str, parts: SplitResult) -> str | None:
    host = (parts.hostname or "").lower()
    if host == _DRIVE_CONTENT_HOST:
        if parts.path != "/download" or not parse_qs(parts.query).get("id"):
            return None
        if parse_qs(parts.query).get("confirm"):
            return url  # already a confirmed download URL
        query = f"{parts.query}&confirm=t" if parts.query else "confirm=t"
        return urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment))
    if host not in _DRIVE_HOSTS:
        return None
    match = _DRIVE_ID.search(parts.path)
    file_id = match.group(1) if match else parse_qs(parts.query).get("id", [None])[0]
    if not file_id:
        return None
    # The old drive.google.com/uc endpoint can still return a virus-scan HTML
    # page even with confirm=t. The content host serves the file directly.
    direct_query = {"id": file_id, "export": "download", "confirm": "t"}
    source_query = parse_qs(parts.query)
    for key in ("resourcekey", "authuser"):
        if source_query.get(key):
            direct_query[key] = source_query[key][-1]
    return f"https://{_DRIVE_CONTENT_HOST}/download?{urlencode(direct_query)}"


def is_google_drive_file(url: str) -> bool:
    """Whether this is a Drive file URL that should use the direct engine."""
    parts = urlsplit(url)
    return parts.scheme in ("http", "https") and _google_drive(url, parts) is not None


def _dropbox(url: str, parts: SplitResult) -> str | None:
    if _is_provider_host(parts, "dropboxusercontent.com"):
        return url  # already a direct-content host
    if not _is_provider_host(parts, "dropbox.com"):
        return None
    query = parse_qs(parts.query)
    query["dl"] = ["1"]  # dl=1 forces the file instead of the preview page
    new_query = "&".join(f"{k}={v[-1]}" for k, v in query.items())
    return urlunsplit((parts.scheme, parts.netloc, parts.path, new_query, ""))


def _onedrive(url: str, parts: SplitResult) -> str | None:
    known = any(
        _is_provider_host(parts, domain)
        for domain in ("1drv.ms", "onedrive.live.com", "sharepoint.com")
    )
    if not known:
        return None
    # The documented no-auth transform: base64url the whole share URL into the
    # public shares content endpoint (works for 1drv.ms and onedrive.live.com).
    token = base64.urlsafe_b64encode(url.encode()).decode().rstrip("=")
    return f"https://api.onedrive.com/v1.0/shares/u!{token}/root/content"


#: What a Google editor's file is saved as, by the word in its address.
_GOOGLE_EXPORTS = {
    "document": "docx",
    "spreadsheets": "xlsx",
    "presentation": "pptx",
    "drawings": "png",
}
_GOOGLE_DOC = re.compile(r"/(document|spreadsheets|presentation|drawings)(?:/u/\d+)?/d/([-\w]+)")


def _google_docs(url: str, parts: SplitResult) -> str | None:
    """A Google document, sheet or presentation, as an Office file."""
    if (parts.hostname or "").lower() != "docs.google.com":
        return None
    match = _GOOGLE_DOC.match(parts.path)
    if not match or match.group(2) == "e":  # /d/e/... is a published web page
        return None
    if "/export" in parts.path:
        return url
    kind, file_id = match.groups()
    extension = _GOOGLE_EXPORTS[kind]
    if kind in ("presentation", "drawings"):
        return f"https://docs.google.com/{kind}/d/{file_id}/export/{extension}"
    return f"https://docs.google.com/{kind}/d/{file_id}/export?format={extension}"


#: A file's page on a code host, and the word that turns it into the file.
_CODE_PAGES = (
    ("github.com", re.compile(r"(/[^/]+/[^/]+)/blob/(.+)"), r"\1/raw/\2"),
    ("huggingface.co", re.compile(r"(/.+?)/blob/(.+)"), r"\1/resolve/\2"),
    ("gitlab.com", re.compile(r"(/.+?/-)/blob/(.+)"), r"\1/raw/\2"),
    ("codeberg.org", re.compile(r"(/[^/]+/[^/]+)/src/(.+)"), r"\1/raw/\2"),
    ("bitbucket.org", re.compile(r"(/[^/]+/[^/]+)/src/([^/]+/.+)"), r"\1/raw/\2"),
)


def _code_page(url: str, parts: SplitResult) -> str | None:
    host = (parts.hostname or "").lower().removeprefix("www.")
    for known, page, raw in _CODE_PAGES:
        if host == known and (match := page.fullmatch(parts.path)):
            # A folder's page has no file behind it.
            if known == "codeberg.org" and "." not in parts.path.rsplit("/", 1)[-1]:
                return None
            return urlunsplit((parts.scheme, parts.netloc, match.expand(raw), "", ""))
    return None


def _pixeldrain(url: str, parts: SplitResult) -> str | None:
    if not _is_provider_host(parts, "pixeldrain.com"):
        return None
    match = re.fullmatch(r"/u/([-\w]+)/?", parts.path)
    return f"https://pixeldrain.com/api/file/{match.group(1)}?download" if match else None


def _sourceforge(url: str, parts: SplitResult) -> str | None:
    """A project's page: its big green button gives the latest version."""
    if (parts.hostname or "").lower().removeprefix("www.") != "sourceforge.net":
        return None
    match = re.fullmatch(r"(/projects/[-\w.]+)(?:/files)?/?", parts.path)
    return f"https://sourceforge.net{match.group(1)}/files/latest/download" if match else None


#: Hosts whose /s/ links are handled by their own transform, not Nextcloud's.
_OTHER_SHARE_HOSTS = ("box.com", "dropbox.com", "google.com", "onedrive.live.com")


#: Sites with their own unrelated /s/ links (Reddit's app shares, Instagram
#: stories, Medium posts ...). Rewriting those broke a link that worked.
_NOT_NEXTCLOUD = (
    *("reddit.com", "instagram.com", "facebook.com", "medium.com", "threads.net"),
    *("tiktok.com", "youtube.com", "twitter.com", "x.com", "pinterest.com"),
    *("weibo.com", "baidu.com", "quora.com", "substack.com", "telegram.org", "t.me"),
)
#: A share is /s/TOKEN at the top, or below one install folder and/or
#: index.php - never deep inside a site's own paths (/r/videos/s/...).
_NEXTCLOUD_SHARE = re.compile(r"((?:/[-\w.]+)?(?:/index\.php)?/s/[-\w]+)/?")


def _nextcloud(url: str, parts: SplitResult) -> str | None:
    # Nextcloud / ownCloud is self-hosted (any host), so this /s/ transform is
    # the catch-all - skip the sites whose /s/ means something else.
    if any(_is_provider_host(parts, known) for known in (*_OTHER_SHARE_HOSTS, *_NOT_NEXTCLOUD)):
        return None
    match = _NEXTCLOUD_SHARE.fullmatch(parts.path)
    if not match:
        return None
    path = f"{match.group(1)}/download"
    return urlunsplit((parts.scheme, parts.netloc, path, parts.query, ""))


def _box(url: str, parts: SplitResult) -> str | None:
    if not _is_provider_host(parts, "box.com"):
        return None
    if "/shared/static/" in parts.path:
        return url  # already the direct static form
    # A /s/ share page needs the file id we don't have without the API.
    return None


#: Services recognised by their own address; what they return is a file, so no
#: video extractor needs to look at it first.
_KNOWN_SERVICES = (
    _google_drive,
    _google_docs,
    _dropbox,
    _onedrive,
    _box,
    _code_page,
    _pixeldrain,
    _sourceforge,
)
_TRANSFORMS = (*_KNOWN_SERVICES, _nextcloud)


def is_known_share(url: str) -> bool:
    """Whether ``url`` is a file share of a service GrabLine knows by name."""
    parts = urlsplit(url)
    return parts.scheme in ("http", "https") and any(
        transform(url, parts) is not None for transform in _KNOWN_SERVICES
    )


def direct_download_url(url: str) -> str | None:
    """A direct-download URL for a recognized cloud *share* link, or None.

    The result is a plain https URL, so the caller routes it straight to the
    segmented downloader - full speed, resume, the lot.
    """
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        return None
    for transform in _TRANSFORMS:
        result = transform(url, parts)
        if result is not None:
            return result
    return None


#: Services whose downloads need end-to-end decryption or a proprietary,
#: client-secret OAuth flow an open-source app can't ship - we say so plainly
#: instead of failing with a confusing HTML/parse error.
_UNSUPPORTED = {
    "mega.nz": "Mega files are end-to-end encrypted; decrypting them needs the MEGAcmd tool.",
    "mega.co.nz": "Mega files are end-to-end encrypted; decrypting them needs the MEGAcmd tool.",
    "drive.proton.me": "Proton Drive is end-to-end encrypted and has no public download API.",
    "icloud.com": "iCloud has no public download API; use SFTP/WebDAV or a share link instead.",
}


def unsupported_cloud_reason(url: str) -> str | None:
    """An honest, specific message for a cloud host GrabLine deliberately does
    not download from, or None. Keeps us from silently mangling the URL."""
    parts = urlsplit(url)
    for known, reason in _UNSUPPORTED.items():
        if _is_provider_host(parts, known):
            return reason
    return None
