"""Review status and extra fields, driven through the real app controller."""
import json
import sys

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QMessageBox

from alchemyannotate.controllers import app_controller as module
from alchemyannotate.controllers.app_controller import AppController
from alchemyannotate.utils.constants import ReviewStatus
from alchemyannotate.views.dialogs import AnnotationDetectedChoice, FormatSwitchChoice

_app = QApplication.instance() or QApplication(sys.argv)

STATUS_KEY = "alchemyannotate_status"


class _Dialog:
    """Stands in for a modal dialog and answers with a fixed choice."""

    def __init__(self, choice):
        self.choice = choice

    def __call__(self, *args):
        return self

    def exec(self):
        return 1


@pytest.fixture
def folder(tmp_path):
    _add_images(tmp_path, "a.png", "b.png", "c.png")
    return tmp_path


@pytest.fixture
def open_app(monkeypatch, folder):
    monkeypatch.setattr(
        module, "AnnotationDetectedDialog", _Dialog(AnnotationDetectedChoice.LOAD_EXISTING)
    )
    monkeypatch.setattr(
        module, "FormatSwitchDialog", _Dialog(FormatSwitchChoice.EXPORT_AND_SWITCH)
    )
    monkeypatch.setattr(
        QMessageBox, "warning", lambda *a, **k: QMessageBox.StandardButton.Yes
    )

    def _open(fmt=None):
        project = folder / "alchemyannotate_project.json"
        if fmt:
            project.write_text(json.dumps({"annotation_format": fmt, "class_list": ["cat"]}))
        app = AppController()
        app._open_folder(folder)
        return app

    return _open


def _coco_path(folder):
    return folder / "annotations_coco" / "annotations.json"


def _add_images(folder, *names):
    for name in names:
        image = QImage(100, 80, QImage.Format.Format_RGB32)
        image.fill(QColor("white"))
        image.save(str(folder / name))


def _read_coco(folder):
    return json.loads(_coco_path(folder).read_text())


def _write_coco(folder, **overrides):
    data = {
        "info": {"description": "draft run 3"},
        "images": [
            {"id": 1, "file_name": "a.png", "width": 100, "height": 80, "camera": "left"},
            {"id": 2, "file_name": "b.png", "width": 100, "height": 80},
        ],
        "annotations": [
            {"id": 1, "image_id": 1, "category_id": 1, "bbox": [10, 10, 20, 20],
             "score": 0.42, "note": "check edge", "iscrowd": 0},
        ],
        "categories": [
            {"id": 1, "name": "cat", "supercategory": "animal"},
            {"id": 2, "name": "dog", "supercategory": "animal"},
        ],
        **overrides,
    }
    _coco_path(folder).parent.mkdir(exist_ok=True)
    _coco_path(folder).write_text(json.dumps(data))


def _status(app, name):
    return app._annotation_store.status(name)


def _visit(app, *names):
    for name in names:
        app._nav_ctrl.go_to_image(name)


def test_clean_photo_is_saved_but_opened_photo_is_not(open_app, folder):
    app = open_app("coco")
    _visit(app, "b.png", "c.png", "a.png")
    app._on_checked_clean_requested()
    app._on_save()

    images = _read_coco(folder)["images"]
    assert [(i["file_name"], i[STATUS_KEY]) for i in images] == [("a.png", "clean")]
    assert (images[0]["width"], images[0]["height"]) == (100, 80)

    app._on_export_all()
    assert len(_read_coco(folder)["images"]) == 1


@pytest.mark.parametrize("fmt", ["yolo", "voc", "coco"])
def test_clean_mark_survives_reopening(open_app, folder, fmt):
    app = open_app(fmt)
    app._on_checked_clean_requested()
    app._on_save()

    app = open_app()
    assert _status(app, "a.png") == ReviewStatus.CLEAN
    assert _status(app, "b.png") == ReviewStatus.TODO
    assert app.main_window._clean_action.isChecked()


