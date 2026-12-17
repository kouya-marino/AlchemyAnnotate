"""Filter, import, drafts, class groups, ignore regions and training export."""
import json
import struct

import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QImage, QImageIOHandler, QImageReader
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from alchemyannotate.controllers import app_controller as module
from alchemyannotate.services.importer import (
    ImportFileError,
    NeedsReferenceError,
    match_photos,
    read_coco_file,
)
from alchemyannotate.services.io_coco import IGNORE_KEY
from alchemyannotate.services.training_export import ExportOptions
from alchemyannotate.utils.constants import AnnotationFormat, ReviewStatus
from alchemyannotate.views.dialogs import ImportConflict, ImportDialog, TrainingExportDialog

from tests.test_review_status import (  # noqa: F401  (fixtures)
    STATUS_KEY, _read_coco, _status, _visit, _write_coco, folder, open_app,
)


def _predictions(path, *entries, size=(100, 80), **overrides):
    """A prediction file; each entry is (photo, class, score or None for no detection)."""
    photos = list(dict.fromkeys(e[0] for e in entries))
    classes = list(dict.fromkeys(e[1] for e in entries if e[1]))
    data = {
        "images": [
            {"id": i, "file_name": p, "width": size[0], "height": size[1]}
            for i, p in enumerate(photos)
        ],
        "categories": [{"id": i + 1, "name": c} for i, c in enumerate(classes)],
        "annotations": [
            {"id": i, "image_id": photos.index(p), "category_id": classes.index(c) + 1,
             "bbox": [30, 30, 10, 10], "score": score}
            for i, (p, c, score) in enumerate(entries) if c
        ],
        **overrides,
    }
    path.write_text(json.dumps(data))
    return path


@pytest.fixture
def do_import(monkeypatch, tmp_path):
    """Import a file through the menu handler, answering the dialog."""
    def _do(app, path, conflict=ImportConflict.KEEP, predictions=None):
        seen = {}

        class Dialog(ImportDialog):
            def __init__(self, summary, is_predictions, conflict_count, parent=None):
                super().__init__(summary, is_predictions, conflict_count, parent)
                seen.update(summary="\n".join(summary), conflicts=conflict_count)
                if predictions is not None:
                    self._predictions.setChecked(predictions)
                for button in self._group.buttons():
                    button.setChecked(button.property("choice") == conflict.value)

            def exec(self):
                return self.DialogCode.Accepted

        monkeypatch.setattr(module, "ImportDialog", Dialog)
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(path), ""))
        monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(path))
        app._on_import_yolo() if path.is_dir() else app._on_import_coco()
        return seen
    return _do


# -- Drafts --

def test_predictions_are_drafts_until_approved(open_app, folder, do_import):
    app = open_app("coco")
    do_import(app, _predictions(folder / "p.json", ("x/a.png", "cat", 0.4), ("b.png", None, None)))
    assert _status(app, "a.png") == ReviewStatus.DRAFT
    assert _status(app, "b.png") == ReviewStatus.TODO  # nothing found is not a human check

    app._canvas_ctrl.create_box(QRectF(1, 1, 5, 5), "cat")
    assert _status(app, "a.png") == ReviewStatus.DRAFT  # editing does not approve
    app._on_save()
    assert [i[STATUS_KEY] for i in _read_coco(folder)["images"]] == ["draft"]

    app = open_app()
    assert _status(app, "a.png") == ReviewStatus.DRAFT
    app._on_approve_requested()
    app._on_save()
    assert _status(open_app(), "a.png") == ReviewStatus.HAS_BOXES
    assert _read_coco(folder)["annotations"][0]["score"] == 0.4


def test_approving_a_draft_with_nothing_left_marks_it_clean(open_app, folder, do_import):
    app = open_app("coco")
    do_import(app, _predictions(folder / "p.json", ("a.png", "cat", 0.4)))
    app._canvas_ctrl._selected_box_id = app._annotation_store.get("a.png").boxes[0].id
    app._canvas_ctrl.delete_selected()
    assert _status(app, "a.png") == ReviewStatus.DRAFT
    app._on_approve_requested()
    assert _status(app, "a.png") == ReviewStatus.CLEAN


def test_draft_status_survives_in_yolo(open_app, folder, do_import):
    app = open_app("yolo")
    seen = do_import(app, _predictions(folder / "p.json", ("a.png", "cat", 0.4)))
    assert "can't store confidence" in seen["summary"]
    app._on_save()
    assert _status(open_app(), "a.png") == ReviewStatus.DRAFT


