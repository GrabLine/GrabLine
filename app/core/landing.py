"""Find the file behind a "your download will start shortly" page.

Mirror lists, file hosts and picture hosts answer a download link with a small
web page that leads on to the file. This module only reads the page and names
the addresses it leads to. The resolver then asks each of them, and uses one
only when a file, not another page, is there.
"""

from __future__ import annotations

import html
import re
from urllib.parse import unquote, urljoin, urlsplit

#: The lengths are limited so that a broken page cannot keep the search busy.
_TAG = re.compile(
    r"<(a|meta)\b((?:[^<>\"']|\"[^\"]{0,4096}\"|'[^']{0,4096}'){0,8192})>", re.IGNORECASE
)
_ATTRIBUTE = re.compile(r"([\w:-]+)(?:\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s\"'>]+)))?")
_REFRESH = re.compile(r"^\s*[\d.]+\s*[;,]\s*url\s*=\s*['\"]?([^'\"]+)", re.IGNORECASE)
#: A script that sends the browser on to an address written out in the page.
_GOES_TO = re.compile(
    r"(?:window\.|document\.|self\.|top\.)?location(?:\.href)?\s*=\s*(['\"])([^'\"\s]+)\1"
)
_FILE_ENDING = re.compile(r"\.(?!html?$|php$|aspx?$|jsp$)[a-z0-9]{1,8}$", re.IGNORECASE)
_BUTTON = re.compile(r"^(?:btn[-_]?)?download(?:[-_]?(?:btn|button|link|file))?$", re.IGNORECASE)
#: Their pages show one picture and name its address for link previews.
_PICTURE_HOSTS = ("imgur.com", "ibb.co", "postimg.cc", "postimg.org", "flickr.com", "flic.kr")
_TRACK_FILE = re.compile(r'"fileUrl":"(https:[^"]+)"')


def _on(url: str, *domains: str) -> bool:
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return False
    return any(host == domain or host.endswith("." + domain) for domain in domains)


def is_picture_page(url: str) -> bool:
    return _on(url, *_PICTURE_HOSTS)


def has_file_ending(url: str) -> bool:
    """Whether the address names a file (``photo.png``), not a page."""
    return _FILE_ENDING.search(urlsplit(url).path) is not None


def _without_comments(page: str) -> str:
    kept = []
    for number, piece in enumerate(page.split("<!--")):
        kept.append(piece.partition("-->")[2] if number else piece)
    return "".join(kept)


def _absolute(link: str, page_url: str) -> str:
    """``link`` as the page means it; empty when it is no web address."""
    try:
        url = urljoin(page_url, link.strip()).split("#")[0]
        parts = urlsplit(url)
        return url if parts.scheme in ("http", "https") and parts.hostname else ""
    except ValueError:
        return ""


def _tags(page: str) -> list[tuple[str, dict[str, str]]]:
    found = []
    for tag, rest in _TAG.findall(_without_comments(page)):
        attributes = {
            name.lower(): html.unescape(double or single or bare)
            for name, double, single, bare in _ATTRIBUTE.findall(rest)
        }
        found.append((tag.lower(), attributes))
    return found


def _name(url: str) -> str:
    return unquote(urlsplit(url).path).rsplit("/", 1)[-1]


def _clean(links: list[str], page_url: str) -> list[str]:
    """Absolute web addresses, each once, without the page itself."""
    page = page_url.split("#")[0]
    result: list[str] = []
    for link in links:
        url = _absolute(link, page_url)
        if url and url != page and url not in result:
            result.append(url)
    return result


def certain_links(page: str, page_url: str) -> list[str]:
    """Where the page says the requested file is: its own forwarding, or a link
    to a file of the very name that was asked for."""
    wanted = _name(page_url)
    forwards: list[str] = []
    mirrors: list[str] = []
    pictures: list[str] = []
    for tag, attributes in _tags(page):
        if tag == "a":
            href = attributes.get("href", "")
            if wanted and has_file_ending(page_url) and _name(_absolute(href, page_url)) == wanted:
                mirrors.append(href)
        elif attributes.get("http-equiv", "").lower() == "refresh":
            if match := _REFRESH.match(attributes.get("content", "")):
                forwards.append(match.group(1))
        elif attributes.get("property", "").lower() == "og:image" and is_picture_page(page_url):
            # Imgur adds ?fb for a cropped preview; the picture is without it.
            pictures.append(attributes.get("content", "").removesuffix("?fb"))
    tracks: list[str] = []
    if _on(page_url, "freemusicarchive.org"):
        tracks = [text.replace("\\/", "/") for text in _TRACK_FILE.findall(page)]
        if len(set(tracks)) != 1:
            tracks = []  # an album or a list, not one song
    buttons = _buttons(page) if pictures else []  # the full size, where there is one
    return _clean([*forwards, *mirrors, *buttons, *pictures[:1], *tracks], page_url)


def _buttons(page: str) -> list[str]:
    """The page's download button, when it has exactly one."""
    links = {
        attributes["href"]
        for tag, attributes in _tags(page)
        if tag == "a"
        and attributes.get("href")
        and ("download" in attributes or _BUTTON.match(attributes.get("id", "")))
    }
    return list(links) if len(links) == 1 else []


def likely_links(page: str, page_url: str) -> list[str]:
    """Where the download button leads, or the page's script goes by itself.
    Less sure than `certain_links`, so a video on the page comes first."""
    links = _buttons(page)
    if "download" in page.lower():
        host = (urlsplit(page_url).hostname or "").lower().removeprefix("www.")
        # Only within the same site: scripts also lead to adverts.
        links += [
            target
            for _quote, target in _GOES_TO.findall(page)
            if _on(_absolute(target, page_url), host)
        ]
    return _clean(links, page_url)
