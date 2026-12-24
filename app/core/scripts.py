"""Execute a user-configured command when a download completes.

The command is the user's own, run on their own machine because they typed it
into Settings - but it is still split into arguments and run as a list, never
through a shell (S1), with the finished file's path appended as the last
argument. Runs detached; failures log and never disturb the queue.
"""

from __future__ import annotations

import logging
import shlex
import subprocess
import sys
from pathlib import Path

from app.core import proc

log = logging.getLogger(__name__)


def split_command(command: str, *, windows: bool = sys.platform == "win32") -> list[str]:
    """The command as arguments. Raises ValueError on an unclosed quote.

    On Windows a backslash separates folders; the POSIX rules treat it as an
    escape and turned ``C:\\Tools\\scan.exe`` into ``C:Toolsscan.exe``.
    """
    if not windows:
        return shlex.split(command)
    if Path(command).is_file():  # a bare path with spaces in it, unquoted
        return [command]
    lexer = shlex.shlex(command, posix=True, punctuation_chars=False)
    lexer.whitespace_split = True
    lexer.commenters = ""
    lexer.escape = ""
    lexer.quotes = "\"'"
    return list(lexer)


def run_script(command: str, file_path: str) -> bool:
    """Launch ``command`` with ``file_path`` appended. Returns whether it
    started (not whether it succeeded - it runs detached)."""
    command = command.strip()
    if not command:
        return False
    try:
        parts = split_command(command)
    except ValueError as exc:
        log.warning("script setting could not be parsed: %s", exc)
        return False
    if not parts:
        return False
    arguments: list[str] | str = [*parts, file_path]
    if sys.platform == "win32" and parts[0].lower().endswith((".bat", ".cmd")):
        # Batch files are run by cmd.exe, which gives & | > a meaning outside
        # quotes - and a downloaded file's name can contain &. Quote everything
        # (a Windows name cannot contain a quote itself).
        arguments = " ".join(f'"{part}"' for part in [*parts, file_path])
    try:
        # env=clean_env() so the user's command runs against system libraries,
        # not the frozen app's bundled ones (see proc.clean_env). No console
        # window: it would flash up over whatever the user is doing.
        subprocess.Popen(  # never a shell (S1)
            arguments, env=proc.clean_env(), creationflags=proc.NO_WINDOW
        )
        return True
    except OSError as exc:
        log.warning("script failed to start (%s): %s", parts[0], exc)
        return False
