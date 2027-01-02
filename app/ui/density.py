"""App size: Settings, Appearance, "Compact".

The stylesheet and ``design.dp`` make the controls themselves smaller. This
tightens the empty space between them: every layout keeps its designed margins
as a property, so switching back restores them exactly. In the comfortable
size nothing is ever touched.
"""

from __future__ import annotations

from PySide6.QtWidgets import QBoxLayout, QFormLayout, QGridLayout, QLayout, QWidget

from app.ui import design

_ROOMY = "roomySpacing"


def _tight(value: int) -> int:
    """Two thirds of the designed space; hairlines and -1 (unset) stay."""
    return value if value < 3 else max(2, round(value * 0.65))


def _read(layout: QLayout) -> list[int]:
    m = layout.contentsMargins()
    if isinstance(layout, QFormLayout | QGridLayout):
        gaps = [layout.horizontalSpacing(), layout.verticalSpacing()]
    else:
        gaps = [layout.spacing(), layout.spacing()]
    return [m.left(), m.top(), m.right(), m.bottom(), *gaps]


def _write(layout: QLayout, values: list[int]) -> None:
    left, top, right, bottom, across, down = values
    layout.setContentsMargins(left, top, right, bottom)
    if isinstance(layout, QFormLayout | QGridLayout):
        layout.setHorizontalSpacing(across)
        layout.setVerticalSpacing(down)
    else:
        layout.setSpacing(across)


def fit(root: QWidget) -> None:
    """Give everything inside ``root`` the space of the current app size. Call
    it after building a page and again when the size changes."""
    compact = design.is_compact()
    for layout in root.findChildren(QLayout):
        if not isinstance(layout, QBoxLayout | QFormLayout | QGridLayout):
            continue
        roomy = layout.property(_ROOMY)
        if roomy is None:
            if not compact:
                continue
            roomy = _read(layout)
            layout.setProperty(_ROOMY, roomy)
        designed = [int(v) for v in roomy]
        _write(layout, [_tight(v) for v in designed] if compact else designed)
