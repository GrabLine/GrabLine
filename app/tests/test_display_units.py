"""Sizes and speeds read the same on the PC and the phone.

protocol/display/units.json is the shared table: the Android tests load the
same file, so a PC job shows identical text in both apps.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.ui.format import human_bytes
from app.ui.motion import fmt_speed

TABLE = json.loads(
    (Path(__file__).resolve().parents[2] / "protocol" / "display" / "units.json").read_text(
        encoding="utf-8"
    )
)


@pytest.mark.parametrize(("count", "text"), TABLE["sizes"])
def test_size_text_matches_the_shared_table(count: int, text: str) -> None:
    assert human_bytes(count) == text


@pytest.mark.parametrize(("rate", "text"), TABLE["speeds"])
def test_speed_text_matches_the_shared_table(rate: int, text: str) -> None:
    assert fmt_speed(rate) == text
