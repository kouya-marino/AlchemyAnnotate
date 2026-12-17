"""Undo across photos and folders, and edits made just before leaving a folder or quitting."""
import json

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtWidgets import QMessageBox

from alchemyannotate.utils.constants import ReviewStatus

from tests.test_review_status import (  # noqa: F401  (fixtures)
    _add_images, _read_coco, _status, _visit, folder, open_app,
)

BOX = QRectF(10, 10, 20, 20)


def _shown(app):
    return set(app.main_window.canvas._box_items)


def _stored(app, name):
    return {b.id for b in app._annotation_store.get(name).boxes}


def _draw(app, name):
    _visit(app, name)
    app._canvas_ctrl.create_box(BOX, "cat")
    return app._canvas_ctrl.selected_box_id


def _annotated(folder):
    data = _read_coco(folder)
    names = {i["id"]: i["file_name"] for i in data["images"]}
    return sorted(names[a["image_id"]] for a in data["annotations"])


@pytest.fixture
def other_folder(tmp_path_factory):
    path = tmp_path_factory.mktemp("other")
    _add_images(path, "a.png", "z.png")
    return path


@pytest.fixture
def answers(monkeypatch):
    """Records the save warning and answers it."""
    asked = []

    def _answer(button):
        monkeypatch.setattr(
            QMessageBox, "warning", lambda *a, **k: asked.append(a[2]) or button
        )
        return asked
    return _answer


# -- Undo and redo on a photo that is not shown --

def test_undo_and_redo_delete_on_another_photo(open_app):
    app = open_app("coco")
    box = _draw(app, "a.png")
    app._canvas_ctrl.delete_selected()
    _visit(app, "b.png")

    app._on_undo()
    assert _shown(app) == set()
    assert _stored(app, "a.png") == {box}
    app._on_redo()
    assert _shown(app) == set()
    assert _stored(app, "a.png") == set()


def test_redo_create_on_another_photo(open_app):
    app = open_app("coco")
    box = _draw(app, "a.png")
    app._on_undo()
    _visit(app, "b.png")
    app._on_redo()
    assert _shown(app) == set()
    _visit(app, "a.png")
    assert _shown(app) == {box}


def test_undo_change_on_another_photo(open_app):
    app = open_app("coco")
    box = _draw(app, "a.png")
    app._canvas_ctrl._on_box_geometry_changed(box, QRectF(30, 30, 10, 10))
    _visit(app, "b.png")
    app._on_undo()
    assert _shown(app) == set()
    _visit(app, "a.png")
    assert app.main_window.canvas._box_items[box].sceneBoundingRect().contains(15, 15)


def test_undo_on_another_photo_updates_its_status(open_app, folder):
    app = open_app("coco")
    _draw(app, "a.png")
    _visit(app, "b.png")
    app._on_undo()
    photo_list = app.main_window.sidebar._list
    tips = {photo_list.item(i).text(): photo_list.item(i).toolTip() for i in range(photo_list.count())}
    assert _status(app, "a.png") == ReviewStatus.TODO
    assert tips["a.png"] == tips["c.png"]  # c.png was never opened
    assert "a.png" in app.main_window._status_bar.currentMessage()


def test_undo_on_the_shown_photo_still_draws(open_app):
    app = open_app("coco")
    box = _draw(app, "a.png")
    app._canvas_ctrl.delete_selected()
    app._on_undo()
    assert _shown(app) == {box}


def test_undo_does_not_reach_into_another_folder(open_app, other_folder):
    app = open_app("coco")
    _draw(app, "a.png")
    app._canvas_ctrl.delete_selected()
    app._open_folder(other_folder)
    _visit(app, "a.png")
    app._on_undo()
    assert _stored(app, "a.png") == set()
    assert not app._canvas_ctrl.can_redo


# -- Edits that were not saved yet --

@pytest.mark.parametrize("fmt", ["coco", "yolo", "voc"])
def test_edit_before_opening_another_folder_is_saved(open_app, folder, other_folder, fmt):
    app = open_app(fmt)
    _draw(app, "a.png")
    app._open_folder(other_folder)
    saved = {
        "coco": lambda: _annotated(folder) == ["a.png"],
        "yolo": lambda: (folder / "annotations_yolo" / "a.txt").read_text().strip(),
        "voc": lambda: "<name>cat</name>" in (folder / "annotations_voc" / "a.xml").read_text(),
    }
    assert saved[fmt]()
    assert not (other_folder / f"annotations_{fmt}").exists()


def test_edit_before_quitting_is_saved(open_app, folder):
    app = open_app("coco")
    _draw(app, "a.png")
    assert app.main_window.close()
    assert _annotated(folder) == ["a.png"]


def test_failed_save_can_stop_leaving(open_app, folder, other_folder, answers):
    app = open_app("coco")
    box = _draw(app, "a.png")
    (folder / "annotations_coco").write_text("in the way")  # the folder cannot be created

    asked = answers(QMessageBox.StandardButton.No)
    app._open_folder(other_folder)
    assert app._image_loader.folder == folder
    assert _stored(app, "a.png") == {box}
    assert not app.main_window.close()
    assert len(asked) == 2 and "a.png" in asked[0]

    (folder / "annotations_coco").unlink()
    assert app.main_window.close()
    assert len(asked) == 2
    assert _annotated(folder) == ["a.png"]


def test_failed_save_can_be_discarded(open_app, folder, other_folder, answers):
    app = open_app("coco")
    _draw(app, "a.png")
    (folder / "annotations_coco").write_text("in the way")
    asked = answers(QMessageBox.StandardButton.Yes)
    app._open_folder(other_folder)
    assert len(asked) == 1
    assert app._image_loader.folder == other_folder


def test_folder_without_photos_leaves_the_open_folder_alone(open_app, folder, tmp_path_factory):
    empty = tmp_path_factory.mktemp("empty")
    app = open_app("coco")
    app._open_folder(empty)
    _draw(app, "a.png")
    app._on_save()
    assert list(empty.iterdir()) == []
    assert _annotated(folder) == ["a.png"]
    project = json.loads((folder / "alchemyannotate_project.json").read_text())
    assert project["last_opened_image"] == "a.png"
