from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPixmap, QIcon
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QLineEdit,
    QPushButton,
    QLabel,
)

from alchemyannotate.utils.class_names import is_valid_class_name
from alchemyannotate.views.header import make_header


class ClassPanel(QWidget):
    """Panel for managing annotation classes."""

    class_added = Signal(str)
    class_deleted = Signal(str)
    active_class_changed = Signal(str)
    group_change_requested = Signal(str)  # class name
    invalid_name_entered = Signal(str)
    rename_requested = Signal(str)  # class name

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._header = QLabel("Classes")
        make_header(self._header)
        layout.addWidget(self._header)

        self._list = QListWidget()
        self._list.currentItemChanged.connect(self._on_selection_changed)
        self._list.itemDoubleClicked.connect(lambda _item: self._on_rename_clicked())
        self._list.setToolTip("Click a class to use it, double-click to rename it")
        layout.addWidget(self._list)

        # Add class row
        add_row = QHBoxLayout()
        self._name_input = QLineEdit()
        self._name_input.setPlaceholderText("New class name...")
        self._name_input.returnPressed.connect(self._on_add_clicked)
        add_row.addWidget(self._name_input, stretch=1)
        self._add_btn = QPushButton("Add")
        self._add_btn.clicked.connect(self._on_add_clicked)
        add_row.addWidget(self._add_btn)
        layout.addLayout(add_row)

        # Group button
        self._group_btn = QPushButton("Set Group...")
        self._group_btn.setToolTip("Put the selected class in a group, e.g. cat, dog and bird in animal")
        self._group_btn.clicked.connect(self._on_group_clicked)
        layout.addWidget(self._group_btn)

        # Rename button
        self._rename_btn = QPushButton("Rename Class...")
        self._rename_btn.setToolTip("Change the name of the selected class on every photo")
        self._rename_btn.clicked.connect(self._on_rename_clicked)
        layout.addWidget(self._rename_btn)

        # Delete button
        self._delete_btn = QPushButton("Delete Class")
        self._delete_btn.clicked.connect(self._on_delete_clicked)
        layout.addWidget(self._delete_btn)

        self._active_class: str = ""

    @property
    def active_class(self) -> str:
        return self._active_class

    def set_classes(self, classes: list[tuple[str, QColor, str]]) -> None:
        """Populate list. Each tuple is (class_name, color, group)."""
        self._list.blockSignals(True)
        self._list.clear()
        for name, color, group in classes:
            self._add_item(name, color, group)
        self._list.blockSignals(False)
        self._header.setText(f"Classes ({len(classes)})")
        self.show_active(self._active_class)

    def show_active(self, name: str) -> None:
        """Highlight the class used for new annotations, or none."""
        self._active_class = ""
        self._list.blockSignals(True)
        self._list.setCurrentItem(None)
        for i in range(self._list.count()):
            if self._list.item(i).data(Qt.ItemDataRole.UserRole) == name:
                self._list.setCurrentRow(i)
                self._active_class = name
                break
        self._list.blockSignals(False)

    def add_class_item(self, name: str, color: QColor) -> None:
        self._add_item(name, color)
        self._header.setText(f"Classes ({self._list.count()})")

    def remove_class_item(self, name: str) -> None:
        for i in range(self._list.count()):
            item = self._list.item(i)
            if item and item.data(Qt.ItemDataRole.UserRole) == name:
                self._list.takeItem(i)
                break
        self._header.setText(f"Classes ({self._list.count()})")

    def _add_item(self, name: str, color: QColor, group: str = "") -> None:
        pm = QPixmap(12, 12)
        pm.fill(color)
        item = QListWidgetItem(QIcon(pm), f"{name}  \u2192 {group}" if group else name)
        item.setData(Qt.ItemDataRole.UserRole, name)
        self._list.addItem(item)

    def _on_selection_changed(self, current: QListWidgetItem | None, _prev) -> None:
        if current:
            name = current.data(Qt.ItemDataRole.UserRole)
            if name:
                self._active_class = name
                self.active_class_changed.emit(name)

    def _on_add_clicked(self) -> None:
        name = self._name_input.text().strip()
        if name and not is_valid_class_name(name):
            self.invalid_name_entered.emit(name)
        elif name:
            self._name_input.clear()
            self.class_added.emit(name)

    def _on_group_clicked(self) -> None:
        item = self._list.currentItem()
        if item:
            self.group_change_requested.emit(item.data(Qt.ItemDataRole.UserRole))

    def _on_rename_clicked(self) -> None:
        item = self._list.currentItem()
        if item:
            self.rename_requested.emit(item.data(Qt.ItemDataRole.UserRole))

    def _on_delete_clicked(self) -> None:
        item = self._list.currentItem()
        if item:
            name = item.data(Qt.ItemDataRole.UserRole)
            if name:
                self.class_deleted.emit(name)
