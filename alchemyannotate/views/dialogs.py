from __future__ import annotations

from enum import Enum

from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QButtonGroup,
    QCheckBox,
    QDialogButtonBox,
    QComboBox,
    QLineEdit,
)

from alchemyannotate.services.training_export import ExportOptions
from alchemyannotate.utils.class_names import CLASS_NAME_RULE, is_valid_class_name
from alchemyannotate.utils.constants import AnnotationFormat


class FormatSwitchChoice(Enum):
    EXPORT_AND_SWITCH = "export_and_switch"
    START_NEW = "start_new"
    CANCEL = "cancel"


class AnnotationDetectedChoice(Enum):
    LOAD_EXISTING = "load_existing"
    CREATE_NEW = "create_new"
    CANCEL = "cancel"


class FormatSwitchDialog(QDialog):
    """Dialog shown when user switches annotation format and existing annotations exist."""

    def __init__(self, current_format: str, new_format: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Switch Annotation Format")
        self.setMinimumWidth(400)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            f"Existing annotations are available in <b>{current_format.upper()}</b> format.<br>"
            f"Do you want to export them to <b>{new_format.upper()}</b>?"
        ))

        self._group = QButtonGroup(self)
        self._radio_export = QRadioButton("Export existing annotations and switch")
        self._radio_export.setChecked(True)
        self._radio_new = QRadioButton("Start new annotations (keep existing)")
        self._radio_cancel = QRadioButton("Cancel")
        self._group.addButton(self._radio_export)
        self._group.addButton(self._radio_new)
        self._group.addButton(self._radio_cancel)

        layout.addWidget(self._radio_export)
        layout.addWidget(self._radio_new)
        layout.addWidget(self._radio_cancel)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)

        self.choice = FormatSwitchChoice.CANCEL

    def accept(self) -> None:
        if self._radio_export.isChecked():
            self.choice = FormatSwitchChoice.EXPORT_AND_SWITCH
        elif self._radio_new.isChecked():
            self.choice = FormatSwitchChoice.START_NEW
        else:
            self.choice = FormatSwitchChoice.CANCEL
        super().accept()


class AnnotationDetectedDialog(QDialog):
    """Dialog shown when existing annotations are detected on folder open."""

    def __init__(self, detected_formats: list[str], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Existing Annotations Detected")
        self.setMinimumWidth(400)

        layout = QVBoxLayout(self)
        fmt_str = ", ".join(f.upper() for f in detected_formats)
        layout.addWidget(QLabel(
            f"Existing annotations were found in: <b>{fmt_str}</b><br><br>"
            "What would you like to do?"
        ))

        self._group = QButtonGroup(self)
        self._radio_load = QRadioButton("Load existing annotations")
        self._radio_load.setChecked(True)
        self._radio_new = QRadioButton("Create new annotations (the existing ones are kept in a backup folder)")
        self._radio_cancel = QRadioButton("Cancel")
        self._group.addButton(self._radio_load)
        self._group.addButton(self._radio_new)
        self._group.addButton(self._radio_cancel)

        layout.addWidget(self._radio_load)
        layout.addWidget(self._radio_new)
        layout.addWidget(self._radio_cancel)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)

        self.choice = AnnotationDetectedChoice.CANCEL

    def accept(self) -> None:
        if self._radio_load.isChecked():
            self.choice = AnnotationDetectedChoice.LOAD_EXISTING
        elif self._radio_new.isChecked():
            self.choice = AnnotationDetectedChoice.CREATE_NEW
        else:
            self.choice = AnnotationDetectedChoice.CANCEL
        super().accept()


