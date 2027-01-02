"""Download from real public sites with GrabLine's own resolver and engine.

Each line of ``site_check_links.json`` is one way a website hands out a file:
ranges, no ranges, redirects, share links, streams, video sites and so on. Run
it by hand before a release; it needs the internet, so CI does not run it.

    python scripts/site_check.py [id ...] [--jobs 8] [--timeout 150]

Uses a temporary profile and folder, never the real download list.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
LINKS = Path(__file__).with_name("site_check_links.json")


def wrong_file(link: dict[str, Any], path: Path) -> str | None:
    """Why ``path`` is not the file the link promises, or None when it is."""
    data = path.read_bytes()
    if not data:
        return "the file is empty"
    if "size" in link and len(data) != link["size"]:
        return f"size {len(data)}, expected {link['size']}"
    if len(data) < link.get("min", 1):
        return f"only {len(data)} bytes"
    if "magic" in link and not data.startswith(bytes.fromhex(link["magic"])):
        return f"starts with {data[:12]!r}"
    if "contains" in link and link["contains"].encode() not in data.lower():
        return "the text is not in the file"
    start = data[:200].lstrip().lower()
    if "contains" not in link and start.startswith((b"<!doctype html", b"<html")):
        return "a web page was saved"
    if path.suffixes[-2:-1] == [path.suffix]:
        return f"the ending is doubled: {path.name!r}"
    if "name" in link and path.name != link["name"]:
        return f"named {path.name!r}"
    return None


def check(link: dict[str, Any], base: Path, timeout: float) -> tuple[bool, str]:
    from app.core.manager import DownloadManager
    from app.core.models import JobKind, JobStatus
    from app.core.resolver import Resolver
    from app.db.database import Database
    from app.engines.smart import option_for_label

    work = base / link["id"]
    out = work / "files"
    out.mkdir(parents=True)
    found = Resolver().resolve(link["url"])
    if found.kind is None:
        return False, f"refused: {found.message}"
    if link.get("torrent"):
        ok = found.kind is JobKind.TORRENT
        return ok, f"resolved as {found.kind}"
    manager = DownloadManager(Database(work / "db.sqlite3"))
    try:
        if found.kind is JobKind.CLOUD:
            job = manager.add_cloud(found.url, dest_dir=out)
        elif found.kind is JobKind.HLS:
            job = manager.add_hls(
                found.url, dest_dir=out, variant=found.variants[-1] if found.variants else None
            )
        elif found.kind is JobKind.SMART and found.playlist is not None:
            entry = found.playlist.entries[0]
            option = option_for_label("Best", ())
            if option is None:
                return False, "no quality to choose"
            job = manager.add_smart_entry(entry.url, entry.title, option, dest_dir=out)
        elif found.kind is JobKind.SMART and found.media is not None:
            options = found.media.options
            video = [o for o in options if o.kind == "video" and o.height]
            job = manager.add_smart(
                found.url,
                found.media,
                min(video, key=lambda o: o.height or 0) if video else options[0],
                dest_dir=out,
            )
        else:
            job = manager.add_url(found.url, dest_dir=out, probe=found.probe)
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            now = manager.db.get_job(job.id)
            assert now is not None
            arrived = max(now.downloaded, manager.db.job_downloaded(job.id))
            if link.get("partial") and arrived > 1_500_000:
                return True, f"{found.kind.value}: {now.filename} is arriving"
            if now.status is JobStatus.COMPLETED:
                files = [p for p in out.rglob("*") if p.is_file()]
                if not files:
                    return False, "finished without a file"
                path = max(files, key=lambda p: p.stat().st_size)
                bad = wrong_file(link, path)
                detail = f"{found.kind.value}: {path.name} ({path.stat().st_size} bytes)"
                return bad is None, f"{detail} {bad or ''}".strip()
            if now.status is JobStatus.FAILED:
                return False, f"{found.kind.value} failed: {now.error}"
            time.sleep(0.25)
        return False, f"{found.kind.value}: still running after {timeout:.0f} s"
    finally:
        manager.shutdown(timeout=3)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ids", nargs="*")
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--timeout", type=float, default=150)
    args = parser.parse_args()
    links = json.loads(LINKS.read_text(encoding="utf-8"))
    if args.ids:
        links = [link for link in links if link["id"] in args.ids]
    base = Path(tempfile.mkdtemp(prefix="grabline-sites-"))
    os.environ["LOCALAPPDATA"] = str(base / "profile")

    def run(link: dict[str, Any]) -> bool:
        start = time.monotonic()
        try:
            ok, text = check(link, base, args.timeout)
        except Exception:
            ok, text = False, traceback.format_exc()[-600:]
        took = time.monotonic() - start
        print(f"{'ok  ' if ok else 'FAIL'} {link['id']:22} {took:5.0f}s  {text}", flush=True)
        return ok

    with ThreadPoolExecutor(args.jobs) as pool:
        results = list(pool.map(run, links))
    shutil.rmtree(base, ignore_errors=True)
    print(f"{sum(results)} of {len(results)} work")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