# -- Import --

@pytest.mark.parametrize("conflict, boxes, status", [
    (ImportConflict.KEEP, ["mine"], ReviewStatus.HAS_BOXES),
    (ImportConflict.ADD, ["mine", "cat"], ReviewStatus.DRAFT),
    (ImportConflict.REPLACE, ["cat"], ReviewStatus.DRAFT),
])
def test_import_conflicts(open_app, folder, do_import, conflict, boxes, status):
    app = open_app("coco")
    app._canvas_ctrl.create_box(QRectF(1, 1, 5, 5), "mine")
    app._canvas_ctrl.create_box(QRectF(60, 60, 9, 9), "", ignore=True)
    path = _predictions(folder / "p.json", ("a.png", "cat", 0.4), ("b.png", "cat", 0.6))
    seen = do_import(app, path, conflict)
    ann = app._annotation_store.get("a.png")
    assert seen["conflicts"] == 1
    assert [b.class_name for b in ann.objects] == boxes
    assert len(ann.ignore_regions) == 1
    assert ann.status == status
    assert _status(app, "b.png") == ReviewStatus.DRAFT


def test_import_never_unmarks_a_clean_photo_when_keeping(open_app, folder, do_import):
    app = open_app("coco")
    app._on_checked_clean_requested()
    do_import(app, _predictions(folder / "p.json", ("a.png", "cat", 0.4), ("b.png", "cat", 0.4)))
    assert _status(app, "a.png") == ReviewStatus.CLEAN


def test_import_skips_photos_it_cannot_place(open_app, folder, do_import):
    app = open_app("coco")
    path = _predictions(folder / "p.json", ("zzz.png", "cat", 0.4), ("a.png", "cat", 0.4))
    assert "not in this folder: 1 (zzz.png)" in do_import(app, path)["summary"]

    # A rotated photo has its sides swapped
    rotated = read_coco_file(_predictions(folder / "r.json", ("a.png", "cat", 0.4), size=(80, 100)))
    result = match_photos(rotated, ["a.png"], lambda _: (100, 80))
    assert (result.matched, result.wrong_size) == ({}, ["a.png"])

    twice = read_coco_file(_predictions(folder / "t.json", ("1/a.png", "cat", 0.4), ("2/a.png", "cat", 0.4)))
    result = match_photos(twice, ["a.png"], lambda _: (100, 80))
    assert (result.matched, len(result.ambiguous)) == ({}, 2)


def test_annotation_import_keeps_statuses_and_groups(open_app, folder, do_import, tmp_path):
    other = tmp_path / "elsewhere"
    other.mkdir()
    _write_coco(other, images=[
        {"id": 1, "file_name": "a.png", "width": 100, "height": 80},
        {"id": 2, "file_name": "b.png", "width": 100, "height": 80, STATUS_KEY: "clean"},
        {"id": 3, "file_name": "c.png", "width": 100, "height": 80},
    ])
    app = open_app("coco")
    do_import(app, other / "annotations_coco" / "annotations.json", predictions=False)
    assert [_status(app, f"{n}.png").value for n in "abc"] == ["has_boxes", "clean", "todo"]
    assert app._project_config.class_groups == {"cat": "animal", "dog": "animal"}
    assert len(app._annotation_store.annotations_to_save()) == 3


def test_coco_results_list_needs_its_dataset(folder):
    dataset = _predictions(folder / "d.json", ("a.png", "cat", 0.1))
    results = folder / "results.json"
    results.write_text(json.dumps(
        [{"image_id": 0, "category_id": 1, "bbox": [1, 2, 3, 4], "score": 0.9}]
    ))
    with pytest.raises(NeedsReferenceError):
        read_coco_file(results)
    box = read_coco_file(results, dataset).annotations["a.png"].boxes[0]
    assert (box.class_name, box.confidence, box.xmax) == ("cat", 0.9, 4)


@pytest.mark.parametrize("content", ["not json", "{}", '{"images": [{"id": 1}]}', '"text"', "[]"])
def test_unusable_files_give_a_readable_error(folder, content):
    path = folder / "bad.json"
    path.write_text(content)
    with pytest.raises(ImportFileError):
        read_coco_file(path)