def test_clean_mark_toggles_off_and_stays_off(open_app, folder):
    app = open_app("coco")
    app._on_checked_clean_requested()
    app._on_save()
    app._on_checked_clean_requested()
    # Not saved: the COCO file still says clean, the project file knows better
    app = open_app()
    assert _status(app, "a.png") == ReviewStatus.TODO


def test_photo_with_boxes_cannot_be_marked_clean(open_app, folder):
    app = open_app("coco")
    app._canvas_ctrl.create_box(QRectF(10, 10, 20, 20), "cat")
    app._on_checked_clean_requested()
    assert _status(app, "a.png") == ReviewStatus.HAS_BOXES
    assert not app.main_window._clean_action.isChecked()


def test_adding_a_box_withdraws_the_clean_mark(open_app, folder):
    app = open_app("coco")
    app._on_checked_clean_requested()
    app._canvas_ctrl.create_box(QRectF(10, 10, 20, 20), "cat")
    assert _status(app, "a.png") == ReviewStatus.HAS_BOXES
    app._canvas_ctrl.delete_selected()
    assert _status(app, "a.png") == ReviewStatus.TODO


def test_imported_photo_without_boxes_stays_listed_as_todo(open_app, folder):
    _write_coco(folder)
    app = open_app("coco")
    assert _status(app, "b.png") == ReviewStatus.TODO
    app._on_export_all()
    statuses = {i["file_name"]: i[STATUS_KEY] for i in _read_coco(folder)["images"]}
    assert statuses == {"a.png": "has_boxes", "b.png": "todo"}


def test_extra_fields_survive_edit_undo_and_save(open_app, folder):
    _write_coco(folder)
    app = open_app("coco")
    box_id = app._annotation_store.get("a.png").boxes[0].id
    app._canvas_ctrl._on_box_geometry_changed(box_id, QRectF(5, 5, 30, 30))
    app._on_undo()
    app._on_redo()
    app._on_save()

    data = _read_coco(folder)
    ann = data["annotations"][0]
    assert (ann["score"], ann["note"], ann["bbox"]) == (0.42, "check edge", [5, 5, 30, 30])
    assert data["images"][0]["camera"] == "left"
    assert data["info"] == {"description": "draft run 3"}
    assert [(c["name"], c["supercategory"]) for c in data["categories"]] == [
        ("cat", "animal"), ("dog", "animal"),
    ]


def test_draft_confidence_is_shown_in_the_list(open_app, folder):
    _write_coco(folder)
    app = open_app("coco")
    item = app.main_window.box_list_panel._list.item(0)
    assert "[0.42]" in item.text()
    assert "note: check edge" in item.toolTip()


def test_deleting_all_drafts_then_marking_clean(open_app, folder):
    _write_coco(folder)
    app = open_app("coco")
    app._canvas_ctrl._selected_box_id = app._annotation_store.get("a.png").boxes[0].id
    app._canvas_ctrl.delete_selected()
    # Leaving and returning before autosave must not bring the box back
    _visit(app, "b.png", "a.png")
    assert _status(app, "a.png") == ReviewStatus.TODO
    app._on_checked_clean_requested()
    app._on_save()
    assert _status(open_app(), "a.png") == ReviewStatus.CLEAN


def test_not_loading_coco_does_not_drop_other_photos(open_app, folder, monkeypatch):
    _write_coco(folder)
    monkeypatch.setattr(
        module, "AnnotationDetectedDialog", _Dialog(AnnotationDetectedChoice.CANCEL)
    )
    app = open_app("coco")
    _visit(app, "c.png")
    app._canvas_ctrl.create_box(QRectF(1, 1, 5, 5), "cat")
    app._on_save()
    assert {i["file_name"] for i in _read_coco(folder)["images"]} == {"a.png", "b.png", "c.png"}


