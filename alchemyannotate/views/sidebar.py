from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from alchemyannotate.models.annotation import ImageAnnotation
from alchemyannotate.utils.constants import ReviewStatus
from alchemyannotate.views.header import make_header


def _dot_icon(color: str, size: int = 12, tick: bool = False) -> QIcon:
    """Create a small colored dot icon, optionally with a tick."""
    pm = QPixmap(size, size)
    pm.fill(QColor(color))
    if tick:
        p = QPainter(pm)
        p.setPen(QPen(QColor("white"), 2))
        p.drawLine(2, 6, 5, 9)
        p.drawLine(5, 9, 10, 3)
        p.end()
    return QIcon(pm)


_STATUS_TEXT = {
    ReviewStatus.TODO: "To do",
    ReviewStatus.DRAFT: "Draft, not approved yet",
    ReviewStatus.HAS_BOXES: "Has annotations",
    ReviewStatus.CLEAN: "Checked and clean",
}

_icons: dict[ReviewStatus, QIcon] = {}


def _get_icon(status: ReviewStatus) -> QIcon:
    if not _icons:
        _icons[ReviewStatus.TODO] = _dot_icon("#9e9e9e")
        _icons[ReviewStatus.DRAFT] = _dot_icon("#fb8c00")
        _icons[ReviewStatus.HAS_BOXES] = _dot_icon("#4caf50")
        _icons[ReviewStatus.CLEAN] = _dot_icon("#1e88e5", tick=True)
    return _icons[status]


_STATUS_FILTERS: list[tuple[str, tuple[ReviewStatus, ...]]] = [
    ("All photos", ()),
    ("Needs checking", (ReviewStatus.TODO, ReviewStatus.DRAFT)),
    ("To do", (ReviewStatus.TODO,)),
    ("Draft", (ReviewStatus.DRAFT,)),
    ("Has annotations", (ReviewStatus.HAS_BOXES,)),
    ("Checked and clean", (ReviewStatus.CLEAN,)),
]


@dataclass(frozen=True)
class PhotoFilter:
    statuses: tuple[ReviewStatus, ...] = ()  # empty: any
    class_name: str = ""                     # empty: any
    confidence_below: float | None = None

    @property
    def active(self) -> bool:
        return self != PhotoFilter()

    def matches(self, ann: ImageAnnotation | None) -> bool:
        status = ann.status if ann else ReviewStatus.TODO
        if self.statuses and status not in self.statuses:
            return False
        if not self.class_name and self.confidence_below is None:
            return True
        # One annotation has to meet both conditions
        return ann is not None and any(
            (not self.class_name or box.class_name == self.class_name)
            and (
                self.confidence_below is None
                or (box.confidence is not None and box.confidence < self.confidence_below)
            )
            for box in ann.objects
        )


