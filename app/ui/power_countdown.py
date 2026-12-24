"""The last chance to stop "when the queue empties, shut down"."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from app.core.i18n import N_, t
from app.ui import chrome, components, design

_SECONDS = 60

_TITLES = {
    "sleep": N_("The computer will go to sleep"),
    "hibernate": N_("The computer will hibernate"),
    "shutdown": N_("The computer will shut down"),
}


class PowerCountdown(chrome.Dialog):
    """Accepts itself after a minute; Cancel (or Esc, or closing it) stops."""

    def __init__(self, action: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("GrabLine")
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self._left = _SECONDS
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(
            components.role_label(t(_TITLES[action]), "strong", size=design.FONT["h1"], bold=True)
        )
        self._text = components.role_label("", "muted")
        self._text.setMinimumWidth(340)
        layout.addWidget(self._text)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        now = QPushButton(t("Do it now"))
        now.setAutoDefault(False)
        now.clicked.connect(self.accept)
        cancel = components.accent_button(t("Cancel"))
        cancel.setDefault(True)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(now)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._show_left()

    def start(self) -> None:
        self._timer.start()
        self.show()
        self.raise_()
        self.activateWindow()

    def _tick(self) -> None:
        self._left -= 1
        if self._left <= 0:
            self.accept()
        else:
            self._show_left()

    def _show_left(self) -> None:
        self._text.setText(
            t("Every download is finished. {seconds} seconds left.", seconds=self._left)
        )

    def done(self, result: int) -> None:
        self._timer.stop()
        super().done(result)
