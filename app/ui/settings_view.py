"""The embedded Settings page: a left nav (search + tab list) and a scrolling
content pane on the right, matching the redesign mockups.

It reuses the existing SettingsDialog for all the field building and the save
logic - the dialog is constructed but never shown; its tab pages are lifted
out and re-hosted here, and Save calls the dialog's ``apply()``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.core.i18n import t
from app.core.settings import Settings
from app.ui import components, density, design, theme
from app.ui.icons import svg_icon
from app.ui.settings_dialog import SettingsDialog


class SettingsView(QWidget):
    def __init__(
        self,
        settings: Settings,
        on_applied: Callable[[], None],
        parent: QWidget | None = None,
        remote_service: Any = None,
        open_devices: Callable[[], None] | None = None,
        link_service: Any = None,
    ) -> None:
        super().__init__(parent)
        self._on_applied = on_applied
        # Build the dialog (never shown) to own the fields + apply() logic.
        self._dialog = SettingsDialog(settings)
        # Import and reset write straight to the store, so the window re-reads it
        # the same way it does after Save.
        self._dialog.settings_reset.connect(on_applied)
        p = theme.current()

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        # ---- left nav -------------------------------------------------------
        nav = QFrame()
        nav.setObjectName("SettingsNav")
        nlay = QVBoxLayout(nav)
        nlay.setContentsMargins(10, 12, 10, 12)
        nlay.setSpacing(8)

        self._search = QLineEdit()
        self._search.setPlaceholderText(t("Search settings…"))
        self._search.addAction(
            svg_icon("search", p.text3), QLineEdit.ActionPosition.LeadingPosition
        )
        self._search.textChanged.connect(self._filter)
        nlay.addWidget(self._search)

        self._list = QListWidget()
        self._list.setObjectName("SettingsList")
        self._list.currentRowChanged.connect(self._on_nav)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        nlay.addWidget(self._list, 1)
        row.addWidget(nav)

        # ---- content --------------------------------------------------------
        content = QWidget()
        clay = QVBoxLayout(content)
        clay.setContentsMargins(0, 0, 0, 0)
        clay.setSpacing(0)

        self._title = components.role_label("", "strong", size=design.FONT["h1"], bold=True)
        self._title.setContentsMargins(24, 18, 24, 8)
        clay.addWidget(self._title)

        self._stack = QStackedWidget()
        # Lift each tab page out of the dialog's QTabWidget into our stack,
        # wrapped in a scroll area so long tabs scroll.
        tabs = self._dialog.tabs
        self._titles: list[str] = []
        pages = [(tabs.tabText(i).replace("&&", "&"), tabs.widget(i)) for i in range(tabs.count())]
        if remote_service is not None:
            from app.ui.phone_page import PhonePage

            # Second, right after General: the Android app tells people to
            # "go to the Phone page", so it must be easy to find.
            pages.insert(
                min(1, len(pages)),
                (
                    t("Phones and PCs"),
                    PhonePage(remote_service, open_devices=open_devices, links=link_service),
                ),
            )
        self._pending_pages: dict[int, QWidget] = {}
        self._pages: list[QWidget] = []
        for title, page in pages:
            if page is None:
                continue
            # Only lay out the selected section. QScrollArea.setWidget polishes
            # and measures its entire widget tree even while hidden.
            index = self._stack.addWidget(QWidget())
            self._pending_pages[index] = page
            self._pages.append(page)
            self._titles.append(title)
            self._list.addItem(QListWidgetItem(title))
        clay.addWidget(self._stack, 1)
        self._nav = nav
        self.fit_nav()

        footer = QFrame()
        footer.setObjectName("SettingsFooter")
        flay = QHBoxLayout(footer)
        flay.setContentsMargins(24, 10, 24, 10)
        flay.addStretch(1)
        self._saved = components.role_label("", "ok", size=design.FONT["small"])
        flay.addWidget(self._saved)
        self._unsaved = components.role_label(
            t("You have unsaved changes"), "muted", size=design.FONT["small"]
        )
        flay.addWidget(self._unsaved)
        self._discard_button = QPushButton(t("Discard"))
        self._discard_button.clicked.connect(self._discard)
        flay.addWidget(self._discard_button)
        save = components.accent_button(t("Save changes"))
        save.clicked.connect(self._save)
        flay.addWidget(save)
        clay.addWidget(footer)

        row.addWidget(content, 1)
        self._list.setCurrentRow(0)

        # A reload touches a hundred fields; look once, after the last of them.
        self._edit_check = QTimer(self)
        self._edit_check.setSingleShot(True)
        self._edit_check.setInterval(0)
        self._edit_check.timeout.connect(self._show_unsaved)
        self._dialog.edited.connect(self._edit_check.start)
        self._show_unsaved()

    def fit_nav(self) -> None:
        """As wide as the longest section name, which depends on the language
        and the app size."""
        self._list.ensurePolished()
        widest = self._list.sizeHintForColumn(0) + 32
        self._nav.setFixedWidth(min(270, max(design.dp(196, 168), widest)))

    def has_unsaved_changes(self) -> bool:
        return self._dialog.has_changes()

    def _show_unsaved(self) -> None:
        unsaved = self.has_unsaved_changes()
        self._unsaved.setVisible(unsaved)
        self._discard_button.setVisible(unsaved)
        if unsaved:
            self._saved.setText("")

    def _discard(self) -> None:
        self._dialog.reload()
        self._show_unsaved()

    def showEvent(self, event: QShowEvent) -> None:
        # Settings also change elsewhere (theme button, tray, queue page).
        # Unsaved edits are kept: leaving the page is not a decision.
        if not event.spontaneous() and not self.has_unsaved_changes():
            self._dialog.reload()
        super().showEvent(event)

    def _ensure_section(self, index: int) -> None:
        page = self._pending_pages.pop(index, None)
        if page is None:
            return
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        holder = QWidget()
        holder.setMinimumWidth(0)
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(24, 8, 24, 20)
        if getattr(page, "fills_height", False):
            layout.addWidget(page, 1)
        else:
            layout.addWidget(page)
            layout.addStretch(1)
        page.show()
        density.fit(holder)
        scroll.setWidget(holder)
        placeholder = self._stack.widget(index)
        assert placeholder is not None
        self._stack.removeWidget(placeholder)
        self._stack.insertWidget(index, scroll)
        placeholder.deleteLater()

    def _on_nav(self, index: int) -> None:
        if 0 <= index < self._stack.count():
            self._ensure_section(index)
            self._stack.setCurrentIndex(index)
            self._title.setText(self._titles[index])
            self._saved.setText("")

    def _filter(self, text: str) -> None:
        """Keep the sections whose name or contents match, and show the first."""
        words = text.casefold().split()
        first: int | None = None
        for i in range(self._list.count()):
            hit = not words or self._matches(self._titles[i], words)
            hit = hit or any(self._matches(words_of, words) for _w, words_of in self._texts(i))
            self._list.item(i).setHidden(not hit)
            if hit and first is None:
                first = i
        if not words or first is None:
            return
        if self._list.item(self._list.currentRow()).isHidden():
            self._list.setCurrentRow(first)
        QTimer.singleShot(0, self, lambda: self._scroll_to(words))

    @staticmethod
    def _matches(text: str, words: list[str]) -> bool:
        folded = text.casefold()
        return all(word in folded for word in words)

    def _texts(self, index: int) -> list[tuple[QWidget, str]]:
        """Everything a section says, with the widget that says it."""
        found: list[tuple[QWidget, str]] = []
        for widget in self._pages[index].findChildren(QWidget):
            if isinstance(widget, QLabel | QAbstractButton):
                found.append((widget, widget.text().replace("&", "")))
            elif isinstance(widget, QGroupBox):
                found.append((widget, widget.title()))
            elif isinstance(widget, QLineEdit | QPlainTextEdit):
                found.append((widget, widget.placeholderText()))
            elif isinstance(widget, QComboBox):
                found.extend((widget, widget.itemText(n)) for n in range(widget.count()))
        return found

    def _scroll_to(self, words: list[str]) -> None:
        index = self._list.currentRow()
        area = self._stack.widget(index)
        if not isinstance(area, QScrollArea) or self._matches(self._titles[index], words):
            return
        for widget, text in self._texts(index):
            if self._matches(text, words):
                area.ensureWidgetVisible(widget, 0, 60)
                return

    def _save(self) -> None:
        if self._dialog.apply():
            self._show_unsaved()
            self._saved.setText(t("Saved"))
            self._on_applied()
