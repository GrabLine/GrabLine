"""Regressions for the core half of the 1.33.2 audit: commands, archives, names,
single instance, settings export and the browser helper."""

from __future__ import annotations

import io
import json
import os
import socket
import subprocess
import sys
import threading
import zipfile
from pathlib import Path

import pytest

from app.core import archive, connectivity, friendly, instance, launcher, naming, scripts
from app.core import settings as settings_module
from app.core.errors import DownloadError
from app.core.settings import Settings, importable, sanitized_export
from app.db.database import Database
from app.native_host import host
from app.native_host.protocol import read_message, write_message

# ------------------------------------------------------------------ command


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        (r"C:\Tools\scan.exe --quiet", [r"C:\Tools\scan.exe", "--quiet"]),
        (r'"C:\My Tools\scan.exe" "a b"', [r"C:\My Tools\scan.exe", "a b"]),
        (r"\\nas\tools\scan.exe", [r"\\nas\tools\scan.exe"]),
    ],
)
def test_windows_paths_survive_in_the_run_command(command: str, expected: list[str]):
    assert scripts.split_command(command, windows=True) == expected


def test_an_unquoted_program_path_with_spaces_is_one_argument(tmp_path: Path):
    program = tmp_path / "my scan.exe"
    program.write_bytes(b"")
    assert scripts.split_command(str(program), windows=True) == [str(program)]


@pytest.mark.skipif(sys.platform != "win32", reason="batch files")
def test_a_batch_command_gets_a_file_name_with_an_ampersand_whole(tmp_path: Path):
    from app.tests.conftest import wait_for

    out = tmp_path / "out.txt"
    batch = tmp_path / "note it.bat"
    batch.write_text(f'@echo off\r\n> "{out}" echo %1\r\n', encoding="ascii")
    assert scripts.run_script(f'"{batch}"', str(tmp_path / "a & b.zip"))
    wait_for(lambda: out.exists() and out.read_text().strip() != "", timeout=20)
    assert out.read_text().strip() == f'"{tmp_path / "a & b.zip"}"'


# ----------------------------------------------------------------- archives


@pytest.mark.skipif(sys.platform != "win32", reason="Windows install folders")
def test_seven_zip_is_found_in_its_install_folder(tmp_path: Path, monkeypatch):
    import winreg

    def no_registry(*_a: object, **_k: object):
        raise OSError

    monkeypatch.setattr(winreg, "OpenKey", no_registry)
    monkeypatch.setattr("shutil.which", lambda _n: None)
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    monkeypatch.setenv("ProgramW6432", str(tmp_path))
    tool = tmp_path / "7-Zip" / "7z.exe"
    tool.parent.mkdir()
    tool.write_bytes(b"")
    assert archive._external_tool(tmp_path / "a.7z") == str(tool)


def test_an_unpacker_that_takes_too_long_is_a_normal_error(monkeypatch):
    def slow(*_a: object, **_k: object):
        raise subprocess.TimeoutExpired("7z", 1)

    monkeypatch.setattr(subprocess, "run", slow)
    with pytest.raises(DownloadError):
        archive._run_tool(["7z", "x"])


def test_a_failed_extraction_leaves_no_empty_folder(tmp_path: Path):
    with zipfile.ZipFile(tmp_path / "pack.zip", "w") as handle:
        handle.writestr("../outside.txt", b"a")
    with pytest.raises(DownloadError):
        archive.extract(tmp_path / "pack.zip")
    assert [p.name for p in tmp_path.iterdir()] == ["pack.zip"]


# -------------------------------------------------------------------- names


@pytest.mark.parametrize("letter", ["\u6f22", "\u0628", "\U0001f600", "x"])
def test_long_names_fit_every_file_system(letter: str):
    name = naming.sanitize_filename(letter * 240 + ".mp4")
    assert len(name.encode("utf-8")) <= 255 - len(".part.json")
    assert name.endswith(".mp4")
    name.encode("utf-8").decode("utf-8")  # never cut inside a character


# ----------------------------------------------------------------- instance


