"""Regressions for the interface half of the 1.33.2 audit: the list, the details
panel, the tray, "when the queue empties", and Settings."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Iterator
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QMenu, QMessageBox, QPushButton

from app.core import i18n
from app.core.manager import DownloadManager
from app.core.models import AUTO_QUEUE, Job, JobStatus
from app.core.settings import Settings
from app.db.database import Database
from app.tests.qt_app import ensure_app
from app.ui import components, design, theme
from app.ui.main_window import _COL_NAME, _COL_SIZE, _COL_SPEED, MainWindow
from app.ui.power_countdown import PowerCountdown
from app.ui.settings_view import SettingsView
from app.ui.tray import GrabLineTray


@pytest.fixture
def window(db: Database, tmp_path: Path) -> Iterator[MainWindow]:
    ensure_app()
    settings = Settings(db)
    settings.download_dir = tmp_path
    manager = DownloadManager(db, settings=settings, max_concurrent=0)
    made = MainWindow(manager, settings)
    made._timer.stop()  # polled by hand, so each test sees every step
    made.show()
    try:
        yield made
    finally:
        made.shutdown()
        manager.shutdown()


def _job(
    window: MainWindow,
    name: str,
    status: JobStatus = JobStatus.PAUSED,
    *,
    size: int = 1000,
    done: int = 0,
    error: str | None = None,
) -> Job:
    db = window.manager.db
    job = db.create_job(f"https://x.test/{name}", str(window.settings.download_dir), name)
    db.update_job_total(job.id, size)
    db.update_job_downloaded(job.id, done)
    db.set_job_status(job.id, status, error=error)
    return job


def _names(window: MainWindow) -> list[str]:
    window.refresh()
    views = [window._view_for_row(row) for row in range(window.table.rowCount())]
    return [view.display_name for view in views if view is not None]


def _answer(monkeypatch: pytest.MonkeyPatch, role: QMessageBox.ButtonRole) -> list[str]:
    """Click the button with ``role`` on every message box; returns their texts."""
    asked: list[str] = []

    class Box(QMessageBox):
        def exec(self) -> int:
            asked.append(self.text())
            next(b for b in self.buttons() if self.buttonRole(b) is role).click()
            return 0

    monkeypatch.setattr("app.ui.main_window.QMessageBox", Box)
    return asked


# --------------------------------------------------------------- the list


def test_headers_sort_the_list_and_a_third_click_restores_it(window: MainWindow):
    for name, size in (("part 10", 5), ("Part 2", 30), ("alpha", 20)):
        _job(window, name, size=size)
    natural = _names(window)
    header = window.table.horizontalHeader()
    header.sectionClicked.emit(_COL_NAME)
    assert _names(window) == ["alpha", "Part 2", "part 10"]
    header.sectionClicked.emit(_COL_SIZE)
    assert _names(window) == ["part 10", "alpha", "Part 2"]
    header.sectionClicked.emit(_COL_SIZE)
    assert _names(window) == ["Part 2", "alpha", "part 10"]
    header.sectionClicked.emit(_COL_SIZE)
    assert _names(window) == natural
    header.sectionClicked.emit(_COL_SPEED)  # would never hold still
    assert _names(window) == natural


def test_double_click_opens_a_finished_file_only(window: MainWindow, monkeypatch):
    opened: list[str] = []
    monkeypatch.setattr(window, "_open_view_file", lambda v: opened.append(v.display_name))
    _job(window, "done.bin", JobStatus.COMPLETED)
    _job(window, "half.bin", JobStatus.PAUSED)
    for row in range(len(_names(window))):
        window.table.cellDoubleClicked.emit(row, _COL_NAME)
    assert opened == ["done.bin"]


def test_right_click_inside_a_selection_acts_on_all_of_it(window: MainWindow, monkeypatch):
    jobs = [_job(window, f"{n}.bin", JobStatus.QUEUED) for n in range(3)]
    window.refresh()
    window.table.selectAll()
    seen: list[str] = []

    class Menu(QMenu):
        def exec(self, *_a: object) -> Any:
            seen.extend(action.text() for action in self.actions())
            return next(a for a in self.actions() if a.text() == "Pause")

    monkeypatch.setattr("app.ui.main_window.QMenu", Menu)
    window._show_row_menu(QPoint(20, 5))
    assert "3 downloads selected" in seen
    stored = [window.manager.db.get_job(job.id) for job in jobs]
    assert all(job is not None and job.status is JobStatus.PAUSED for job in stored)
    assert len(window._selected_ids) == 3


def test_unfinished_data_is_only_thrown_away_after_asking(window: MainWindow, monkeypatch):
    half = _job(window, "half.bin", done=700)
    _job(window, "done.bin", JobStatus.COMPLETED, done=1000)
    _job(window, "waiting.bin", JobStatus.QUEUED)
    window.refresh()
    asked = _answer(monkeypatch, QMessageBox.ButtonRole.RejectRole)
    assert window._remove_jobs([half.id]) is False
    assert "half.bin" in asked[0]
    assert window.manager.db.get_job(half.id) is not None

    others = [v.id for v in window._last_views.values() if v.id != half.id]
    assert window._remove_jobs(others) is True  # nothing to lose: no question
    assert len(asked) == 1

    _answer(monkeypatch, QMessageBox.ButtonRole.DestructiveRole)
    assert window._remove_jobs([half.id]) is True
    assert window.manager.db.get_job(half.id) is None


# ------------------------------------------------------- the details panel


def test_the_panel_offers_the_next_step_and_plain_words(window: MainWindow):
    job = _job(window, "a.bin", JobStatus.FAILED, error="server responded with HTTP 403")
    window.refresh()
    view = window._last_views[job.id]
    drawer = window._drawer
    drawer.show_view(view, 0.0)
    assert not drawer._resume_btn.isHidden()
    assert drawer._resume_btn.text() == "Retry"
    assert drawer._ov_error.text().startswith("The server refused access")
    assert "HTTP 403" in drawer._ov_error.toolTip()
    drawer._resume_btn.click()
    stored = window.manager.db.get_job(job.id)
    assert stored is not None and stored.status is JobStatus.QUEUED


# ----------------------------------------------------------- the window


def test_the_window_opens_where_it_was_closed(window: MainWindow):
    window.resize(800, 560)  # the test screen is 800 x 600
    window._save_geometry()
    again = MainWindow(window.manager, window.settings)
    try:
        assert (again.width(), again.height()) == (800, 560)
    finally:
        again.shutdown()


@pytest.fixture
def themed() -> Iterator[None]:
    """The app's real font: Qt's offscreen fallback is twice as wide."""
    app = ensure_app()
    font, sheet = app.font(), app.styleSheet()
    theme.apply_theme(app, "light")
    yield
    app.setFont(font)
    app.setStyleSheet(sheet)


def test_the_window_fits_a_small_laptop(themed: None, window: MainWindow):
    assert window.minimumWidth() <= 910
    assert window.minimumHeight() <= 470
    window.resize(window.minimumSize())
    window.show()
    ensure_app().processEvents()
    assert window.width() == window.minimumWidth()  # no child forces it wider
    buttons = [b for b in window._toolbar.findChildren(QPushButton) if b.isVisible()]
    edges = sorted((b.mapTo(window._toolbar, QPoint(0, 0)).x(), b.width()) for b in buttons)
    for (x, width), (following, _w) in pairwise(edges):
        assert x + width <= following


def test_the_toolbar_names_its_buttons_when_there_is_room(themed: None, window: MainWindow):
    window.show()
    window.resize(1900, 700)
    ensure_app().processEvents()
    assert all(button.text().strip() for button, _label in window._toolbar_labels)
    window.resize(window.minimumSize())
    ensure_app().processEvents()
    assert any(not button.text().strip() for button, _label in window._toolbar_labels)


def test_the_sidebar_names_its_pages_when_there_is_room(themed: None, window: MainWindow):
    window.show()
    window.resize(1200, 700)
    ensure_app().processEvents()
    assert all(button.text().strip() for button in window._nav.values())
    window.resize(window.minimumSize())
    ensure_app().processEvents()
    assert not any(button.text().strip() for button in window._nav.values())
    assert all(button.toolTip() for button in window._nav.values())


def test_an_empty_list_offers_ways_to_download(window: MainWindow, db: Database, tmp_path: Path):
    window.show()
    window.refresh()
    assert not window._ways.isHidden() and window._no_match.isHidden()
    db.create_job("https://example.invalid/a.iso", str(tmp_path), "a.iso")
    window.refresh()
    assert window._ways.isHidden() and window._no_match.isHidden()
    window.search_box.setText("nothing like this")
    assert not window._no_match.isHidden()
    window.search_box.clear()
    assert window._no_match.isHidden()


def test_a_label_really_gets_the_size_it_asks_for(themed: None):
    """The stylesheet's global font size used to override every heading."""
    heading = components.role_label("Heading", "strong", size=design.FONT["h1"])
    heading.ensurePolished()
    assert heading.font().pointSize() == design.FONT["h1"]