def test_format_round_trip_keeps_clean_marks_and_extras(open_app, folder):
    _write_coco(folder)
    app = open_app("coco")
    _visit(app, "c.png")
    app._on_checked_clean_requested()
    app._on_format_changed("yolo")
    assert (folder / "annotations_yolo" / "c.txt").read_text() == ""
    assert len((folder / "annotations_yolo" / "a.txt").read_text().split()) == 5

    app._on_format_changed("coco")
    data = _read_coco(folder)
    assert {i["file_name"]: i[STATUS_KEY] for i in data["images"]}["c.png"] == "clean"
    assert data["annotations"][0]["score"] == 0.42
    assert data["info"] == {"description": "draft run 3"}


def test_declining_the_extra_fields_warning_keeps_coco(open_app, folder, monkeypatch):
    _write_coco(folder)
    app = open_app("coco")
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.StandardButton.No)
    app._on_format_changed("yolo")
    assert app._io_router.format.value == "coco"
    assert not (folder / "annotations_yolo").exists()


def test_statistics_count_clean_photos_as_finished(open_app, folder, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a: shown.append(a[2]))
    app = open_app("coco")
    app._on_checked_clean_requested()
    app._on_show_stats()
    assert "1 finished / 3 total" in shown[0]
    assert "To do: 2" in shown[0]


RLE = {"size": [80, 100], "counts": "abc"}
TWO_PARTS = [[0, 0, 3, 0, 3, 3], [5, 5, 9, 5, 9, 9]]


def test_masks_the_app_cannot_edit_are_kept_until_the_box_changes(open_app, folder):
    _write_coco(folder, annotations=[
        {"id": 1, "image_id": 1, "category_id": 1, "bbox": [0, 0, 9, 9], "area": 12,
         "iscrowd": 1, "segmentation": RLE},
        {"id": 2, "image_id": 1, "category_id": 1, "bbox": [0, 0, 9, 9], "area": 12.5,
         "segmentation": TWO_PARTS},
    ])
    app = open_app("coco")
    app._on_export_all()
    first, second = _read_coco(folder)["annotations"]
    assert (first["segmentation"], first["iscrowd"], first["area"]) == (RLE, 1, 12)
    assert (second["segmentation"], second["area"]) == (TWO_PARTS, 12.5)

    box_id = app._annotation_store.get("a.png").boxes[0].id
    app._canvas_ctrl._on_box_geometry_changed(box_id, QRectF(0, 0, 20, 20))
    app._on_save()
    first = _read_coco(folder)["annotations"][0]
    assert (first["segmentation"], first["area"]) == ([], 400)

    app._on_undo()
    app._on_save()
    assert _read_coco(folder)["annotations"][0]["segmentation"] == RLE


def test_second_folder_is_loaded_before_it_is_saved(open_app, folder, monkeypatch):
    app = open_app("coco")
    second = folder / "second"
    second.mkdir()
    _add_images(second, "a.png", "b.png", "c.png")
    _write_coco(second)
    (second / "alchemyannotate_project.json").write_text('{"annotation_format": "coco"}')
    monkeypatch.setattr(
        module, "AnnotationDetectedDialog", _Dialog(AnnotationDetectedChoice.CANCEL)
    )
    app._open_folder(second)
    assert _status(app, "a.png") == ReviewStatus.HAS_BOXES
    _visit(app, "c.png")
    app._on_checked_clean_requested()
    app._on_save()
    data = _read_coco(second)
    assert {i["file_name"] for i in data["images"]} == {"a.png", "b.png", "c.png"}
    assert len(data["annotations"]) == 1


def test_clean_marks_from_a_coco_file_reach_yolo(open_app, folder):
    _write_coco(folder, images=[
        {"id": 1, "file_name": "a.png", "width": 100, "height": 80},
        {"id": 2, "file_name": "b.png", "width": 100, "height": 80, STATUS_KEY: "clean"},
    ])
    app = open_app("coco")
    app._on_format_changed("yolo")
    assert _status(open_app(), "b.png") == ReviewStatus.CLEAN