def test_yolo_predictions_folder(open_app, folder, do_import, tmp_path):
    labels = tmp_path / "run" / "labels"
    labels.mkdir(parents=True)
    (labels / "a.txt").write_text("1 0.5 0.5 0.2 0.2 0.33\n")
    (tmp_path / "run" / "classes.txt").write_text("bird\ndog\n")
    app = open_app("coco")
    do_import(app, labels)
    box = app._annotation_store.get("a.png").boxes[0]
    assert (box.class_name, box.confidence) == ("dog", 0.33)
    assert _status(app, "a.png") == ReviewStatus.DRAFT


# -- Filter --

def test_filter_and_navigation(open_app, folder, do_import):
    app = open_app("coco")
    do_import(app, _predictions(folder / "p.json", ("a.png", "cat", 0.9), ("c.png", "bird", 0.2)))
    sidebar = app.main_window.sidebar

    def shown():
        return [sidebar._list.item(i).text() for i in range(3) if not sidebar._list.item(i).isHidden()]

    sidebar._status_filter.setCurrentIndex(sidebar._status_filter.findText("Draft"))
    assert shown() == ["a.png", "c.png"]
    app._nav_ctrl.go_next()
    assert app._nav_ctrl.current_filename == "c.png"  # b.png is skipped

    # An approved photo stays until the next move, then leaves the list
    app._on_approve_requested()
    assert shown() == ["a.png", "c.png"]
    app._nav_ctrl.go_prev()
    assert shown() == ["a.png"]

    sidebar.reset_filter()
    sidebar._confidence_check.setChecked(True)
    assert shown() == ["c.png"]
    assert app._nav_ctrl.current_filename == "c.png"
    sidebar._class_filter.setCurrentIndex(sidebar._class_filter.findData("cat"))
    assert shown() == []  # cat is confident, and the doubtful box is bird

    app._open_folder(folder)
    assert len(shown()) == 3


# -- Ignore regions --

def test_ignore_region_does_not_count_as_annotation(open_app, folder):
    app = open_app("coco")
    app._canvas_ctrl.set_ignore_mode(True)
    app._canvas_ctrl._on_box_drawn(QRectF(10, 10, 20, 20))
    assert _status(app, "a.png") == ReviewStatus.TODO
    app._on_checked_clean_requested()
    app._canvas_ctrl._on_polygon_drawn([QPointF(50, 50), QPointF(60, 50), QPointF(60, 60)])
    app._on_save()

    data = _read_coco(folder)
    assert data["images"][0][STATUS_KEY] == "clean"
    assert [(a["iscrowd"], a[IGNORE_KEY]) for a in data["annotations"]] == [(1, True)] * 2
    assert [c["name"] for c in data["categories"]] == ["cat"]  # no extra class

    ann = open_app()._annotation_store.get("a.png")
    assert (ann.status, len(ann.ignore_regions), ann.objects) == (ReviewStatus.CLEAN, 2, [])


@pytest.mark.parametrize("fmt", ["yolo", "voc"])
def test_ignore_regions_survive_formats_that_cannot_hold_them(open_app, folder, fmt, monkeypatch):
    app = open_app(fmt)
    app._canvas_ctrl.create_box(QRectF(10, 10, 20, 20), "", ignore=True)
    app._canvas_ctrl.create_box(QRectF(40, 40, 20, 20), "cat")
    app._on_save()
    for choice in ("LOAD_EXISTING", "CANCEL"):
        dialog = module.AnnotationDetectedDialog
        monkeypatch.setattr(dialog, "choice", getattr(module.AnnotationDetectedChoice, choice))
        ann = open_app()._annotation_store.get("a.png")
        assert (len(ann.ignore_regions), [b.class_name for b in ann.objects]) == (1, ["cat"])


def test_crowd_annotations_from_other_tools_stay_boxes(open_app, folder):
    _write_coco(folder, annotations=[
        {"id": 1, "image_id": 1, "category_id": 1, "bbox": [0, 0, 9, 9], "iscrowd": 1},
    ])
    app = open_app("coco")
    assert len(app._annotation_store.get("a.png").objects) == 1


# -- Groups and training export --

@pytest.fixture
def export(monkeypatch, tmp_path):
    def _do(app, **options):
        target = tmp_path / "out"
        target.mkdir(exist_ok=True)
        before = set(target.iterdir())

        class Dialog(TrainingExportDialog):
            def exec(self):
                return self.DialogCode.Accepted

            options = property(lambda self: ExportOptions(**chosen))

        chosen = options
        monkeypatch.setattr(module, "TrainingExportDialog", Dialog)
        monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(target))
        monkeypatch.setattr(QMessageBox, "information", lambda *a: None)
        app._on_export_training()
        (created,) = set(target.iterdir()) - before
        return created
    return _do