def test_only_one_of_two_launches_gets_the_marker(tmp_path: Path):
    """The second process must be told no, however close together they start."""
    path = tmp_path / "grabline.pid"
    code = (
        "import sys; from pathlib import Path; from app.core import instance; "
        "print(instance.write_pid(Path(sys.argv[1])), flush=True); sys.stdin.read()"
    )
    children = [
        subprocess.Popen(
            [sys.executable, "-c", code, str(path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            cwd=Path(__file__).parents[2],
        )
        for _ in range(3)
    ]
    try:
        answers = [child.stdout.readline().strip() for child in children if child.stdout]
    finally:
        for child in children:
            child.communicate("")
    assert sorted(answers) == ["False", "False", "True"]


def test_a_launch_waits_for_the_copy_that_is_closing(tmp_path: Path, monkeypatch):
    path = tmp_path / "grabline.pid"
    running = [True, True, False]
    monkeypatch.setattr(instance, "app_is_running", lambda _p=None: running.pop(0))
    assert instance.wait_until_closed(path, timeout=5)
    monkeypatch.setattr(instance, "app_is_running", lambda _p=None: True)
    assert not instance.wait_until_closed(path, timeout=0.2)


# ------------------------------------------------------------- connectivity


def test_one_answering_address_means_online(monkeypatch):
    with socket.create_server(("127.0.0.1", 0)) as server:
        monkeypatch.setattr(connectivity, "_PROBES", (("127.0.0.1", 1), server.getsockname()[:2]))
        assert connectivity.is_online(timeout=2)
    monkeypatch.setattr(connectivity, "_PROBES", (("127.0.0.1", 1),))
    assert not connectivity.is_online(timeout=0.5)


def test_a_company_proxy_that_answers_means_online(monkeypatch):
    monkeypatch.setattr(connectivity, "_PROBES", (("127.0.0.1", 1),))
    with socket.create_server(("127.0.0.1", 0)) as server:
        proxy = f"http://127.0.0.1:{server.getsockname()[1]}"
        assert connectivity.is_online(timeout=2, proxy=proxy)


# ----------------------------------------------------------- friendly errors


@pytest.mark.parametrize(
    ("error", "start"),
    [
        ("server responded with HTTP 403", "The server refused access"),
        ("server responded with HTTP 404", "The file is no longer"),
        ("not enough free disk space: need 1073741824 more bytes", "Not enough free space"),
        (
            "the HTTPS certificate for nas has changed since you chose to trust it",
            "This server's certificate changed",
        ),
        ("a new kind of problem", "a new kind of problem"),
        (None, ""),
    ],
)
def test_errors_are_explained_in_plain_words(error: str | None, start: str):
    assert friendly.describe(error).startswith(start)
    assert bool(friendly.describe(error)) == bool(start)


# ---------------------------------------------------------- settings export


def test_an_export_holds_no_secrets(db: Database):
    settings = Settings(db)
    settings.archive_passwords = ["hunter2"]
    settings.virustotal_key = "vt-key"
    settings.proxy = "http://me:pw-secret@proxy.test:8080"
    settings.connections = 5
    db.set_setting("remote_folder_secret", "aabbcc")
    db.set_setting("cloud_accounts", '[{"host": "nas.private"}]')
    settings.remember_certificate("nas.private", "SHA256:x")
    text = json.dumps(sanitized_export(db.all_settings()))
    for secret in ("hunter2", "vt-key", "pw-secret", "aabbcc", "nas.private"):
        assert secret not in text
    assert json.loads(text)["connections"] == "5"


def test_an_import_takes_preferences_only(db: Database):
    payload: dict[object, object] = {
        "connections": "7",
        "remote_listener_on": "1",
        "remote_loopback_test": "1",
        "trusted_certificates": '{"bank.test": "SHA256:evil"}',
        "setup_seen": "1",
        "script_on_complete": "evil.exe",
        "ffmpeg_path": "evil.exe",
        "insecure_ssl": "1",
        "scan_downloads": "0",
        "enforce_https": "1",
        "something_new": "x",
        "theme": 3,
        "proxy": "http://proxy.test:8080",
    }
    assert importable(payload, None) == {
        "connections": "7",
        "enforce_https": "1",  # adding protection is fine, taking it away is not
        "proxy": "http://proxy.test:8080",
    }
    # The export blanked the login; it must not replace the proxy that has it.
    assert "proxy" not in importable(payload, "http://me:pw@proxy.test:8080")


def test_every_new_setting_is_exported_without_a_list():
    keys = settings_module.portable_keys()
    assert {"theme", "connections", "download_dir", "shortcut_overrides"} <= keys
    assert not keys & set(settings_module._SECRETS)


def test_database_upkeep_runs_beside_the_app(db: Database):
    """On its own connection: a held lock (the window polling) cannot stall it."""
    results: list[object] = []

    def work() -> None:
        results.append(db.integrity_check())
        db.vacuum()
        results.append("compacted")

    with db._lock:
        worker = threading.Thread(target=work)
        worker.start()
        worker.join(20)
        assert not worker.is_alive()
    assert results == ["ok", "compacted"]


# ----------------------------------------------------------- browser helper


def _ask(db: Database, message: dict[str, object]) -> dict[str, object]:
    stdin, stdout = io.BytesIO(), io.BytesIO()
    write_message(stdin, message)
    stdin.seek(0)
    host.serve(stdin, stdout, db)
    stdout.seek(0)
    reply = read_message(stdout)
    assert reply is not None
    return reply


def test_open_grabline_starts_a_closed_app(db: Database, monkeypatch):
    started: list[int] = []

    def start() -> bool:
        started.append(1)
        return True

    monkeypatch.setattr(launcher, "start_app", start)
    monkeypatch.setattr(instance, "app_is_running", lambda: False)
    assert _ask(db, {"type": "focus"})["starting"] is True
    assert started == [1]
    # The shared handler is what paired phones reach: it must never launch.
    host.handle_message(db, {"type": "focus"})
    assert started == [1]
    monkeypatch.setattr(instance, "app_is_running", lambda: True)
    assert "starting" not in _ask(db, {"type": "focus"})
    assert started == [1]


def test_the_browser_helper_starts_the_program_beside_it(tmp_path: Path, monkeypatch):
    calls: list[list[str]] = []
    helper = tmp_path / f"grabline-host{'.exe' if os.name == 'nt' else ''}"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(helper))
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **_k: calls.append(cmd))
    assert launcher.start_app()
    assert calls == [[str(helper).replace("grabline-host", "grabline")]]

    def refuse(*_a: object, **_k: object):
        raise OSError

    monkeypatch.setattr(subprocess, "Popen", refuse)
    assert not launcher.start_app()
