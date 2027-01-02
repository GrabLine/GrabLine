"""What 1.35.0 changed in the window: the app size, hover colours, naming
devices, the Queue manager's own actions and the frame Windows snaps."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QHBoxLayout, QPushButton, QSpinBox, QWidget

from app.core.manager import DownloadManager
from app.core.settings import Settings
from app.db.database import Database
from app.tests.qt_app import ensure_app
from app.ui import density, design, theme, winframe


@pytest.fixture(autouse=True)
def _comfortable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    ensure_app()
    yield
    design.set_compact(False)


@pytest.fixture
def manager(db: Database) -> Iterator[DownloadManager]:
    settings = Settings(db)
    settings.max_concurrent = 3
    made = DownloadManager(db, settings=settings, max_concurrent=0)
    yield made
    made.shutdown()


# ------------------------------------------------------------------ app size


def test_compact_tightens_layouts_and_comfortable_puts_them_back() -> None:
    root = QWidget()
    lay = QHBoxLayout(root)
    lay.setContentsMargins(20, 16, 20, 16)
    lay.setSpacing(10)
    design.set_compact(True)
    density.fit(root)
    density.fit(root)  # twice must not shrink twice
    assert lay.spacing() < 10 and 0 < lay.contentsMargins().left() < 20
    tight = lay.contentsMargins().left()
    density.fit(root)
    assert lay.contentsMargins().left() == tight
    design.set_compact(False)
    density.fit(root)
    assert lay.spacing() == 10 and lay.contentsMargins().left() == 20


def test_the_whole_window_shrinks_and_returns(manager: DownloadManager) -> None:
    from app.ui.main_window import MainWindow

    theme.apply_theme(ensure_app(), "dark")
    window = MainWindow(manager, manager.settings)
    window.resize(1200, 700)
    window.show()

    def sizes() -> tuple[int, int, int]:
        QApplication.processEvents()
        return (window._sidebar.width(), window._title_bar.height(), window._toolbar.height())

    roomy = sizes()
    manager.settings.ui_density = "compact"
    window._on_settings_applied()
    tight = sizes()
    assert all(small < big for small, big in zip(tight, roomy, strict=True)), (tight, roomy)
    manager.settings.ui_density = "comfortable"
    window._on_settings_applied()
    assert sizes() == roomy
    window.shutdown()


# -------------------------------------------------------------------- hover


def _luminance(colour: str) -> float:
    parts = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(one: str, two: str) -> float:
    high, low = sorted((_luminance(one), _luminance(two)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("palette", [design.DARK, design.LIGHT])
def test_hover_can_be_seen_and_read(palette: design.Palette) -> None:
    for behind in (palette.surface, palette.surface2):
        assert _contrast(palette.row_hover, behind) >= 1.15
    assert _contrast(palette.text, palette.row_hover) >= 4.5
    assert _contrast(palette.text2, palette.row_hover) >= 4.5


# ------------------------------------------------------------ queue manager


def test_no_queues_explains_them_and_makes_the_first(
    manager: DownloadManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    from PySide6.QtWidgets import QInputDialog

    from app.ui.queue_view import QueueView

    monkeypatch.setattr(QInputDialog, "getText", lambda *_a, **_k: ("Night", True))

    view = QueueView(manager)
    view.reload()
    assert view.new_button.isHidden()
    view.empty_button.click()
    assert len(manager.list_queues()) == 1
    assert view._editing == manager.list_queues()[0].id, "its settings open at once"
    assert not view.new_button.isHidden()


def test_the_default_cards_limit_can_be_changed(db: Database) -> None:
    from app.ui.queue_view import QueueView

    settings = Settings(db)
    settings.max_concurrent = 3
    manager = DownloadManager(db, settings=settings)  # no jobs, so nothing starts

    view = QueueView(manager)
    view.reload()
    view._toggle_edit(0)
    spin = view.findChild(QSpinBox)
    assert spin is not None and spin.value() == 3
    spin.setValue(5)
    next(b for b in view.findChildren(QPushButton) if b.text() == "Save").click()
    assert manager.settings.max_concurrent == 5 and manager.max_concurrent == 5
    assert view._editing is None
    manager.shutdown()


def test_show_downloads_narrows_the_list_to_that_queue(
    manager: DownloadManager, tmp_path: Path
) -> None:
    from app.ui.main_window import MainWindow

    queue = manager.create_queue("Night")
    for name, queue_id in (("a.zip", queue.id), ("b.zip", None)):
        manager.db.create_job("https://example.com/" + name, str(tmp_path), name, queue_id=queue_id)
    window = MainWindow(manager, manager.settings)
    window.show()
    window.refresh()

    def shown() -> int:
        return sum(not window.table.isRowHidden(r) for r in range(window.table.rowCount()))

    assert shown() == 2 and window._queue_chip.isHidden()
    window._show_queue(queue.id)
    assert shown() == 1 and window._queue_chip.text().startswith("Queue: Night")
    window._queue_chip.click()
    assert shown() == 2 and window._queue_chip.isHidden()
    window._show_queue(queue.id)
    window._switch_view("queue")
    manager.delete_queue(queue.id)
    window._switch_view("downloads")
    assert shown() == 2, "a deleted queue hides nothing"
    window.shutdown()


# ------------------------------------------------------------------- frame


def test_the_snap_frame_does_nothing_off_windows_desktop() -> None:
    frame = winframe.SnapFrame(QWidget())
    assert not frame.active and not frame.drag()
    frame.attach()
    assert frame.handle(0) is None


def test_a_maximized_title_bar_drags_only_once_the_pointer_moves(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.ui import chrome

    window = QWidget()
    bar = chrome.TitleBar(window)
    bar.resize(600, 38)
    drags: list[bool] = []
    snap = winframe.SnapFrame(window)
    monkeypatch.setattr(snap, "drag", lambda: drags.append(True))
    monkeypatch.setattr(window, "isMaximized", lambda: True)
    restored: list[bool] = []
    monkeypatch.setattr(window, "showNormal", lambda: restored.append(True))
    bar.snap = snap
    left, at = Qt.MouseButton.LeftButton, QPoint(300, 15)
    QTest.mouseClick(bar, left, pos=at)
    QTest.mouseDClick(bar, left, pos=at)
    assert restored == [True] and not drags, "a double-click restores"

    def move(buttons: Qt.MouseButton) -> None:
        to = QPointF(340, 30)
        event = QMouseEvent(
            QEvent.Type.MouseMove,
            to,
            bar.mapToGlobal(to),
            Qt.MouseButton.NoButton,
            buttons,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(bar, event)

    move(Qt.MouseButton.NoButton)
    assert not drags, "no button is down"
    QTest.mousePress(bar, left, pos=at)
    move(left)
    assert drags == [True]


def test_lists_and_menus_use_the_apps_own_font() -> None:
    app = ensure_app()
    theme.apply_theme(app, "dark")
    assert "QAbstractItemView" in app.styleSheet().split("}")[0]


def test_a_link_a_page_led_to_is_checked_as_well(
    manager: DownloadManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.models import JobKind
    from app.core.resolver import Resolution
    from app.ui.main_window import MainWindow

    window = MainWindow(manager, manager.settings)
    manager.settings.safebrowsing_key = "key"
    asked: list[str] = []
    monkeypatch.setattr(window, "_safebrowsing_then", lambda url, _go: asked.append(url))
    file = "https://files.example/a.zip"
    window._on_resolved(Resolution(url=file, kind=JobKind.DIRECT, led_off_site=True), None)
    assert asked == [file]
    assert manager.db.list_jobs() == []