def test_a_tray_click_brings_back_a_minimized_window(window: MainWindow):
    window.showMinimized()
    tray = GrabLineTray(window)
    tray._toggle_window()
    assert window.isVisible() and not window.isMinimized()
    tray._toggle_window()
    assert not window.isVisible()


# ------------------------------------------------- when the queue empties


def _drains(window: MainWindow) -> list[int]:
    seen: list[int] = []
    window.queue_drained.connect(seen.append)
    return seen


def test_the_queue_is_empty_only_when_downloads_are_done(window: MainWindow):
    db = window.manager.db
    drains = _drains(window)
    for stop in (JobStatus.PAUSED, JobStatus.CANCELLED):
        job = _job(window, "a.bin", JobStatus.QUEUED)
        window.refresh()
        db.set_job_status(job.id, stop)
        window.refresh()
        assert drains == []  # stopped, not finished: never shut the PC down
    one, two = (_job(window, n, JobStatus.QUEUED) for n in ("b.bin", "c.bin"))
    window.refresh()
    db.set_job_status(one.id, JobStatus.FAILED, error="x")
    window.refresh()
    assert drains == []
    db.set_job_status(two.id, JobStatus.COMPLETED)
    window.refresh()
    assert drains == [1]


def test_removing_the_last_download_is_not_finishing(window: MainWindow):
    drains = _drains(window)
    job = _job(window, "a.bin", JobStatus.QUEUED)
    window.refresh()
    window._remove_jobs([job.id])
    window.refresh()
    assert drains == []