def _labelled_app(open_app, folder):
    """a: bird and cat plus an ignore region, b: clean, c: opened only but listed as to do."""
    _write_coco(folder, annotations=[], categories=[], images=[
        {"id": 3, "file_name": "c.png", "width": 100, "height": 80},
    ])
    app = open_app("coco")
    for name in ("bird", "cat", "car"):
        app._on_class_added(name)
    app._canvas_ctrl.create_box(QRectF(50, 50, 10, 10), "bird")
    app._canvas_ctrl.create_box(QRectF(70, 50, 10, 10), "car")
    app._canvas_ctrl.create_box(QRectF(10, 10, 20, 20), "", ignore=True)
    _visit(app, "b.png")
    app._on_checked_clean_requested()
    app._project_config.class_groups.update(bird="animal", cat="animal")
    app._on_save()
    return app


def test_set_group_is_saved_at_once(open_app, folder, monkeypatch):
    _write_coco(folder)
    app = open_app("coco")
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a: ("vehicle", True))
    app._on_group_change_requested("cat")
    assert {c["name"]: c["supercategory"] for c in _read_coco(folder)["categories"]} == {
        "cat": "vehicle", "dog": "animal",
    }
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a: ("", True))
    app._on_group_change_requested("cat")
    assert open_app()._project_config.class_groups == {"cat": "", "dog": "animal"}


def test_export_groups_to_coco(open_app, folder, export):
    app = _labelled_app(open_app, folder)
    working = (folder / "annotations_coco" / "annotations.json").read_text()
    out = export(app, use_groups=True, include_unfinished=True)
    data = json.loads((out / "annotations.json").read_text())

    assert [c["name"] for c in data["categories"]] == ["animal", "car"]
    names = {c["id"]: c["name"] for c in data["categories"]}
    assert [names[a["category_id"]] for a in data["annotations"] if not a["iscrowd"]] == ["animal", "car"]
    # One crowd region per class, since evaluation ignores per class
    assert [names[a["category_id"]] for a in data["annotations"] if a["iscrowd"]] == ["animal", "car"]
    assert {i["file_name"]: i[STATUS_KEY] for i in data["images"]} == {
        "a.png": "has_boxes", "b.png": "clean", "c.png": "todo",
    }
    assert (folder / "annotations_coco" / "annotations.json").read_text() == working
    assert app._annotation_store.get("a.png").objects[0].class_name == "bird"
    assert export(app, use_groups=True) != out  # never overwrites


def test_coco_export_leaves_out_unfinished_photos_by_default(open_app, folder, export, do_import):
    app = open_app("coco")
    app._on_checked_clean_requested()
    do_import(app, _predictions(folder / "p.json", ("b.png", "cat", 0.4)))
    data = json.loads((export(app) / "annotations.json").read_text())
    assert [i["file_name"] for i in data["images"]] == ["a.png"]
    assert data["annotations"] == []


def test_export_yolo_with_painted_photos(open_app, folder, export):
    app = _labelled_app(open_app, folder)
    original = (folder / "a.png").read_bytes()
    out = export(app, format=AnnotationFormat.YOLO, use_groups=True, copy_photos=True)

    assert (out / "classes.txt").read_text().split() == ["animal", "car"]
    assert [line.split()[0] for line in (out / "labels" / "a.txt").read_text().splitlines()] == ["0", "1"]
    assert (out / "labels" / "b.txt").read_text() == ""
    assert sorted(p.name for p in (out / "images").iterdir()) == ["a.png", "b.png"]  # c is to do

    image = QImage(str(out / "images" / "a.png"))
    assert image.pixelColor(20, 20) == QColor(128, 128, 128)
    assert image.pixelColor(9, 20) == image.pixelColor(30, 20) == QColor("white")
    assert (folder / "a.png").read_bytes() == original
    assert (out / "images" / "b.png").read_bytes() == (folder / "b.png").read_bytes()


NO_ROTATION = QImageIOHandler.Transformation.TransformationNone


