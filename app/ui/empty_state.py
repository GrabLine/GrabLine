"""What an empty downloads list shows: the ways to start a download, each with
the button that does it, instead of a bare table."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.core.i18n import t
from app.ui import components, design, theme
from app.ui.icons import svg_icon

#: Below this height the explanations go and only the names and buttons stay.
_COMPACT_BELOW = 330


class WaysToDownload(QWidget):
    """Three ways to download, over the empty list. Same wording as the phone
    app's empty screen."""

    def __init__(
        self,
        on_add: Callable[[], None],
        on_browser: Callable[[], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("BareContainer")
        self._icons: list[tuple[QLabel, str]] = []
        self._texts: list[QLabel] = []
        outer = QHBoxLayout(self)
        outer.setContentsMargins(24, 12, 24, 12)
        outer.addStretch(1)
        body = QWidget()
        body.setObjectName("BareContainer")
        body.setMaximumWidth(460)
        body.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        outer.addWidget(body, 8)
        outer.addStretch(1)

        col = QVBoxLayout(body)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(14)
        col.addStretch(2)
        col.addWidget(
            components.role_label(
                t("Three ways to download"), "strong", size=design.FONT["h1"], bold=True
            )
        )
        for icon, title, text in (
            ("link", t("Paste"), t("Copy a link anywhere, then press Ctrl+V in this window.")),
            (
                "globe",
                t("Browser"),
                t("Add GrabLine to your browser to get a download button on videos and files."),
            ),
            ("drop", t("Drop"), t("Drag a link or a torrent file onto this window.")),
        ):
            col.addLayout(self._way(icon, title, text))
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.add_button = components.accent_button(t("Add a link"))
        self.add_button.clicked.connect(lambda: on_add())
        self.browser_button = QPushButton(t("Set up your browser"))
        self.browser_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.browser_button.clicked.connect(lambda: on_browser())
        buttons.addWidget(self.add_button)
        buttons.addWidget(self.browser_button)
        buttons.addStretch(1)
        col.addLayout(buttons)
        col.addStretch(3)
        self.retint()

    def _way(self, icon: str, title: str, text: str) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(12)
        mark = QLabel()
        mark.setFixedWidth(20)
        self._icons.append((mark, icon))
        row.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(1)
        words.addWidget(components.role_label(title, "strong"))
        detail = components.role_label(text, "dim")
        detail.setWordWrap(True)
        self._texts.append(detail)
        words.addWidget(detail)
        row.addLayout(words, 1)
        return row

    def fit(self, height: int) -> None:
        for detail in self._texts:
            detail.setVisible(height >= _COMPACT_BELOW)

    def retint(self) -> None:
        color = theme.current().accent_text
        for mark, icon in self._icons:
            mark.setPixmap(svg_icon(icon, color).pixmap(QSize(18, 18)))
