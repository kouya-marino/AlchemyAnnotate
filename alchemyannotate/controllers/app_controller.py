from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox, QProgressDialog

from alchemyannotate.controllers.canvas_controller import CanvasController
from alchemyannotate.controllers.navigation_controller import NavigationController
from alchemyannotate.models.annotation import BoundingBox, ImageAnnotation
from alchemyannotate.models.class_registry import ClassRegistry
from alchemyannotate.models.project import ProjectConfig, PROJECT_FILENAME
from alchemyannotate.services.annotation_store import AnnotationStore
from alchemyannotate.services.autosave import AutosaveService
from alchemyannotate.services.image_loader import ImageLoader
from alchemyannotate.services.importer import (
    ImportedData,
    ImportFileError,
    NeedsReferenceError,
    find_yolo_classes,
    match_photos,
    read_coco_file,
    read_yolo_folder,
    turn_to_stored,
)
from alchemyannotate.services.io_coco import CocoMetadata
from alchemyannotate.services.io_router import IORouter
from alchemyannotate.services.training_export import export_training_data
from alchemyannotate.services.io_yolo import YoloIO
from alchemyannotate.utils.class_names import CLASS_NAME_RULE, is_valid_class_name
from alchemyannotate.utils.constants import (
    ANNOTATION_FOLDER_NAMES,
    AnnotationFormat,
    ReviewStatus,
)
from alchemyannotate.utils.files import back_up
from alchemyannotate.utils.rotation import has_rotation_tag, rotation_of
from alchemyannotate.views.dialogs import (
    AnnotationDetectedChoice,
    AnnotationDetectedDialog,
    ClassInUseChoice,
    ClassInUseDialog,
    FormatSwitchChoice,
    FormatSwitchDialog,
    ImportConflict,
    ImportDialog,
    ImportRotation,
    TrainingExportDialog,
)
from alchemyannotate.views.main_window import MainWindow


