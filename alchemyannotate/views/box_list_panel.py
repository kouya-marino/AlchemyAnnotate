from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QLabel,
)

from alchemyannotate.views.combo import NoWheelComboBox
from alchemyannotate.views.header import make_header


class BoxListPanel(QWidget):
    """Panel listing bounding boxes for the current image."""

    box_highlight_requested = Signal(str)  # box_id
    box_delete_requested = Signal(str)     # box_id
    box_class_changed = Signal(str, str)   # box_id, new_class_name
    new_class_requested = Signal()         # for the selected annotation

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._header = QLabel("Boxes")
        make_header(self._header)
        layout.addWidget(self._header)

        self._list = QListWidget()
        self._list.currentItemChanged.connect(self._on_selection_changed)
        layout.addWidget(self._list)

        # Class edit row
        class_row = QHBoxLayout()
        class_row.addWidget(QLabel("Class:"))
        self._class_combo = NoWheelComboBox()
        self._class_combo.currentIndexChanged.connect(self._on_class_combo_changed)
        class_row.addWidget(self._class_combo, stretch=1)
        layout.addLayout(class_row)

        # Delete button
        self._delete_btn = QPushButton("Delete Box")
        self._delete_btn.clicked.connect(self._on_delete_clicked)
        layout.addWidget(self._delete_btn)

        self._box_ids: list[str] = []
        self._class_of: dict[str, str] = {}  # "" for ignore regions
        self._updating = False
        self._show_current()

    def set_classes(self, class_names: list[str]) -> None:
        """Update the class combo box options."""
        self._updating = True
        self._class_combo.clear()
        for name in class_names:
            self._class_combo.addItem(name, name)
        self._class_combo.addItem("New class...", None)
        self._updating = False
        self._show_current()

    def set_boxes(self, boxes: list[dict]) -> None:
        """Populate box list. Each dict has: id, class_name, annotation_type, xmin, ymin, xmax, ymax, points, confidence, extra."""
        self._updating = True
        self._list.clear()
        self._box_ids.clear()
        self._class_of = {b["id"]: "" if b.get("ignore") else b["class_name"] for b in boxes}
        for b in boxes:
            ann_type = b.get("annotation_type", "bbox")
            name = "Ignore region" if b.get("ignore") else b["class_name"]
            if ann_type == "polygon":
                n_pts = len(b.get("points", []))
                label = f"{name}: polygon ({n_pts} pts)"
            else:
                label = f"{name}: ({b['xmin']:.0f},{b['ymin']:.0f})-({b['xmax']:.0f},{b['ymax']:.0f})"
            if b.get("confidence") is not None:
                label += f"  [{b['confidence']:.2f}]"
            item = QListWidgetItem(label)
            item.setToolTip("\n".join(
                f"{k}: {v}" for k, v in b.get("extra", {}).items() if k != "segmentation"
            ))
            item.setData(Qt.ItemDataRole.UserRole, b["id"])
            self._list.addItem(item)
            self._box_ids.append(b["id"])
        self._header.setText(f"Annotations ({sum(not b.get('ignore') for b in boxes)})")
        self._updating = False
        self._show_current()

    def select_box(self, box_id: str | None) -> None:
        self._updating = True
        if box_id is None:
            self._list.setCurrentItem(None)
        else:
            for i in range(self._list.count()):
                item = self._list.item(i)
                if item and item.data(Qt.ItemDataRole.UserRole) == box_id:
                    self._list.setCurrentItem(item)
                    break
        self._updating = False
        self._show_current()

    def _show_current(self) -> None:
        """Let the class box and the buttons follow the selected annotation."""
        box_id = self._current_box_id()
        updating, self._updating = self._updating, True
        self._class_combo.setCurrentIndex(
            self._class_combo.findData(self._class_of.get(box_id, "")) if box_id else -1
        )
        self._updating = updating
        self._class_combo.setEnabled(box_id is not None)
        self._delete_btn.setEnabled(box_id is not None)

    def _current_box_id(self) -> str | None:
        item = self._list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _on_selection_changed(self, current: QListWidgetItem | None, _prev) -> None:
        if self._updating:
            return
        box_id = current.data(Qt.ItemDataRole.UserRole) if current else None
        if box_id:
            self.box_highlight_requested.emit(box_id)

    def _on_class_combo_changed(self, index: int) -> None:
        box_id = self._current_box_id()
        if self._updating or index < 0 or not box_id:
            return
        name = self._class_combo.itemData(index)
        if name is None:
            self._show_current()  # the class stays until a new one is given
            self.new_class_requested.emit()
        else:
            self.box_class_changed.emit(box_id, name)

    def _on_delete_clicked(self) -> None:
        box_id = self._current_box_id()
        if box_id:
            self.box_delete_requested.emit(box_id)