def _add_rotation_tag(path):
    """Insert an EXIF block saying "rotate 90 degrees", as phones write it."""
    entry = struct.pack("<HHIHH", 0x112, 3, 1, 6, 0)
    exif = b"Exif\0\0II*\0\x08\0\0\0" + struct.pack("<H", 1) + entry + b"\0" * 4
    data = path.read_bytes()
    path.write_bytes(data[:2] + b"\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif + data[2:])


def test_export_paints_palette_images_and_drops_rotation_tags(open_app, folder, export):
    image = QImage(100, 80, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    image.convertToFormat(QImage.Format.Format_Indexed8).save(str(folder / "a.png"))
    image.save(str(folder / "r.jpg"))
    _add_rotation_tag(folder / "r.jpg")
    assert QImageReader(str(folder / "r.jpg")).transformation() != NO_ROTATION

    app = open_app("coco")
    app._canvas_ctrl.create_box(QRectF(10, 10, 20, 20), "", ignore=True)
    app._on_checked_clean_requested()
    _visit(app, "r.jpg")
    app._on_checked_clean_requested()
    out = export(app, copy_photos=True)
    assert QImage(str(out / "images" / "a.png")).pixelColor(20, 20) == QColor(128, 128, 128)

    reader = QImageReader(str(out / "images" / "r.jpg"))
    assert reader.transformation() == NO_ROTATION
    assert (reader.size().width(), reader.size().height()) == (100, 80)


def test_export_copies_photos_by_default_if_one_has_a_rotation_tag(open_app, folder, monkeypatch, tmp_path):
    image = QImage(100, 80, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    for name in ("r.jpg", "s.jpg"):
        image.save(str(folder / name))
        _add_rotation_tag(folder / name)
    seen = []

    class Dialog(TrainingExportDialog):
        def exec(self):
            seen.append((self.options.copy_photos, self._rotation_note.text()))
            return self.DialogCode.Accepted

    monkeypatch.setattr(module, "TrainingExportDialog", Dialog)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(tmp_path / "out"))
    monkeypatch.setattr(QMessageBox, "information", lambda *a: None)
    app = open_app("coco")
    app._on_checked_clean_requested()
    app._on_export_training()
    _visit(app, "r.jpg")
    app._on_checked_clean_requested()
    app._on_export_training()  # s.jpg has the tag too, but is not finished
    assert [copied for copied, _ in seen] == [False, True]
    assert seen[1][1].startswith("1 photo has")
    copy = tmp_path / "out" / "training_coco_subclasses_2" / "images" / "r.jpg"
    assert QImageReader(str(copy)).transformation() == NO_ROTATION


def test_export_dialog_warns_about_rotated_photos(open_app):
    dialog = TrainingExportDialog(AnnotationFormat.COCO, 5, 2, "", False, 2, 1)
    assert dialog.options.copy_photos and "wrong place" not in dialog._rotation_note.text()
    dialog._copy.setChecked(False)
    assert "wrong place" in dialog._rotation_note.text()
    dialog._unfinished.setChecked(True)
    assert "3 photos" in dialog._rotation_note.text()
    assert not dialog.options.copy_photos  # the user's choice stays

    dialog = TrainingExportDialog(AnnotationFormat.COCO, 5, 2, "", False, 0, 1)
    assert not dialog.options.copy_photos and dialog._rotation_note.isHidden()
    dialog._unfinished.setChecked(True)
    assert dialog.options.copy_photos and not dialog._rotation_note.isHidden()


def test_export_dialog_explains_the_limits(open_app):
    dialog = TrainingExportDialog(AnnotationFormat.COCO, 2, 1, "", True)
    assert not dialog._groups.isEnabled()
    assert not dialog.options.include_unfinished
    assert "iscrowd" in dialog._note.text()
    dialog._format.setCurrentIndex(dialog._format.findData("yolo"))
    assert not dialog._unfinished.isEnabled()
    dialog._copy.setChecked(True)
    assert dialog._note.text() == ""


def test_import_reminds_about_drafts_without_confidence():
    dialog = ImportDialog(["summary"], False, 0)
    assert not dialog._reminder.isHidden()
    dialog._predictions.setChecked(True)
    assert dialog._reminder.isHidden()
    dialog._predictions.setChecked(False)
    assert not dialog._reminder.isHidden()

    # With confidence values the box is ticked already, so there is nothing to remind about
    dialog = ImportDialog(["summary"], True, 0)
    assert dialog.is_predictions and dialog._reminder.isHidden()