class AppController:
    """Central orchestrator that wires all components together."""

    def __init__(self) -> None:
        # Models
        self._class_registry = ClassRegistry()
        self._project_config = ProjectConfig()

        # Services
        self._image_loader = ImageLoader()
        self._annotation_store = AnnotationStore()
        self._io_router: IORouter | None = None
        self._autosave: AutosaveService | None = None
        # True once every annotation file of the current format is in the store
        self._all_loaded = False

        # Views
        self.main_window = MainWindow()

        # Controllers
        self._canvas_ctrl = CanvasController(
            self.main_window.canvas,
            self._annotation_store,
            self._class_registry,
        )
        self._nav_ctrl = NavigationController(
            self._image_loader,
            self.main_window,
        )

        self._connect_signals()
        self.main_window.close_guard = self._save_pending_edits

    def _connect_signals(self) -> None:
        mw = self.main_window

        # Menu/toolbar
        mw.open_folder_requested.connect(self._on_open_folder)
        mw.save_requested.connect(self._on_save)
        mw.export_all_requested.connect(self._on_export_all)
        mw.format_changed.connect(self._on_format_changed)
        mw.delete_box_requested.connect(self._canvas_ctrl.delete_selected)
        mw.fit_to_window_requested.connect(mw.canvas.fit_to_window)
        mw.prev_image_requested.connect(self._nav_ctrl.go_prev)
        mw.next_image_requested.connect(self._nav_ctrl.go_next)
        mw.draw_mode_toggled.connect(self._on_draw_mode_toggled)
        mw.polygon_mode_toggled.connect(self._on_polygon_mode_toggled)
        mw.edit_class_requested.connect(self._on_edit_class_requested)
        mw.checked_clean_requested.connect(self._on_checked_clean_requested)
        mw.approve_requested.connect(self._on_approve_requested)
        mw.ignore_mode_toggled.connect(self._canvas_ctrl.set_ignore_mode)
        mw.import_coco_requested.connect(self._on_import_coco)
        mw.import_yolo_requested.connect(self._on_import_yolo)
        mw.training_export_requested.connect(self._on_export_training)

        # Undo/Redo/Copy/Paste
        mw.undo_requested.connect(self._on_undo)
        mw.redo_requested.connect(self._on_redo)
        mw.copy_requested.connect(self._canvas_ctrl.copy_selected)
        mw.paste_requested.connect(self._on_paste)

        # Labels toggle
        mw.labels_toggled.connect(self._on_labels_toggled)

        # Statistics
        mw.show_stats_requested.connect(self._on_show_stats)

        # Drag-and-drop
        mw.folder_dropped.connect(self._on_folder_dropped)

        # Sidebar
        mw.sidebar.image_selected.connect(self._on_sidebar_image_selected)
        mw.sidebar.filter_changed.connect(self._on_filter_changed)

        # Navigation
        self._nav_ctrl.image_changed.connect(self._on_image_changed)

        # Canvas controller
        self._canvas_ctrl.box_created.connect(self._on_box_modified)
        self._canvas_ctrl.box_deleted.connect(self._on_box_modified)
        self._canvas_ctrl.box_modified.connect(self._on_box_modified)
        self._canvas_ctrl.hidden_photo_changed.connect(self._on_hidden_photo_changed)
        self._canvas_ctrl.selection_changed.connect(self._on_selection_changed)
        self._canvas_ctrl.class_prompt_needed.connect(self._on_class_prompt_needed)
        self._canvas_ctrl.polygon_class_prompt_needed.connect(self._on_polygon_class_prompt_needed)

        # After the canvas controller, which selects the annotation
        mw.canvas.context_edit_class_requested.connect(lambda _id: self._on_edit_class_requested())
        mw.canvas.box_double_clicked.connect(self._on_box_double_clicked)

        # Class panel
        mw.class_panel.class_added.connect(self._on_class_added)
        mw.class_panel.class_deleted.connect(self._on_class_deleted)
        mw.class_panel.invalid_name_entered.connect(
            lambda _name: mw.show_status_message(CLASS_NAME_RULE)
        )
        mw.class_panel.rename_requested.connect(self._on_class_rename_requested)
        mw.class_panel.group_change_requested.connect(self._on_group_change_requested)
        mw.class_panel.active_class_changed.connect(self._on_active_class_changed)

        # Box list panel
        mw.box_list_panel.box_highlight_requested.connect(self._on_box_highlight)
        mw.box_list_panel.box_delete_requested.connect(self._on_box_delete_from_list)
        mw.box_list_panel.box_class_changed.connect(self._on_box_class_changed)
        mw.box_list_panel.new_class_requested.connect(self._on_edit_class_requested)

    # -- Folder open --

    def _on_open_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self.main_window, "Select Image Folder"
        )
        if not folder:
            return
        self._open_folder(Path(folder))

    def _on_folder_dropped(self, folder_str: str) -> None:
        self._open_folder(Path(folder_str))

    def _save_pending_edits(self) -> bool:
        """Save what autosave has not written yet. False if the user wants to stay."""
        if not self._autosave:
            return True
        self._autosave.save_now()
        unsaved = sorted(self._annotation_store.dirty_files())
        if not unsaved:
            return True
        names = ", ".join(unsaved[:5]) + (", ..." if len(unsaved) > 5 else "")
        reply = QMessageBox.warning(
            self.main_window,
            "Annotations Not Saved",
            f"The latest changes could not be saved for: {names}\n\n"
            "Continue and lose these changes?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return reply == QMessageBox.StandardButton.Yes

    def _open_folder(self, folder: Path) -> None:
        # Both checks come first: everything below replaces the state of the open folder
        if not ImageLoader.list_images(folder):
            self.main_window.show_status_message("No images found in folder")
            return
        if not self._save_pending_edits():
            return
        existing_formats = IORouter.detect_existing_formats(folder)
        if existing_formats:
            dialog = AnnotationDetectedDialog(
                [f.value for f in existing_formats], self.main_window
            )
            dialog.exec()
            if dialog.choice == AnnotationDetectedChoice.CANCEL:
                return
            if dialog.choice == AnnotationDetectedChoice.CREATE_NEW:
                if not self._start_empty(folder, existing_formats):
                    return
                existing_formats = []

        # Load project config if it exists
        project_path = folder / PROJECT_FILENAME
        self._project_config = ProjectConfig.load(project_path)
        self._project_config.image_folder = str(folder)

        # Set format
        fmt = AnnotationFormat(self._project_config.annotation_format)
        self.main_window.set_format(fmt.value)

        # Set up IO router
        self._io_router = IORouter(folder, fmt)
        self._io_router.class_groups = self._project_config.class_groups

        # Set up autosave
        if self._autosave:
            self._autosave.enabled = False
        self._autosave = AutosaveService(
            self._annotation_store,
            self._io_router,
            lambda: self._class_registry.classes,
        )
        self._autosave.save_failed.connect(
            lambda msg: self.main_window.show_status_message(f"Autosave failed: {msg}")
        )

        # Load classes
        self._class_registry.set_classes(self._project_config.class_list)

        # Scan images
        images = self._image_loader.scan_folder(folder)

        # Clear old state
        self._annotation_store.clear()
        self._canvas_ctrl.clear_history()
        self._canvas_ctrl.set_active_class("")
        self._all_loaded = False
        self._nav_ctrl.reset()
        self._nav_ctrl.set_visible(None)
        self.main_window.sidebar.reset_filter()

        if existing_formats:
            self._load_existing_annotations(existing_formats, folder)
        self._restore_from_project(images)

        # Update UI
        self.main_window.sidebar.set_images(images)
        self._refresh_class_panel()
        self._update_sidebar_statuses()

        # Navigate to last opened or first image
        start_image = self._project_config.last_opened_image
        if start_image and start_image in images:
            self._nav_ctrl.go_to_image(start_image)
        else:
            self._nav_ctrl.go_first()

        # Set recently used class as active
        if self._project_config.recently_used_class and self._class_registry.has_class(
            self._project_config.recently_used_class
        ):
            self._canvas_ctrl.set_active_class(self._project_config.recently_used_class)
            self.main_window.class_panel.show_active(self._project_config.recently_used_class)
        self._warn_about_shared_files()

    def _warn_about_shared_files(self) -> None:
        """YOLO and VOC files are named after the photo without its extension."""
        if self._io_router.format == AnnotationFormat.COCO:
            return
        by_stem: dict[str, list[str]] = {}
        for name in self._image_loader.image_list:
            by_stem.setdefault(Path(name).stem, []).append(name)
        shared = [" and ".join(names) for names in by_stem.values() if len(names) > 1]
        if shared:
            shown = "\n".join(shared[:10]) + ("\n..." if len(shared) > 10 else "")
            QMessageBox.warning(
                self.main_window, "Photos With the Same Name",
                "These photos differ only in their extension:\n\n" + shown + "\n\n"
                f"In {self._io_router.format.value.upper()} format they share one annotation file, so "
                "the one saved last overwrites the other. Rename one of them, or use the COCO format.",
            )

    def _start_empty(self, folder: Path, existing_formats: list[AnnotationFormat]) -> bool:
        """Move the existing annotations, and the marks that belong to them, to a backup."""
        config = ProjectConfig.load(folder / PROJECT_FILENAME)
        names = [ANNOTATION_FOLDER_NAMES[f] for f in existing_formats]
        try:
            ending = back_up(folder, [*names, PROJECT_FILENAME])
            config.review_status = {}
            config.ignore_regions = {}
            config.last_opened_image = ""
            config.save(folder / PROJECT_FILENAME)
        except OSError as e:
            QMessageBox.warning(
                self.main_window, "Backup Failed",
                f"The existing annotations could not be moved to a backup: {e}",
            )
            return False
        self.main_window.show_status_message(
            "The existing annotations were kept in: " + ", ".join(n + ending for n in names), 10000
        )
        return True

    def _load_existing_annotations(
        self, existing_formats: list[AnnotationFormat], folder: Path
    ) -> None:
        project_fmt = AnnotationFormat(self._project_config.annotation_format)
        load_fmt = project_fmt if project_fmt in existing_formats else existing_formats[0]
        self._io_router.format = load_fmt
        self.main_window.set_format(load_fmt.value)

        if load_fmt == AnnotationFormat.YOLO:
            yolo_classes = YoloIO.read_classes_txt(folder / "annotations_yolo")
            if yolo_classes:
                self._class_registry.set_classes(yolo_classes)

        self._load_all_annotations()

    def _report_damaged_files(self) -> None:
        damaged, self._io_router.damaged = self._io_router.damaged, []
        if damaged:
            names = ", ".join(damaged[:5]) + (", ..." if len(damaged) > 5 else "")
            QMessageBox.warning(
                self.main_window, "Damaged Annotation Files",
                f"These files could not be read, so their annotations are missing: {names}\n\n"
                "A copy of each was kept with the ending .damaged, because saving writes "
                "the file again.",
            )

    def _load_all_annotations(self) -> None:
        """Read every annotation of the current format into the store."""
        images = self._image_loader.image_list
        image_sizes = {f: self._image_loader.get_image_size(f) for f in images}
        class_list = self._class_registry.classes
        loaded = self._io_router.load_all(images, image_sizes, class_list)
        # COCO adds its categories to class_list, including ones no box uses yet
        for name in class_list:
            self._class_registry.add_class(name)
        if self._io_router.format == AnnotationFormat.COCO:
            self._adopt_groups(self._io_router.coco_metadata)
        self._adopt_loaded(loaded)
        self._all_loaded = True
        self._report_damaged_files()

    def _adopt_loaded(self, loaded: dict[str, ImageAnnotation]) -> None:
        """Put annotations read from disk in the store, without replacing newer work."""
        unsaved = self._annotation_store.dirty_files()
        marks = self._project_config.review_status
        changed = False
        for fname, ann in loaded.items():
            if fname in unsaved or self._annotation_store.has_annotations(fname):
                continue
            # The project file is newer than a status stored in a COCO file
            if fname in marks:
                ann.checked_clean = marks[fname] == ReviewStatus.CLEAN.value and not ann.objects
                # When the two disagree, asking for one more look is the safe choice
                ann.draft = ann.draft or marks[fname] == ReviewStatus.DRAFT.value
            if not ann.ignore_regions:
                current = self._annotation_store.get(fname)
                ann.boxes += current.ignore_regions if current else self._saved_regions(fname)
            self._annotation_store.set(fname, ann)
            self._annotation_store.mark_clean(fname)
            for box in ann.objects:
                self._class_registry.add_class(box.class_name)
            # Record the status, since YOLO and VOC files can't
            changed = self._record_in_project(fname) or changed
        if changed:
            self._save_project_config()

    def _adopt_groups(self, metadata: CocoMetadata) -> None:
        """Use the supercategories of a COCO file as groups, unless the project has its own."""
        groups = self._project_config.class_groups
        for name, details in metadata.categories.items():
            group = details.get("supercategory")
            # Some tools write "none" for classes without one
            if isinstance(group, str) and group.strip().lower() not in ("", "none"):
                groups.setdefault(name, group)

    def _saved_regions(self, fname: str) -> list[BoundingBox]:
        """Ignore regions from the project file, for formats that can't hold them."""
        if self._io_router.format == AnnotationFormat.COCO:
            return []
        return [BoundingBox.from_dict(r) for r in self._project_config.ignore_regions.get(fname, [])]

    def _restore_from_project(self, images: list[str]) -> None:
        """Apply the project file's status and ignore regions to photos not loaded from disk."""
        for fname in images:
            if self._annotation_store.get(fname) is not None:
                continue
            mark = self._project_config.review_status.get(fname)
            regions = self._saved_regions(fname)
            if mark in (ReviewStatus.CLEAN.value, ReviewStatus.DRAFT.value) or regions:
                size = self._image_loader.get_image_size(fname)
                ann = self._annotation_store.get_or_create(fname, *size)
                ann.checked_clean = mark == ReviewStatus.CLEAN.value
                ann.draft = mark == ReviewStatus.DRAFT.value
                ann.boxes = regions

    def _record_in_project(self, fname: str) -> bool:
        """Note a photo's status and ignore regions in the project file. True if they changed."""
        config = self._project_config
        ann = self._annotation_store.get(fname)
        status = self._annotation_store.status(fname)
        changed = False

        mark = None
        if status in (ReviewStatus.CLEAN, ReviewStatus.DRAFT):
            mark = status.value
        elif fname in config.review_status:
            mark = ReviewStatus.TODO.value
        if mark and config.review_status.get(fname) != mark:
            config.review_status[fname] = mark
            changed = True

        # A COCO file holds its own ignore regions
        if self._io_router and self._io_router.format != AnnotationFormat.COCO:
            regions = [b.to_dict() for b in ann.ignore_regions] if ann else []
            if regions != config.ignore_regions.get(fname, []):
                if regions:
                    config.ignore_regions[fname] = regions
                else:
                    del config.ignore_regions[fname]
                changed = True
        return changed

    # -- Image navigation --

    def _on_sidebar_image_selected(self, filename: str) -> None:
        self._nav_ctrl.go_to_image(filename)

    def _on_image_changed(self, filename: str) -> None:
        pixmap = self._image_loader.load_pixmap(filename)
        if not pixmap:
            # Show nothing, so no edit can end up on the photo shown before
            self.main_window.canvas.clear_canvas()
            self._canvas_ctrl.set_current_image(None)
            self.main_window.box_list_panel.set_boxes([])
            self.main_window.set_review_state(clean=False, draft=False)
            self.main_window.show_status_message(f"{filename} could not be read as a photo", 10000)
            return

        self.main_window.canvas.set_image(pixmap)

        img_w, img_h = pixmap.width(), pixmap.height()

        if self._io_router and not self._all_loaded:
            if self._io_router.format == AnnotationFormat.COCO:
                # One file holds every photo, and saving rewrites all of it
                self._load_all_annotations()
                self._update_sidebar_statuses()
            else:
                loaded = self._io_router.load_annotation(
                    filename, img_w, img_h, self._class_registry.classes
                )
                if loaded:
                    self._adopt_loaded({filename: loaded})
                self._report_damaged_files()
            self._refresh_class_panel()

        ann = self._annotation_store.get_or_create(filename, img_w, img_h)
        if ann.image_width == 0:
            ann.image_width = img_w
            ann.image_height = img_h

        self._canvas_ctrl.set_current_image(filename)
        self._canvas_ctrl.render_boxes(filename)
        self._refresh_box_list()
        self._refresh_labels()
        self._refresh_current_status()
        self._apply_filter()

        self._project_config.last_opened_image = filename
        self._save_project_config()

    # -- Box operations --

    def _on_box_modified(self, _box_id: str) -> None:
        self._refresh_box_list()
        self._refresh_labels()
        self._refresh_current_status()

    def _on_hidden_photo_changed(self, filename: str) -> None:
        self.main_window.sidebar.update_status(filename, self._annotation_store.status(filename))
        if self._record_in_project(filename):
            self._save_project_config()
        self.main_window.show_status_message(f"Changed {filename}, which is not the photo shown")

    def _on_selection_changed(self, box_id: str) -> None:
        self.main_window.box_list_panel.select_box(box_id if box_id else None)

    def _on_box_highlight(self, box_id: str) -> None:
        self._canvas_ctrl.select_box(box_id)

    def _on_box_delete_from_list(self, box_id: str) -> None:
        self._canvas_ctrl._selected_box_id = box_id
        self._canvas_ctrl.delete_selected()

    def _on_box_class_changed(self, box_id: str, new_class: str) -> None:
        self._canvas_ctrl.change_box_class(box_id, new_class)

    # -- Review status --

    def _on_checked_clean_requested(self) -> None:
        """Toggle the clean mark on the current photo."""
        filename = self._canvas_ctrl.current_filename  # none if the photo can't be read
        ann = self._annotation_store.get(filename) if filename else None
        if ann is None:
            self.main_window.set_review_state(clean=False, draft=False)
            return
        if ann.objects:
            self.main_window.show_status_message(
                "This photo has annotations. Delete them before marking it as clean."
            )
        else:
            ann.checked_clean = not ann.checked_clean
            ann.draft = False
            self._annotation_store.mark_dirty(filename)
        self._refresh_current_status()

    def _on_approve_requested(self) -> None:
        """Accept everything left on a draft photo. With nothing left, the photo is clean."""
        filename = self._canvas_ctrl.current_filename  # none if the photo can't be read
        ann = self._annotation_store.get(filename) if filename else None
        if ann is None or not ann.draft:
            return
        ann.draft = False
        ann.checked_clean = not ann.objects
        self._annotation_store.mark_dirty(filename)
        self._refresh_current_status()
        self.main_window.show_status_message(
            "Approved" if ann.objects else "Approved: nothing left, so the photo is clean"
        )

    # -- Photo filter --

    def _on_filter_changed(self) -> None:
        if not self._image_loader.image_list:
            return
        if self.main_window.sidebar.photo_filter.active and not self._all_loaded:
            self._load_all_annotations()
            self._refresh_class_panel()
            self._update_sidebar_statuses()
        visible = self._apply_filter()
        current = self._nav_ctrl.current_filename
        if visible and current not in visible:
            images = self._image_loader.image_list
            start = max(0, self._nav_ctrl.current_index)
            # The next match after the current photo, or else the first one
            self._nav_ctrl.go_to_image(
                next(f for f in images[start:] + images[:start] if f in visible)
            )
        elif visible is not None and not visible:
            self.main_window.show_status_message("No photos match the filter")

    def _apply_filter(self) -> set[str] | None:
        """Show the matching photos. Photos that stop matching stay until the next move."""
        photo_filter = self.main_window.sidebar.photo_filter
        visible = None
        if photo_filter.active:
            visible = {
                f for f in self._image_loader.image_list
                if photo_filter.matches(self._annotation_store.get(f))
            }
        self._nav_ctrl.set_visible(visible)
        self.main_window.sidebar.show_only(visible)
        return visible

    # -- Import --

    def _on_import_coco(self) -> None:
        if not self._ready_for_import():
            return
        path, _ = QFileDialog.getOpenFileName(
            self.main_window, "Import COCO File", "", "COCO JSON (*.json);;All files (*)"
        )
        if not path:
            return
        try:
            try:
                data = read_coco_file(Path(path))
            except NeedsReferenceError as e:
                QMessageBox.information(
                    self.main_window, "Dataset File Needed",
                    f"{e}\nIt has no photo or class names. Next, choose the COCO dataset file "
                    "the predictions were made for.",
                )
                reference, _ = QFileDialog.getOpenFileName(
                    self.main_window, "COCO Dataset File", "", "COCO JSON (*.json);;All files (*)"
                )
                if not reference:
                    return
                data = read_coco_file(Path(path), Path(reference))
        except ImportFileError as e:
            QMessageBox.warning(self.main_window, "Import Failed", str(e))
            return
        self._import(data, Path(path).name)

    def _on_import_yolo(self) -> None:
        if not self._ready_for_import():
            return
        chosen = QFileDialog.getExistingDirectory(self.main_window, "Import YOLO Labels Folder")
        if not chosen:
            return
        folder = Path(chosen)
        classes = find_yolo_classes(folder)
        note = "Class names come from classes.txt."
        if not classes:
            classes = self._class_registry.classes
            note = (
                "No classes.txt found, so class numbers follow your class list: "
                + (", ".join(f"{i} = {c}" for i, c in enumerate(classes)) or "(empty)")
            )
        try:
            data = read_yolo_folder(
                folder, self._image_loader.image_list, self._image_loader.get_image_size, classes
            )
        except ImportFileError as e:
            QMessageBox.warning(self.main_window, "Import Failed", str(e))
            return
        self._import(data, folder.name, note)

    def _ready_for_import(self) -> bool:
        if not self._io_router or not self._image_loader.image_list:
            self.main_window.show_status_message("Open a photo folder first")
            return False
        if not self._all_loaded:
            # Needed to know which photos already have annotations
            self._load_all_annotations()
            self._refresh_class_panel()
        return True

    def _import(self, data: ImportedData, source: str, note: str = "") -> None:
        photo_folder = self._image_loader.folder
        result = match_photos(
            data, self._image_loader.image_list, self._image_loader.get_image_size,
            lambda name: rotation_of(photo_folder / name),
        )
        with_objects = {f: a for f, a in result.matched.items() if a.objects}
        # Only photos with something on them can end up with misplaced annotations
        tagged = {f: r for f, r in result.tagged.items() if result.matched[f].boxes}
        summary = [
            f"{source}: {sum(len(a.objects) for a in with_objects.values())} annotations "
            f"on {len(with_objects)} of your photos."
        ]
        if note:
            summary.append(note)
        for names, reason in (
            (result.not_in_folder, "not in this folder"),
            (result.wrong_size, "a different size in the file, so boxes would be misplaced"),
            (result.ambiguous, "the same name as another photo in the file"),
            (result.unclear, "a rotation tag, and the file is not clear about which way they are turned"),
        ):
            if names:
                shown = ", ".join(names[:3]) + (", ..." if len(names) > 3 else "")
                summary.append(f"Skipped, {reason}: {len(names)} ({shown})")
        if data.has_confidence and self._io_router.format != AnnotationFormat.COCO:
            summary.append(
                f"{self._io_router.format.value.upper()} files can't store confidence. "
                "Switch to COCO first to keep it."
            )
        if not result.matched:
            QMessageBox.warning(self.main_window, "Nothing to Import", "\n".join(summary))
            return

        if tagged and result.fits_turned_photos:
            summary.append(
                f"{len(tagged)} with a rotation tag: the labels were made on the turned photos, "
                "and will be turned to fit."
            )
        conflicts = {f for f in with_objects if self._has_own_work(f)}
        dialog = ImportDialog(
            summary, data.has_confidence, len(conflicts), self.main_window,
            tagged_count=len(tagged) if result.fits_turned_photos is None else 0,
        )
        if dialog.exec() != ImportDialog.DialogCode.Accepted:
            return
        turn = result.fits_turned_photos or dialog.rotation == ImportRotation.TURNED
        not_turned = []
        for fname, rotation in tagged.items():
            if turn and not turn_to_stored(result.matched[fname], rotation, data.relative):
                not_turned.append(fname)
            if fname in not_turned or (not turn and dialog.rotation == ImportRotation.SKIP):
                del result.matched[fname]

        predictions = dialog.is_predictions
        if not predictions:
            for name in data.class_list:
                self._class_registry.add_class(name)
        count = 0
        for fname, ann in result.matched.items():
            # No detections is not the same as checked and clean, so leave those photos alone
            if predictions and not ann.objects:
                continue
            if self._merge_imported(fname, ann, predictions, dialog.conflict):
                count += 1
        self._adopt_groups(data.metadata)

        self._update_project_classes()
        self._refresh_class_panel()
        self._update_sidebar_statuses()
        current = self._nav_ctrl.current_filename
        if current:
            self._on_image_changed(current)
        self.main_window.show_status_message(f"Imported {count} photos", 6000)
        if not_turned:
            QMessageBox.warning(
                self.main_window, "Some Photos Were Skipped",
                "These photos have a rotation tag, and masks that can't be turned: "
                + ", ".join(not_turned[:10]) + (", ..." if len(not_turned) > 10 else ""),
            )

    def _has_own_work(self, fname: str) -> bool:
        ann = self._annotation_store.get(fname)
        return ann is not None and (bool(ann.objects) or ann.checked_clean)

    def _merge_imported(
        self, fname: str, new: ImageAnnotation, predictions: bool, conflict: ImportConflict
    ) -> bool:
        own = self._has_own_work(fname)
        if own and (conflict == ImportConflict.KEEP or not new.objects):
            return False
        ann = self._annotation_store.get_or_create(fname, new.image_width, new.image_height)
        draft = predictions or new.draft
        if own and conflict == ImportConflict.REPLACE:
            ann.boxes = ann.ignore_regions
            ann.draft = draft
        else:
            ann.draft = ann.draft or draft
        ann.boxes += new.boxes
        ann.checked_clean = new.checked_clean and not ann.objects
        ann.in_source = ann.in_source or not predictions
        ann.extra = {**new.extra, **ann.extra}
        for box in new.objects:
            self._class_registry.add_class(box.class_name)
        self._annotation_store.mark_dirty(fname)
        self._record_in_project(fname)
        return True

    # -- Training export --

    def _on_export_training(self) -> None:
        if not self._io_router or not self._image_loader.image_list:
            self.main_window.show_status_message("Open a photo folder first")
            return
        if not self._all_loaded:
            self._load_all_annotations()
        annotations = self._annotation_store.annotations_to_save()
        photo_folder = self._image_loader.folder
        finished = {
            f for f, a in annotations.items()
            if a.status in (ReviewStatus.HAS_BOXES, ReviewStatus.CLEAN)
        }
        rotated = {f for f in annotations if has_rotation_tag(photo_folder / f)}
        groups = self._project_config.class_groups
        used = dict.fromkeys(groups[c] for c in self._class_registry.classes if groups.get(c))
        dialog = TrainingExportDialog(
            self._io_router.format, len(finished), len(annotations) - len(finished), ", ".join(used),
            any(a.ignore_regions for a in annotations.values()),
            len(rotated & finished), len(rotated - finished), self.main_window,
        )
        if dialog.exec() != TrainingExportDialog.DialogCode.Accepted:
            return
        parent = QFileDialog.getExistingDirectory(
            self.main_window, "Create Training Folder In", str(photo_folder)
        )
        if not parent:
            return

        box = QProgressDialog("Copying photos...", "Cancel", 0, 0, self.main_window)
        box.setWindowModality(Qt.WindowModality.WindowModal)

        def progress(done: int, total: int) -> bool:
            box.setMaximum(total)
            box.setValue(done)
            return not box.wasCanceled()

        try:
            result = export_training_data(
                annotations, self._image_loader.image_list, photo_folder, Path(parent),
                self._class_registry.classes, groups, dialog.options,
                self._io_router.coco_metadata, progress,
            )
        except OSError as e:
            QMessageBox.warning(self.main_window, "Export Failed", str(e))
            return
        finally:
            box.close()
        if result is None:
            self.main_window.show_status_message("Export cancelled")
            return
        lines = [f"{result.photo_count} photos exported to:", str(result.folder)]
        if result.skipped:
            lines += ["", f"Skipped {len(result.skipped)}:", *result.skipped[:10]]
        QMessageBox.information(self.main_window, "Training Data Exported", "\n".join(lines))

    # -- Undo/Redo --

    def _on_undo(self) -> None:
        self._canvas_ctrl.undo()

    def _on_redo(self) -> None:
        self._canvas_ctrl.redo()

    # -- Copy/Paste --

    def _on_paste(self) -> None:
        self._canvas_ctrl.paste()

    # -- Labels --

    def _on_labels_toggled(self, visible: bool) -> None:
        self.main_window.canvas.set_labels_visible(visible)
        if visible:
            self._refresh_labels()

    def _refresh_labels(self) -> None:
        filename = self._nav_ctrl.current_filename
        if not filename:
            return
        ann = self._annotation_store.get(filename)
        if not ann:
            return
        box_labels = {box.id: "ignored" if box.ignore else box.class_name for box in ann.boxes}
        self.main_window.canvas.update_labels(box_labels)

    # -- Statistics --

    def _on_show_stats(self) -> None:
        total_images = len(self._image_loader.image_list)
        status_counts = dict.fromkeys(ReviewStatus, 0)
        total_annotations = 0
        bbox_count = 0
        polygon_count = 0
        ignore_count = 0
        class_counts: dict[str, int] = {}

        for fname in self._image_loader.image_list:
            status_counts[self._annotation_store.status(fname)] += 1
            ann = self._annotation_store.get(fname)
            if ann:
                ignore_count += len(ann.ignore_regions)
                for box in ann.objects:
                    total_annotations += 1
                    if box.annotation_type == "polygon":
                        polygon_count += 1
                    else:
                        bbox_count += 1
                    class_counts[box.class_name] = class_counts.get(box.class_name, 0) + 1

        lines = [
            f"<b>Images:</b> "
            f"{status_counts[ReviewStatus.HAS_BOXES] + status_counts[ReviewStatus.CLEAN]} finished"
            f" / {total_images} total",
            f"&nbsp;&nbsp;With annotations: {status_counts[ReviewStatus.HAS_BOXES]}",
            f"&nbsp;&nbsp;Checked and clean: {status_counts[ReviewStatus.CLEAN]}",
            f"&nbsp;&nbsp;Draft: {status_counts[ReviewStatus.DRAFT]}",
            f"&nbsp;&nbsp;To do: {status_counts[ReviewStatus.TODO]}",
            f"<b>Annotations:</b> {total_annotations} ({bbox_count} boxes, {polygon_count} polygons)",
            f"<b>Ignore regions:</b> {ignore_count}",
            "",
            "<b>Per-class counts:</b>",
        ]
        if class_counts:
            for cls, cnt in sorted(class_counts.items(), key=lambda x: -x[1]):
                lines.append(f"&nbsp;&nbsp;{cls}: {cnt}")
        else:
            lines.append("&nbsp;&nbsp;(none)")

        QMessageBox.information(
            self.main_window,
            "Annotation Statistics",
            "<br>".join(lines),
        )

    # -- Class management --

    def _on_class_added(self, name: str) -> None:
        name = name.strip()
        if not name:
            self.main_window.show_status_message("Class name cannot be empty")
            return
        if self._class_registry.has_class(name):
            self.main_window.show_status_message(f"Class '{name}' already exists")
            return
        self._class_registry.add_class(name)
        self._refresh_class_panel()
        self._update_project_classes()

    def _on_class_deleted(self, name: str) -> None:
        used = self._photos_using(name)
        # Everything that can stand in the way comes before the question
        if self._yolo_labels_folder and not self._save_pending_edits():
            return
        try:
            self._check_class_removal(name, used)
        except (OSError, ValueError) as e:
            self._warn_class_not_deleted(name, e)
            return

        choice, target = ClassInUseChoice.DELETE, ""
        if used:
            others = [c for c in self._class_registry.classes if c != name]
            dialog = ClassInUseDialog(name, sum(used.values()), len(used), others, self.main_window)
            dialog.exec()
            if dialog.choice == ClassInUseChoice.CANCEL:
                return
            choice, target = dialog.choice, dialog.target
        self._remove_class(name, used, choice, target)

    def _photos_using(self, name: str) -> dict[str, int]:
        """Number of annotations of a class, for each photo that has any."""
        if self._io_router and not self._all_loaded:
            self._load_all_annotations()
        store = self._annotation_store
        return {
            fname: count for fname in store.all_filenames()
            if (count := sum(b.class_name == name for b in store.get(fname).objects))
        }

    def _remove_class(
        self, name: str, used: dict[str, int], choice: ClassInUseChoice, target: str
    ) -> None:
        """Delete a class after moving or deleting its annotations, or change nothing at all."""
        store = self._annotation_store
        before = {fname: store.get(fname).boxes for fname in used}
        for fname in used:
            store.get(fname).boxes = [
                replace(b, class_name=target) if b.class_name == name and not b.ignore else b
                for b in before[fname]
                if b.ignore or b.class_name != name or choice == ClassInUseChoice.MOVE
            ]
            store.mark_dirty(fname)
        try:
            self._remove_class_from_files(name)
        except (OSError, ValueError) as e:
            for fname, boxes in before.items():
                store.get(fname).boxes = boxes
                store.mark_dirty(fname)
            self._autosave.save_now()
            self._warn_class_not_deleted(name, e)
            return

        self._canvas_ctrl.forget_class(name)
        self._class_registry.remove_class(name)
        if self._io_router:
            self._io_router.remove_class(name)
        self._project_config.class_groups.pop(name, None)
        if self._project_config.recently_used_class == name:
            self._project_config.recently_used_class = ""
        for fname in used:
            self._record_in_project(fname)
        self._refresh_class_panel()
        self._update_project_classes()
        self._save_coco_classes()
        self._update_sidebar_statuses()
        current = self._nav_ctrl.current_filename
        if used and current:
            self._on_image_changed(current)

    @property
    def _yolo_labels_folder(self) -> Path | None:
        """The folder with label files, if the format is YOLO and there are any."""
        if self._io_router and self._io_router.format == AnnotationFormat.YOLO:
            folder = self._io_router.annotation_folder()
            return folder if folder.exists() else None
        return None

    def _check_class_removal(self, name: str, used: Iterable[str]) -> None:
        """Raise ValueError if a label file outside the open photos stands in the way."""
        folder, classes = self._yolo_labels_folder, self._class_registry.classes
        if folder:
            YoloIO.plan_class_removal(
                folder, classes.index(name), len(classes), {Path(f).stem for f in used}
            )

    def _remove_class_from_files(self, name: str) -> None:
        """YOLO files hold class numbers, so the classes after this one have to move up."""
        folder, classes = self._yolo_labels_folder, self._class_registry.classes
        if folder:
            self._autosave.save_now()
            if self._annotation_store.dirty_files():
                raise OSError("the changes could not be saved")
            YoloIO.remove_class(folder, classes.index(name), [c for c in classes if c != name])

    def _warn_class_not_deleted(self, name: str, error: Exception) -> None:
        QMessageBox.warning(
            self.main_window, "Class Not Deleted",
            f"\u201c{name}\u201d was not deleted, and no annotation was changed: {error}",
        )

    def _on_class_rename_requested(self, old: str) -> None:
        new, ok = QInputDialog.getText(
            self.main_window, "Rename Class",
            f"New name for \u201c{old}\u201d, on every photo:", text=old,
        )
        new = new.strip()
        if not ok or not new or new == old:
            return
        if not is_valid_class_name(new):
            QMessageBox.warning(self.main_window, "Invalid Name", CLASS_NAME_RULE)
            return
        if self._class_registry.has_class(new):
            self._merge_class(old, new)
        else:
            self._rename_class(old, new)

    def _merge_class(self, name: str, target: str) -> None:
        used = self._photos_using(name)
        if self._yolo_labels_folder and not self._save_pending_edits():
            return
        try:
            self._check_class_removal(name, used)
        except (OSError, ValueError) as e:
            self._warn_class_not_deleted(name, e)
            return
        count = sum(used.values())
        reply = QMessageBox.question(
            self.main_window, "Merge Classes",
            f"There is already a class \u201c{target}\u201d. Merge \u201c{name}\u201d into it?\n\n"
            f"{count} annotation{'' if count == 1 else 's'} on {len(used)} "
            f"photo{'' if len(used) == 1 else 's'} would become \u201c{target}\u201d. "
            "This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._remove_class(name, used, ClassInUseChoice.MOVE, target)

    def _rename_class(self, old: str, new: str) -> None:
        used = self._photos_using(old)
        classes = [new if c == old else c for c in self._class_registry.classes]
        folder = self._yolo_labels_folder
        if folder and (folder / "classes.txt").exists():
            # The label files hold numbers, so the name is only in this file
            try:
                YoloIO.write_classes_txt(classes, folder)
            except OSError as e:
                QMessageBox.warning(
                    self.main_window, "Class Not Renamed",
                    f"\u201c{old}\u201d was not renamed: {e}",
                )
                return
        self._class_registry.rename_class(old, new)
        self._canvas_ctrl.rename_class(old, new)
        self.main_window.sidebar.rename_class(old, new)
        config = self._project_config
        if old in config.class_groups:
            config.class_groups[new] = config.class_groups.pop(old)
        if config.recently_used_class == old:
            config.recently_used_class = new
        if self._io_router:
            self._io_router.rename_class(old, new)
        for fname in used:
            for box in self._annotation_store.get(fname).objects:
                if box.class_name == old:
                    box.class_name = new
            self._annotation_store.mark_dirty(fname)
        if self._autosave:
            self._autosave.save_now()
        self._save_coco_classes()
        self._update_project_classes()
        self._refresh_class_panel()
        self._refresh_box_list()
        self._refresh_labels()
        self.main_window.show_status_message(f"Renamed \u201c{old}\u201d to \u201c{new}\u201d")

    def _on_group_change_requested(self, name: str) -> None:
        groups = self._project_config.class_groups
        existing = sorted({g for g in groups.values() if g})
        current = groups.get(name, "")
        options = ["", *existing]
        group, ok = QInputDialog.getItem(
            self.main_window, "Class Group",
            f"Group for '{name}'. Pick one, type a new name, or leave empty for none:",
            options, options.index(current), True,
        )
        group = group.strip()
        if not ok or group == current:
            return
        groups[name] = group
        self._save_project_config()
        self._refresh_class_panel()
        self._save_coco_classes()

    def _save_coco_classes(self) -> None:
        """Write classes and groups to a COCO file. No photo changed, so autosave would not."""
        if self._io_router and self._io_router.format == AnnotationFormat.COCO and self._all_loaded:
            annotations = self._annotation_store.annotations_to_save()
            if annotations:
                try:
                    self._io_router.save_all(annotations, self._class_registry.classes)
                except OSError as e:
                    self.main_window.show_status_message(f"Saving the classes failed: {e}")

    def _on_active_class_changed(self, name: str) -> None:
        self._canvas_ctrl.set_active_class(name)
        self._project_config.recently_used_class = name

    # -- Toolbar actions --

    def _on_draw_mode_toggled(self, enabled: bool) -> None:
        self.main_window.canvas.set_draw_enabled(enabled)
        if enabled:
            self._canvas_ctrl.set_annotation_mode("bbox")

    def _on_polygon_mode_toggled(self, enabled: bool) -> None:
        self.main_window.canvas.set_draw_enabled(enabled)
        if enabled:
            self._canvas_ctrl.set_annotation_mode("polygon")

    def _ask_for_class(self, default: str, title: str = "Select Class") -> str:
        """Let the user pick a class or type a new one. Empty if cancelled."""
        from alchemyannotate.views.dialogs import ClassSelectDialog

        dialog = ClassSelectDialog(
            self._class_registry.classes, default, self.main_window, title=title
        )
        if dialog.exec() != ClassSelectDialog.DialogCode.Accepted:
            return ""
        name = dialog.selected_class
        if not self._class_registry.has_class(name):
            self._class_registry.add_class(name)
            self._refresh_class_panel()
            self._update_project_classes()
        return name

    def _ask_for_drawing_class(self) -> str:
        name = self._ask_for_class(
            self._canvas_ctrl.active_class or self._project_config.recently_used_class
        )
        if name:
            self._canvas_ctrl.set_active_class(name)
            self._project_config.recently_used_class = name
            self.main_window.class_panel.show_active(name)
        return name

    def _on_polygon_class_prompt_needed(self, points) -> None:
        name = self._ask_for_drawing_class()
        if name:
            self._canvas_ctrl.create_polygon(points, name)

    def _on_class_prompt_needed(self, rect) -> None:
        rect = QRectF(rect)
        name = self._ask_for_drawing_class()
        if name:
            self._canvas_ctrl.create_box(rect, name)

    def _on_box_double_clicked(self, box_id: str) -> None:
        self._canvas_ctrl.select_box(box_id)
        self._on_edit_class_requested()

    def _on_edit_class_requested(self) -> None:
        box_id = self._canvas_ctrl.selected_box_id
        ann = self._annotation_store.get(self._canvas_ctrl.current_filename or "")
        box = next((b for b in ann.boxes if b.id == box_id), None) if ann else None
        if box is None:
            self.main_window.show_status_message("No annotation selected")
            return
        name = self._ask_for_class(box.class_name, "Edit Class")
        if name and (name != box.class_name or box.ignore):
            self._canvas_ctrl.change_box_class(box_id, name)

    # -- Format --

    def _on_format_changed(self, fmt_str: str) -> None:
        new_fmt = AnnotationFormat(fmt_str)
        if not self._io_router:
            return

        old_fmt = self._io_router.format
        if new_fmt == old_fmt:
            return

        # Warn about polygon data loss when switching to VOC
        if new_fmt == AnnotationFormat.VOC:
            has_polygons = False
            for fname in self._image_loader.image_list:
                ann = self._annotation_store.get(fname)
                if ann:
                    if any(b.annotation_type == "polygon" for b in ann.objects):
                        has_polygons = True
                        break
            if has_polygons:
                reply = QMessageBox.warning(
                    self.main_window,
                    "Polygon Data Loss",
                    "Pascal VOC format does not support polygon annotations.\n"
                    "Polygon data will be lost during export.\n\n"
                    "Do you want to continue?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if reply == QMessageBox.StandardButton.No:
                    self.main_window.set_format(old_fmt.value)
                    return

        # YOLO and VOC files have no place for the extra fields of a COCO file
        if old_fmt == AnnotationFormat.COCO and any(
            box.extra
            for ann in self._annotation_store.annotations_to_save().values()
            for box in ann.objects
        ):
            reply = QMessageBox.warning(
                self.main_window,
                "Extra Fields Not Supported",
                "Some annotations have extra fields, such as confidence or notes.\n"
                f"{new_fmt.value.upper()} files cannot store them. They stay in the COCO file,\n"
                "but exporting back to COCO later can overwrite them.\n\n"
                "Do you want to continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.No:
                self.main_window.set_format(old_fmt.value)
                return

        # Write pending changes to the old format before leaving it
        if not self._save_pending_edits():
            self.main_window.set_format(old_fmt.value)
            return

        exported = False  # or started empty: either way there is nothing to read from disk
        if self._annotation_store.annotations_to_save():
            dialog = FormatSwitchDialog(old_fmt.value, new_fmt.value, self.main_window)
            dialog.exec()

            if dialog.choice == FormatSwitchChoice.CANCEL:
                self.main_window.set_format(old_fmt.value)
                return
            elif dialog.choice == FormatSwitchChoice.EXPORT_AND_SWITCH:
                if not self._all_loaded:
                    self._load_all_annotations()
                # Export from memory: re-reading the old files would lose what they can't store
                self._io_router.format = new_fmt
                try:
                    self._io_router.save_all(
                        self._annotation_store.annotations_to_save(), self._class_registry.classes
                    )
                except Exception as e:
                    self._io_router.format = old_fmt
                    self.main_window.set_format(old_fmt.value)
                    self._warn_not_written(e)
                    return
                exported = True
                self.main_window.show_status_message(
                    f"Annotations exported from {old_fmt.value.upper()} to {new_fmt.value.upper()}"
                )
            else:
                # Nothing is carried over, and annotations already in the new format are kept aside
                try:
                    ending = back_up(self._image_loader.folder, [ANNOTATION_FOLDER_NAMES[new_fmt]])
                except OSError as e:
                    self.main_window.set_format(old_fmt.value)
                    self._warn_not_written(e)
                    return
                if (self._image_loader.folder / (ANNOTATION_FOLDER_NAMES[new_fmt] + ending)).exists():
                    self.main_window.show_status_message(
                        f"Older {new_fmt.value.upper()} annotations were kept in "
                        f"{ANNOTATION_FOLDER_NAMES[new_fmt]}{ending}", 10000
                    )
                self._io_router.format = new_fmt
                self._io_router.forget_coco_metadata()
                self._annotation_store.clear()
                self._canvas_ctrl.clear_history()
                self._restore_from_project(self._image_loader.image_list)
                exported = True

        self._io_router.format = new_fmt
        self._project_config.annotation_format = new_fmt.value
        self._save_project_config()

        self._all_loaded = exported
        for fname in self._annotation_store.all_filenames():
            self._record_in_project(fname)
        self._save_project_config()
        current = self._nav_ctrl.current_filename
        if current:
            self._on_image_changed(current)
        self._refresh_class_panel()
        self._update_sidebar_statuses()
        self._warn_about_shared_files()

    # -- Save --

    def _on_save(self) -> None:
        if self._autosave:
            self._autosave.save_now()
            if not self._annotation_store.dirty_files():
                self.main_window.show_status_message("Saved")

    def _on_export_all(self) -> None:
        if not self._io_router:
            return
        all_anns = self._annotation_store.annotations_to_save()
        if all_anns:
            try:
                self._io_router.save_all(all_anns, self._class_registry.classes)
            except Exception as e:
                self._warn_not_written(e)
                return
            self.main_window.show_status_message(
                f"Exported {len(all_anns)} photos in {self._io_router.format.value.upper()} format"
            )
        else:
            self.main_window.show_status_message("No annotations to export")

    def _warn_not_written(self, error: Exception) -> None:
        QMessageBox.warning(
            self.main_window, "Export Failed", f"The annotations could not be written: {error}"
        )

    # -- Helpers --

    def _refresh_class_panel(self) -> None:
        classes = [
            (
                name,
                self._class_registry.get_color(name),
                self._project_config.class_groups.get(name, ""),
            )
            for name in self._class_registry.classes
        ]
        self.main_window.class_panel.set_classes(classes)
        self.main_window.class_panel.show_active(self._canvas_ctrl.active_class)
        self.main_window.box_list_panel.set_classes(self._class_registry.classes)
        self.main_window.sidebar.set_classes(self._class_registry.classes)

    def _refresh_box_list(self) -> None:
        filename = self._nav_ctrl.current_filename
        if not filename:
            self.main_window.box_list_panel.set_boxes([])
            return
        ann = self._annotation_store.get(filename)
        if not ann:
            self.main_window.box_list_panel.set_boxes([])
            return
        boxes = [{**b.to_dict(), "confidence": b.confidence} for b in ann.boxes]
        self.main_window.box_list_panel.set_boxes(boxes)
        self.main_window.box_list_panel.select_box(self._canvas_ctrl.selected_box_id)

    def _update_sidebar_statuses(self) -> None:
        for fname in self._image_loader.image_list:
            self.main_window.sidebar.update_status(fname, self._annotation_store.status(fname))

    def _refresh_current_status(self) -> None:
        """Show the current photo's status and record it in the project file."""
        filename = self._nav_ctrl.current_filename
        if not filename:
            return
        status = self._annotation_store.status(filename)
        self.main_window.sidebar.update_status(filename, status)
        self.main_window.set_review_state(
            clean=status == ReviewStatus.CLEAN, draft=status == ReviewStatus.DRAFT
        )
        if self._record_in_project(filename):
            self._save_project_config()

    def _update_project_classes(self) -> None:
        self._project_config.class_list = self._class_registry.classes
        self._save_project_config()

    def _save_project_config(self) -> None:
        folder = self._image_loader.folder
        if folder:
            self._project_config.save(folder / PROJECT_FILENAME)