class ClassSelectDialog(QDialog):
    """Dialog to select an existing class or create a new one when drawing a box."""

    def __init__(
        self, existing_classes: list[str], default_class: str = "", parent=None,
        title: str = "Select Class",
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(350)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Assign a class to this annotation:"))

        # Existing class dropdown
        self._combo = QComboBox()
        if existing_classes:
            self._combo.addItems(existing_classes)
            if default_class and default_class in existing_classes:
                self._combo.setCurrentText(default_class)
            combo_row = QHBoxLayout()
            combo_row.addWidget(QLabel("Existing class:"))
            combo_row.addWidget(self._combo, stretch=1)
            layout.addLayout(combo_row)

        # Separator label
        layout.addWidget(QLabel("— or create a new class —"))

        # New class input
        new_row = QHBoxLayout()
        new_row.addWidget(QLabel("New class:"))
        self._new_input = QLineEdit()
        self._new_input.setPlaceholderText("Type new class name...")
        new_row.addWidget(self._new_input, stretch=1)
        layout.addLayout(new_row)

        # Buttons
        btn_row = QHBoxLayout()
        self._ok_btn = QPushButton("OK")
        self._ok_btn.setDefault(True)
        self._ok_btn.clicked.connect(self.accept)
        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.clicked.connect(self.reject)
        btn_row.addStretch()
        btn_row.addWidget(self._ok_btn)
        btn_row.addWidget(self._cancel_btn)
        layout.addLayout(btn_row)

        self._new_input.returnPressed.connect(self.accept)

        self.selected_class: str = ""
        self.is_new_class: bool = False

    def accept(self) -> None:
        new_text = self._new_input.text().strip()
        if new_text:
            if not is_valid_class_name(new_text):
                from PySide6.QtWidgets import QMessageBox
                QMessageBox.warning(self, "Invalid Name", CLASS_NAME_RULE)
                return
            self.selected_class = new_text
            self.is_new_class = True
        elif self._combo.count() > 0:
            self.selected_class = self._combo.currentText()
            self.is_new_class = False
        else:
            return
        super().accept()


class ClassInUseChoice(Enum):
    MOVE = "move"
    DELETE = "delete"
    CANCEL = "cancel"


class ClassInUseDialog(QDialog):
    """Asks what happens to the annotations of a class that is being deleted."""

    def __init__(
        self, name: str, annotations: int, photos: int, other_classes: list[str], parent=None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Delete Class")
        self.setMinimumWidth(400)
        self.choice = ClassInUseChoice.CANCEL

        layout = QVBoxLayout(self)
        uses = "1 annotation uses" if annotations == 1 else f"{annotations} annotations use"
        where = "1 photo" if photos == 1 else f"{photos} photos"
        label = QLabel(
            f"{uses} the class \u201c{name}\u201d, on {where}. What should happen to them?\n"
            "This cannot be undone."
        )
        label.setWordWrap(True)
        layout.addWidget(label)

        row = QHBoxLayout()
        self._radio_move = QRadioButton("Move them to another class:")
        self._target = QComboBox()
        self._target.addItems(other_classes)
        row.addWidget(self._radio_move)
        row.addWidget(self._target, stretch=1)
        layout.addLayout(row)
        self._radio_delete = QRadioButton("Delete these annotations")
        layout.addWidget(self._radio_delete)
        self._group = QButtonGroup(self)
        self._group.addButton(self._radio_move)
        self._group.addButton(self._radio_delete)

        self._buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self._delete_btn = self._buttons.addButton(
            "Delete Class", QDialogButtonBox.ButtonRole.AcceptRole
        )
        self._buttons.accepted.connect(self.accept)
        self._buttons.rejected.connect(self.reject)
        layout.addWidget(self._buttons)

        # Moving loses nothing, so it is the default. Without another class, nothing is chosen
        self._radio_move.setEnabled(bool(other_classes))
        self._target.setEnabled(bool(other_classes))
        self._radio_move.setChecked(bool(other_classes))
        self._delete_btn.setEnabled(bool(other_classes))
        self._radio_delete.toggled.connect(lambda _: self._delete_btn.setEnabled(True))

    @property
    def target(self) -> str:
        return self._target.currentText()

    def accept(self) -> None:
        self.choice = (
            ClassInUseChoice.MOVE if self._radio_move.isChecked() else ClassInUseChoice.DELETE
        )
        super().accept()


class ImportConflict(Enum):
    KEEP = "keep"
    ADD = "add"
    REPLACE = "replace"


class ImportRotation(Enum):
    STORED = "stored"
    TURNED = "turned"
    SKIP = "skip"


class ImportDialog(QDialog):
    """Shows what an import will do and asks how to handle photos that have annotations."""

    def __init__(
        self,
        summary: list[str],
        is_predictions: bool,
        conflict_count: int,
        parent=None,
        tagged_count: int = 0,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Import Annotations")
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        label = QLabel("\n".join(summary))
        label.setWordWrap(True)
        layout.addWidget(label)

        self._predictions = QCheckBox("Predictions or unchecked labels: mark the photos as draft")
        self._predictions.setChecked(is_predictions)
        self._predictions.setToolTip("Draft photos count as finished only after you approve them")
        layout.addWidget(self._predictions)

        # Without confidence values the app can't tell drafts from finished labels
        self._reminder = QLabel(
            "This file has no confidence values. If nobody has checked these labels yet, "
            "tick the box above. Otherwise the photos count as finished."
        )
        self._reminder.setWordWrap(True)
        self._reminder.setStyleSheet("color: #e65100; font-weight: bold;")
        self._reminder.setVisible(not is_predictions)
        if not is_predictions:
            self._predictions.toggled.connect(lambda on: self._reminder.setVisible(not on))
        layout.addWidget(self._reminder)

        self._group = QButtonGroup(self)
        if conflict_count:
            layout.addWidget(QLabel(
                f"Photos you already annotated or marked clean: {conflict_count}. "
                "What should happen to them?"
            ))
            for choice, text in (
                (ImportConflict.KEEP, "Keep mine and skip these photos"),
                (ImportConflict.ADD, "Add the imported annotations to mine"),
                (ImportConflict.REPLACE, "Replace mine (cannot be undone)"),
            ):
                radio = QRadioButton(text)
                radio.setProperty("choice", choice.value)
                radio.setChecked(choice == ImportConflict.KEEP)
                self._group.addButton(radio)
                layout.addWidget(radio)

        self._rotation_group = QButtonGroup(self)
        if tagged_count:
            photos = "1 photo has" if tagged_count == 1 else f"{tagged_count} photos have"
            label = QLabel(
                f"{photos} a rotation tag, as phones often add: most programs turn them, but "
                "this one shows them as stored. Where were these labels made?"
            )
            label.setWordWrap(True)
            layout.addWidget(label)
            for choice, text in (
                (ImportRotation.TURNED, "In a program that turns them: turn the labels to fit"),
                (ImportRotation.STORED, "On the photos as stored: use the labels as they are"),
                (ImportRotation.SKIP, "I don't know: skip these photos"),
            ):
                radio = QRadioButton(text)
                radio.setProperty("choice", choice.value)
                radio.setChecked(choice == ImportRotation.SKIP)
                self._rotation_group.addButton(radio)
                layout.addWidget(radio)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.addButton("Import", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @property
    def is_predictions(self) -> bool:
        return self._predictions.isChecked()

    @property
    def rotation(self) -> ImportRotation:
        button = self._rotation_group.checkedButton()
        return ImportRotation(button.property("choice")) if button else ImportRotation.STORED

    @property
    def conflict(self) -> ImportConflict:
        button = self._group.checkedButton()
        return ImportConflict(button.property("choice")) if button else ImportConflict.KEEP


class TrainingExportDialog(QDialog):
    """Options for writing a training set."""

    def __init__(
        self,
        current_format: AnnotationFormat,
        finished: int,
        unfinished: int,
        group_text: str,
        has_ignore_regions: bool,
        rotated_finished: int = 0,
        rotated_unfinished: int = 0,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export Training Data")
        self.setMinimumWidth(440)
        self._rotated_finished = rotated_finished
        self._rotated_unfinished = rotated_unfinished
        self._has_ignore_regions = has_ignore_regions
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"{finished} finished photos, {unfinished} to do or draft"))

        row = QHBoxLayout()
        row.addWidget(QLabel("Format:"))
        self._format = QComboBox()
        for fmt in AnnotationFormat:
            self._format.addItem(fmt.value.upper(), fmt.value)
        self._format.setCurrentIndex(self._format.findData(current_format.value))
        row.addWidget(self._format, stretch=1)
        layout.addLayout(row)

        self._subclasses = QRadioButton("Train on subclasses")
        self._subclasses.setChecked(True)
        self._groups = QRadioButton(f"Train on groups ({group_text or 'none set'})")
        self._groups.setEnabled(bool(group_text))
        layout.addWidget(self._subclasses)
        layout.addWidget(self._groups)

        self._unfinished = QCheckBox()
        layout.addWidget(self._unfinished)

        self._copy = QCheckBox("Copy the photos, with ignore regions painted over in grey")
        layout.addWidget(self._copy)

        self._rotation_note = QLabel()
        self._rotation_note.setWordWrap(True)
        layout.addWidget(self._rotation_note)

        self._note = QLabel()
        self._note.setWordWrap(True)
        layout.addWidget(self._note)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.addButton("Choose Folder...", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._format.currentIndexChanged.connect(lambda _: self._update())
        self._copy.toggled.connect(lambda _: self._update())
        self._unfinished.toggled.connect(lambda _: self._on_photos_changed())
        self._copy.setChecked(self._rotated_count > 0 or has_ignore_regions)
        self._update()

    @property
    def _rotated_count(self) -> int:
        """Photos in this export that have a rotation tag."""
        included = self._unfinished.isEnabled() and self._unfinished.isChecked()
        return self._rotated_finished + (self._rotated_unfinished if included else 0)

    def _on_photos_changed(self) -> None:
        # Only the photos added just now can need copies: don't undo the user's choice
        if self._rotated_count and not self._rotated_finished:
            self._copy.setChecked(True)
        self._update()

    def _update(self) -> None:
        coco = self._format.currentData() == AnnotationFormat.COCO.value
        self._unfinished.setEnabled(coco)
        self._unfinished.setText(
            "Also include to do and draft photos (only if your trainer skips them by status)" if coco
            else "To do and draft photos are left out: this format can't mark them"
        )
        note = ""
        if self._has_ignore_regions and not self._copy.isChecked():
            note = (
                "Ignore regions are written as iscrowd. Some trainers, including Detectron2, then "
                "treat the area as background. Copy the photos to hide it completely." if coco
                else "This format can't store ignore regions, so they are left out. "
                "Copy the photos to hide the areas instead."
            )
        self._note.setText(note)

        count, copied = self._rotated_count, self._copy.isChecked()
        photos = "1 photo has" if count == 1 else f"{count} photos have"
        self._rotation_note.setText(
            f"{photos} a rotation tag, as phones often add. Training tools turn such photos, but "
            "the annotations fit them as stored. "
            + ("The copies are written without the tag, so everything fits." if copied
               else "Without copies, their annotations would be in the wrong place.")
        )
        self._rotation_note.setStyleSheet("" if copied else "color: #e65100; font-weight: bold;")
        self._rotation_note.setVisible(count > 0)

    @property
    def options(self) -> ExportOptions:
        return ExportOptions(
            format=AnnotationFormat(self._format.currentData()),
            use_groups=self._groups.isChecked(),
            copy_photos=self._copy.isChecked(),
            include_unfinished=self._unfinished.isChecked(),
        )
