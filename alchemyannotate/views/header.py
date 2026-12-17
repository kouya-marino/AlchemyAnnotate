from __future__ import annotations

from PySide6.QtWidgets import QLabel


def make_header(label: QLabel) -> None:
    """Style a panel title. Without a style sheet, so it follows the light and dark theme."""
    font = label.font()
    font.setBold(True)
    label.setFont(font)
    label.setContentsMargins(4, 4, 4, 4)