def test_a_failure_that_will_be_retried_is_not_announced(window: MainWindow):
    drains, failed = _drains(window), []
    window.job_failed.connect(lambda name, _error: failed.append(name))
    job = _job(window, "a.bin", JobStatus.QUEUED)
    window.refresh()
    window.manager._retry_at[job.id] = time.monotonic() + 60
    window.manager.db.set_job_status(job.id, JobStatus.FAILED, error="timed out")
    window.refresh()
    assert (drains, failed) == ([], [])
    del window.manager._retry_at[job.id]  # out of attempts
    window.refresh()
    assert (drains, failed) == ([1], ["a.bin"])


def test_the_power_countdown_can_be_stopped(window: MainWindow):
    ran: list[int] = []
    window.start_power_countdown("shutdown", lambda: ran.append(1))
    dialog = window._power_countdown
    assert dialog is not None and not dialog.isModal()
    dialog.reject()
    assert (ran, window._power_countdown) == ([], None)

    window.start_power_countdown("sleep", lambda: ran.append(1))
    _job(window, "new.bin", JobStatus.QUEUED)  # new work: stay awake
    window.refresh()
    assert (ran, window._power_countdown) == ([], None)


def test_the_power_countdown_runs_out(window: MainWindow):
    ran: list[int] = []
    window.start_power_countdown("hibernate", lambda: ran.append(1))
    dialog = window._power_countdown
    assert dialog is not None
    for _ in range(59):
        dialog._tick()
    assert ran == []
    dialog._tick()
    assert ran == [1]


# ------------------------------------------------------------- phone links


def test_phone_links_do_not_wait_for_an_open_dialog(window: MainWindow, monkeypatch):
    added: list[str] = []
    monkeypatch.setattr(window, "_add_from_phone", lambda h: added.append(h.url))
    window._in_handoff = True  # a browser dialog is open on the PC
    window.manager.db.add_handoff("https://x.test/a.zip", source="phone")
    window.manager.db.add_handoff("https://x.test/b.zip", source="extension")
    window._poll_handoffs()
    assert added == ["https://x.test/a.zip"]
    left = window.manager.db.claim_handoffs()
    assert [h.url for h in left] == ["https://x.test/b.zip"]


# ---------------------------------------------------------------- settings


@pytest.fixture
def view(db: Database) -> Iterator[SettingsView]:
    ensure_app()
    made = SettingsView(Settings(db), lambda: None)
    yield made
    made.deleteLater()


def test_saving_does_not_put_back_a_setting_changed_elsewhere(db: Database, view: SettingsView):
    settings = Settings(db)
    settings.theme = "dark"  # the theme button, while the page is open
    view._dialog.connections_spin.setValue(3)
    view._save()
    assert (settings.theme, settings.connections) == ("dark", 3)


def test_the_page_shows_current_values_each_time(db: Database, view: SettingsView):
    settings = Settings(db)
    settings.speed_limit_kbps = 512
    queue = db.create_queue("Night")
    view.show()
    assert view._dialog.speed_spin.value() == 512
    assert view._dialog.default_queue_combo.findData(queue.id) > 0


