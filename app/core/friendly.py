"""Download errors in words a person can act on, in their language.

The engines report precise, English, sometimes very technical text ("server
responded with HTTP 403"). That stays stored and is shown as the detail; this
adds the sentence people read first: what went wrong and what to do about it.
"""

from __future__ import annotations

import re

from app.core.i18n import N_, t

#: (pattern, message), first match wins - the specific ones come first.
_MESSAGES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE), message)
    for pattern, message in (
        (
            r"certificate .*has changed",
            N_(
                "This server's certificate changed since you trusted it, so somebody may be "
                "pretending to be it. If you replaced it yourself, forget the saved "
                "certificates in Settings, Security."
            ),
        ),
        (
            r"torrent is already in your downloads",
            N_("This torrent is already in your downloads."),
        ),
        (
            r"download folder is not available",
            N_(
                "The download folder is not available. Connect the drive, or choose another folder."
            ),
        ),
        (
            r"not enough free disk space|no space left|winerror 112|disk full|errno 28",
            N_("Not enough free space on the drive. Free some space, then try again."),
        ),
        (
            r"\bdrm\b|copy.?protect",
            N_("This video is copy-protected (DRM), so it cannot be downloaded."),
        ),
        (
            r"private video|members.only|sign in|log ?in|login|cookies|age.?restrict",
            N_("The site wants you to sign in. Sign in with your browser, then try again."),
        ),
        (
            r"http (error )?407|proxy",
            N_("The proxy did not let this through. Check the proxy in Settings."),
        ),
        (
            r"\bhttp (error )?(401|403)\b|forbidden|unauthorized|\b530\b|access denied"
            r"|authentication",
            N_(
                "The server refused access. The link may have expired: "
                "open the page again and start a new download."
            ),
        ),
        (
            r"\bhttp (error )?(404|410)\b|not found|no such (file|key)|video unavailable",
            N_("The file is no longer at this address."),
        ),
        (
            r"\bhttp (error )?(429|509)\b|too many requests|rate.?limit",
            N_("The server asks for a break because of too many requests. Try again later."),
        ),
        (
            r"\bhttp (error )?5\d\d\b|bad gateway|service unavailable",
            N_("The server has a problem at the moment. Try again later."),
        ),
        (
            r"certificate|\bssl\b|\btls\b",
            N_("The secure connection failed: the server's certificate is not trusted."),
        ),
        (
            r"permission denied|winerror 5\b|errno 13|read-only",
            N_("GrabLine may not write to this folder. Choose another folder."),
        ),
        (
            r"ffmpeg",
            N_("The video could not be put together. Check FFmpeg in Settings, then try again."),
        ),
        (
            r"timed? ?out|connection|getaddrinfo|name or service|network|unreachable|"
            r"resolve host|disconnected|closed early|incomplete",
            N_("The connection was lost or the server did not answer. Try again."),
        ),
        (
            r"unsupported url|no (video|media)|web page|html",
            N_("There is no downloadable file at this address."),
        ),
        (
            r"internal error",
            N_("Something went wrong inside GrabLine. Try again."),
        ),
    )
)


def describe(error: str | None) -> str:
    """What to tell the user about ``error``: a translated sentence, or the
    engine's own words when nothing here fits them."""
    if not error:
        return ""
    for pattern, message in _MESSAGES:
        if pattern.search(error):
            return t(message)
    return error