class ImageSidebar(QWidget):
    """Sidebar listing all images in the folder with their review status."""

    image_selected = Signal(str)  # emits filename
    filter_changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._header = QLabel("Images")
        make_header(self._header)
        layout.addWidget(self._header)

        self._status_filter = QComboBox()
        for text, statuses in _STATUS_FILTERS:
            self._status_filter.addItem(text, statuses)
        self._status_filter.setToolTip("Show only photos with this status")
        layout.addWidget(self._status_filter)

        self._class_filter = QComboBox()
        self._class_filter.addItem("Any class", "")
        self._class_filter.setToolTip("Show only photos with an annotation of this class")
        layout.addWidget(self._class_filter)

        confidence_row = QHBoxLayout()
        self._confidence_check = QCheckBox("Confidence below")
        self._confidence_check.setToolTip("Show only photos with a low-confidence annotation")
        confidence_row.addWidget(self._confidence_check)
        self._confidence_spin = QDoubleSpinBox()
        self._confidence_spin.setRange(0.01, 1.0)
        self._confidence_spin.setSingleStep(0.05)
        self._confidence_spin.setValue(0.5)
        self._confidence_spin.setEnabled(False)
        confidence_row.addWidget(self._confidence_spin)
        layout.addLayout(confidence_row)

        self._status_filter.currentIndexChanged.connect(lambda _: self.filter_changed.emit())
        self._class_filter.currentIndexChanged.connect(lambda _: self.filter_changed.emit())
        self._confidence_check.toggled.connect(self._confidence_spin.setEnabled)
        self._confidence_check.toggled.connect(lambda _: self.filter_changed.emit())
        self._confidence_spin.valueChanged.connect(lambda _: self.filter_changed.emit())

        self._list = QListWidget()
        self._list.itemClicked.connect(self._on_item_clicked)
        self._list.itemDoubleClicked.connect(self._on_item_clicked)
        layout.addWidget(self._list)

        self._filenames: list[str] = []

    def set_images(self, filenames: list[str]) -> None:
        """Populate the list with image filenames."""
        self._filenames = filenames
        self._list.clear()
        for name in filenames:
            item = QListWidgetItem(_get_icon(ReviewStatus.TODO), name)
            item.setToolTip(_STATUS_TEXT[ReviewStatus.TODO])
            item.setData(Qt.ItemDataRole.UserRole, name)
            self._list.addItem(item)
        self._header.setText(f"Images ({len(filenames)})")

    # -- Filter --

    @property
    def photo_filter(self) -> PhotoFilter:
        return PhotoFilter(
            statuses=tuple(self._status_filter.currentData() or ()),
            class_name=self._class_filter.currentData() or "",
            confidence_below=(
                self._confidence_spin.value() if self._confidence_check.isChecked() else None
            ),
        )

    def reset_filter(self) -> None:
        self.blockSignals(True)
        self._status_filter.setCurrentIndex(0)
        self._class_filter.setCurrentIndex(0)
        self._confidence_check.setChecked(False)
        self.blockSignals(False)

    def rename_class(self, old: str, new: str) -> None:
        """Keep filtering on a class that got another name."""
        index = self._class_filter.findData(old)
        if index > 0:
            self._class_filter.setItemText(index, new)
            self._class_filter.setItemData(index, new)

    def set_classes(self, names: list[str]) -> None:
        """Update the class filter, keeping the selected class if it still exists."""
        selected = self._class_filter.currentData()
        self._class_filter.blockSignals(True)
        self._class_filter.clear()
        self._class_filter.addItem("Any class", "")
        for name in names:
            self._class_filter.addItem(name, name)
        index = max(0, self._class_filter.findData(selected))
        self._class_filter.setCurrentIndex(index)
        self._class_filter.blockSignals(False)
        if selected and index == 0:
            self.filter_changed.emit()

    def show_only(self, filenames: set[str] | None) -> None:
        """Show only these photos, or all of them for None."""
        for i in range(self._list.count()):
            item = self._list.item(i)
            name = item.data(Qt.ItemDataRole.UserRole)
            item.setHidden(filenames is not None and name not in filenames)
        total = len(self._filenames)
        self._header.setText(
            f"Images ({total})" if filenames is None else f"Images ({len(filenames)} of {total})"
        )

    def update_status(self, filename: str, status: ReviewStatus) -> None:
        """Update the icon for a single image."""
        for i in range(self._list.count()):
            item = self._list.item(i)
            if item and item.data(Qt.ItemDataRole.UserRole) == filename:
                item.setIcon(_get_icon(status))
                item.setToolTip(_STATUS_TEXT[status])
                break

    def select_image(self, filename: str) -> None:
        """Programmatically select an image in the list."""
        for i in range(self._list.count()):
            item = self._list.item(i)
            if item and item.data(Qt.ItemDataRole.UserRole) == filename:
                self._list.setCurrentItem(item)
                break

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        filename = item.data(Qt.ItemDataRole.UserRole)
        if filename:
            self.image_selected.emit(filename)