def test_unsaved_edits_are_kept_shown_and_can_be_dropped(view: SettingsView):
    app = ensure_app()
    view.show()
    app.processEvents()
    assert view._unsaved.isHidden() and view._discard_button.isHidden()
    before = view._dialog.retry_spin.value()
    view._dialog.retry_spin.setValue(before + 1)
    app.processEvents()
    assert not view._unsaved.isHidden()
    view.hide()
    view.show()
    assert view._dialog.retry_spin.value() == before + 1
    view._discard_button.click()
    app.processEvents()
    assert view._dialog.retry_spin.value() == before
    assert view._unsaved.isHidden()


@pytest.mark.parametrize("words", ["proxy", "speed limit", "Theme:", "bitrate"])
def test_search_finds_a_setting_inside_a_section(view: SettingsView, words: str):
    view.show()
    view._search.setText(words)
    shown = [i for i in range(view._list.count()) if not view._list.item(i).isHidden()]
    assert 0 < len(shown) < view._list.count()
    assert view._list.currentRow() in shown
    view._search.setText("")
    assert not any(view._list.item(i).isHidden() for i in range(view._list.count()))


def test_database_check_does_not_hold_up_the_window(view: SettingsView, db, monkeypatch):
    from app.tests.conftest import wait_for

    app = ensure_app()
    gate, shown = threading.Event(), []
    monkeypatch.setattr(db, "integrity_check", lambda: gate.wait(20) and "ok")
    monkeypatch.setattr(QMessageBox, "information", lambda *a: shown.append(a[2]))
    view._dialog._check_db()  # returns while the check is still running
    assert shown == [] and not view._dialog._db_buttons[0].isEnabled()
    gate.set()
    wait_for(lambda: (app.processEvents(), bool(shown))[1], timeout=20)
    assert view._dialog._db_buttons[0].isEnabled()


# --------------------------------------------------------- the add dialog


def test_the_add_dialog_respects_sorting_and_offers_automatic(tmp_path: Path):
    from app.ui.add_download_dialog import AddDownloadDialog

    ensure_app()
    common: dict[str, Any] = {
        "suggested_name": "a.mp4",
        "category": "Video",
        "download_dir": str(tmp_path),
    }
    plain = AddDownloadDialog("https://x.test/a.mp4", sort_into_folders=False, **common)
    sorted_ = AddDownloadDialog(
        "https://x.test/a.mp4", queues=[(AUTO_QUEUE, "Automatic"), (None, "Default")], **common
    )
    assert plain._directory.text() == str(tmp_path)
    assert Path(sorted_._directory.text()) == tmp_path / "Video"
    assert sorted_.chosen_queue() == AUTO_QUEUE


# ------------------------------------------------------------------- looks


def _contrast(one: str, two: str) -> float:
    def light(color: str) -> float:
        parts = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    high, low = sorted((light(one), light(two)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("palette", [design.LIGHT, design.DARK], ids=["light", "dark"])
def test_small_text_is_readable_on_every_surface(palette: design.Palette):
    texts = (palette.text2, palette.text3, palette.ok, palette.st_paused, palette.st_done)
    for back in (palette.bg, palette.surface, palette.surface2, palette.sidebar, palette.row_alt):
        for text in texts:
            assert _contrast(text, back) >= 4.5, (text, back)


def test_german_captions_have_room(db: Database, monkeypatch):
    ensure_app()
    settings = Settings(db)
    manager = DownloadManager(db, settings=settings, max_concurrent=0)
    before = i18n.current_language()
    i18n.set_language("de")
    try:
        window = MainWindow(manager, settings)
        try:
            window.resize(1300, 700)  # wide enough for every column
            window.show()
            ensure_app().processEvents()
            header = window.table.horizontalHeader()
            for column in (_COL_SIZE, _COL_SPEED):
                assert header.sectionSize(column) >= window._header_width(column)
            add = window._add_button
            assert add.width() >= add.sizeHint().width()
        finally:
            window.shutdown()
    finally:
        i18n.set_language(before)
        manager.shutdown()


def test_the_countdown_is_on_top_of_other_programs():
    ensure_app()
    dialog = PowerCountdown("shutdown")
    assert dialog.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    dialog.deleteLater()


def test_the_panel_shows_the_whole_name_in_the_smallest_window(themed: None, window: MainWindow):
    job = _job(window, "a long name " * 7 + ".bin", JobStatus.FAILED, error="HTTP 403")
    window.resize(window.minimumSize())
    window.refresh()
    window.table.selectRow(0)
    window._drawer.show_view(window._last_views[job.id], 0.0)
    for _ in range(3):
        ensure_app().processEvents()
    name = window._drawer._name
    assert name.height() >= name.heightForWidth(name.width())
