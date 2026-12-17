from __future__ import annotations

from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QComboBox


class NoWheelComboBox(QComboBox):
    """A combo box that the mouse wheel doesn't change, for choices that change annotations."""

    def wheelEvent(self, event: QWheelEvent) -> None:
        event.ignore()
